"""Back EMF solver entry point, executed by the configured product Python."""

from contextlib import closing
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import sqlite3
import sys


def stage(name: str) -> None:
    print(f"EMOTOR_STAGE {name}", flush=True)


def check_cancelled(database: Path, job_id: str) -> None:
    with closing(sqlite3.connect(database)) as connection:
        cancel, = connection.execute("SELECT cancel_requested FROM jobs WHERE job_id=?", (job_id,)).fetchone()
    if cancel:
        raise SystemExit("Cancellation requested at the solver stage boundary.")


def file_sha(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def run(plan_path: Path, database: Path, job_id: str):
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    runtime = plan["runtime"]
    conditions = plan["conditions"]
    directory = plan_path.parent
    check_cancelled(database, job_id)
    sys.path.insert(0, runtime["product_root"])

    import eMotorSolution
    from eMotorSolution.CheckPoints.Analysis.PMSM.Back_EMF.PMSM_Back_EMF import PMSM_Back_EMF
    from eMotorSolution.Project import Project
    import pyemsol

    project = Project(str(directory / plan.get("project_file", "IPM8P12S.json")))
    error = project.read_props()
    if error is not None:
        raise RuntimeError(f"Project load failed: {error}")
    if plan["mesh_radial_divisions"] is not None:
        project.mesh.set_radial_divisions(plan["mesh_radial_divisions"])
    validation = project.validate()
    if not validation or not validation.get("status"):
        raise RuntimeError(f"Project validation failed: {validation}")

    stage("mesh")
    project.mesh.run(runtime["gmsh"])
    project.mesh.validate_analysis_mesh_sources()
    check_cancelled(database, job_id)

    stage("setup")
    analysis = PMSM_Back_EMF()
    analysis.project_data = project
    analysis.set_rotor_position(conditions["rotor_position_mech_deg"])
    analysis.set_rotor_speed(conditions["rotor_speed_rpm"])
    steps = conditions["samples_per_electrical_cycle"]
    if steps * project.mesh.num_meshed_poles != 2 * project.mesh.tangential_divisions:
        raise RuntimeError("The generated sliding mesh does not match the planned sample count.")
    analysis.set_delta_time(plan["delta_time_s"])
    analysis.set_num_time_steps(steps)
    analysis.save_fields = False
    analysis.update()
    analysis.init_network()
    analysis.init_time_functions()
    motion = analysis.get_time_function(9999)
    motion["C0"] = conditions["rotor_position_mech_deg"]
    motion["C1"] = conditions["rotor_speed_rpm"] * 6
    for phase_id in (1, 2, 3):
        analysis.get_time_function(phase_id)["TCYCLE"] = 1 / plan["electrical_frequency_hz"]
    analysis.input_control["8_Calculation_Step"]["DELTA_TIME"] = [plan["delta_time_s"]]
    analysis.input_control["10_2_Output_Files"]["POST_DATA_FILE"] = 0
    analysis.apply_output_step_settings()
    validation = analysis.validate()
    if not validation or not validation.get("status"):
        raise RuntimeError(f"Back EMF validation failed: {validation}")
    analysis.save_json()
    project.analyses.collection[analysis.name] = analysis
    project.save()

    result_dir = Path(analysis.directory)
    mesh_hashes = {}
    for component, filename in (("stator", "pre_geom2D.msh"), ("rotor", "rotor_mesh2D.msh")):
        source = Path(project.mesh.resolved_analysis_mesh_path(component))
        mesh_hashes[component] = file_sha(source)
        if file_sha(result_dir / filename) != mesh_hashes[component]:
            raise RuntimeError(f"The analysis snapshot is different from the generated {component} mesh.")

    check_cancelled(database, job_id)
    stage("static")
    analysis.run()
    check_cancelled(database, job_id)
    stage("validation")
    for name in ("old_solutions", "solutions", "output.json", "back_emf.json"):
        if not (result_dir / name).is_file() or not (result_dir / name).stat().st_size:
            raise RuntimeError(f"Back EMF output is missing or empty: {name}")
    raw = json.loads((result_dir / "output.json").read_text(encoding="utf-8"))
    convergence = json.loads((result_dir / "convergence_history.json").read_text(encoding="utf-8"))
    flags = convergence["convergenceHistory"]["convergence"]
    if len(flags) != plan["transient_calculation_steps"] or not all(row and all(flag is True for flag in row) for row in flags):
        raise RuntimeError("The transient run has missing or unconverged steps.")
    if raw["timeStep"]["stepNo"] != list(range(1, steps + 1)):
        raise RuntimeError("The solver did not save the planned Back EMF output range.")
    native = Path(sys.modules["pyemsol.pyemsol"].__file__)
    receipt = {
        "job_id": job_id,
        "conditions": conditions,
        "conditions_sha256": plan["conditions_sha256"],
        "input_hashes": plan["input_hashes"],
        "mesh_sha256": mesh_hashes,
        "pyemsol_version": version("pyemsol"),
        "pyemsol_native_sha256": file_sha(native),
        "gui_loaded": "GUI" in sys.modules or eMotorSolution.IS_GUI,
        "calculation_steps": len(flags),
        "saved_samples": steps,
    }
    (directory / "run_receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return project


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
