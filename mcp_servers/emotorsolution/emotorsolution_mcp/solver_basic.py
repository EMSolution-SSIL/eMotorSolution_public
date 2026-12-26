"""Single-mesh, headless Back EMF and PMSM sweep bridge."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
from shutil import copyfile
import sys

from solver_back_emf import check_cancelled, file_sha, run as run_back_emf, stage


@contextmanager
def working_directory(directory):
    previous = Path.cwd()
    os.chdir(directory)
    try:
        yield
    finally:
        os.chdir(previous)


def setup_sweep(project, analysis, plan, currents, phases, rotor_position):
    from eMotorSolution.CheckPoints.Stator.winding_detail import mean_phase_resistance_for_analysis

    analysis.project_data = project
    analysis.set_rotor_position(rotor_position)
    analysis.set_rotor_speed(plan["conditions"]["rotor_speed_rpm"])
    analysis.set_currents(currents)
    analysis.set_phases(phases)
    delta_time = plan.get("sweep_delta_time_s", plan["delta_time_s"])
    analysis.set_delta_time(delta_time)
    steps = plan["sweep_steps_per_case"]
    analysis.set_num_time_steps(steps)
    analysis.set_number_of_multiprocess(1)
    analysis.update()
    analysis.init_network()
    analysis.init_time_functions()
    motion = analysis.get_time_function(9999)
    motion["C0"] = rotor_position
    motion["C1"] = plan["conditions"]["rotor_speed_rpm"] * 6
    for phase_id in (1, 2, 3):
        analysis.get_time_function(phase_id)["TCYCLE"] = 1 / plan["electrical_frequency_hz"]
    timing = analysis.input_control["8_Calculation_Step"]
    timing["NO_STEPS"] = [steps]
    timing["DELTA_TIME"] = [delta_time]
    timing["INITIAL_TIME"] = -delta_time
    analysis.input_control["9_Output_Step"]["OUTPUT_STEP_SET"] = [[1, steps, 1]]
    analysis.input_control["10_2_Output_Files"]["POST_DATA_FILE"] = 0
    validation = analysis.validate()
    if not validation or not validation.get("status"):
        raise RuntimeError(f"{analysis.name} validation failed: {validation}")
    analysis.save_json()
    if not analysis.copy_meshes(force=False, silent=True):
        raise RuntimeError(f"{analysis.name} did not capture the solver meshes.")
    # Match the existing GUI's EM2BM geometry contract.
    analysis.machine_geometry = [
        project.name, project.machine.type.pole_number, project.stator.slot.slot_number,
        project.mesh.num_meshed_poles, project.stator.winding.turns_per_coil,
        project.stator.winding.phase_number, project.stator.lamination.stack_length,
        0.0, "None", float(mean_phase_resistance_for_analysis(project)),
    ]
    if not analysis.save_EM2BM_json():
        raise RuntimeError(f"{analysis.name} EM2BM setup failed.")


def run_sweep(analysis, plan, currents, phases, start_step, database, job_id):
    import pyemsol
    from eMotorSolution.CheckPoints.Analysis.PMSM.Torque_Current.PMSM_Torque_Current import (
        change_current_amplitude, change_electrical_phase, write_list_to_file,
    )

    # Back EMF runs first in this process and completes the product's native SDK check.
    output_dir = Path(analysis.directory)
    work = output_dir / "working_dir_0"
    work.mkdir()
    for name in ("pre_geom2D.msh", "rotor_mesh2D.msh"):
        copyfile(output_dir / name, work / name)
    mesh_hashes = {name: file_sha(work / name) for name in ("pre_geom2D.msh", "rotor_mesh2D.msh")}
    model = analysis.input_control
    output_files, solved = [], []
    stage("dq_analysis" if analysis.name == "dq_Analysis" else "torque_current")
    with working_directory(work):
        pyemsol.initialize(model, str(work))
        try:
            for current in currents:
                row = []
                change_current_amplitude(model, current, 3)
                for phase in phases:
                    check_cancelled(database, job_id)
                    change_electrical_phase(model, phase, 3)
                    pyemsol.update_Time_Function(model)
                    pyemsol.solve()
                    filename = f"output{current}Arms{phase}deg.json"
                    output = Path("output.json")
                    raw = json.loads(output.read_text(encoding="utf-8"))
                    expected = plan["sweep_steps_per_case"]
                    if raw["timeStep"]["stepNo"] != list(range(1, expected + 1)):
                        raise RuntimeError(f"{analysis.name}: incorrect saved step range at {current} Arms, {phase} deg.")
                    convergence = Path("convergence_history.json")
                    history = json.loads(convergence.read_text(encoding="utf-8"))
                    flags = history["convergenceHistory"]["convergence"]
                    if len(flags) != expected or not all(sub and all(flag is True for flag in sub) for sub in flags):
                        raise RuntimeError(f"{analysis.name}: nonconvergence at {current} Arms, {phase} deg.")
                    output.rename(filename)
                    convergence.rename(f"convergence_{current}Arms{phase}deg.json")
                    row.append(filename)
                    solved.append({"current_rms_a": current, "beta_deg": phase, "converged_steps": expected})
                    print(f"EMOTOR_PROGRESS {start_step + len(solved) * expected}", flush=True)
                output_files.append(row)
        finally:
            pyemsol.finalize()
    write_list_to_file(str(work), "output_files_list_0.json", output_files)
    if not analysis.convert_dq_and_write_em2bm():
        raise RuntimeError(f"{analysis.name}: result conversion failed.")
    return {"operating_points": solved, "mesh_sha256": mesh_hashes}


def solve(plan_path, database, job_id):
    os.chdir(plan_path.parent)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    project = run_back_emf(plan_path, database, job_id)
    if project is None:
        raise RuntimeError("The Back EMF bridge did not return a solved project.")
    from eMotorSolution.CheckPoints.Analysis.PMSM.WindingReference import project_winding_reference
    from eMotorSolution.CheckPoints.Analysis.PMSM.dq_Analysis.PMSM_dq_Analysis import PMSM_dq_Analysis
    from eMotorSolution.CheckPoints.Analysis.PMSM.Torque_Current.PMSM_Torque_Current import PMSM_Torque_Current

    reference = project_winding_reference(project)
    if not reference["automatic_alignment_available"]:
        raise RuntimeError(f"Cannot establish the dq reference: {reference['warnings']}")
    rotor_position = reference["rotor_alignment_mech_deg"]
    offset = plan["transient_calculation_steps"]
    verified = {}
    receipt_path = plan_path.parent / "run_receipt.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    for analysis, currents, phases in (
        (PMSM_dq_Analysis(), plan["conditions"]["dq_currents_rms_a"], [-90, 0, 90]),
        (PMSM_Torque_Current(), plan["conditions"]["torque_currents_rms_a"], plan["conditions"]["torque_beta_deg"]),
    ):
        check_cancelled(database, job_id)
        setup_sweep(project, analysis, plan, currents, phases, rotor_position)
        project.analyses.collection[analysis.name] = analysis
        project.save()
        checked = run_sweep(analysis, plan, currents, phases, offset, database, job_id)
        if (checked["mesh_sha256"]["pre_geom2D.msh"] != receipt["mesh_sha256"]["stator"]
                or checked["mesh_sha256"]["rotor_mesh2D.msh"] != receipt["mesh_sha256"]["rotor"]):
            raise RuntimeError(f"{analysis.name} used a different mesh than Back EMF.")
        verified[analysis.name] = checked
        offset += len(currents) * len(phases) * plan["sweep_steps_per_case"]
    check_cancelled(database, job_id)
    receipt.update(sweeps=verified, rotor_alignment_mech_deg=rotor_position,
                   sweep_steps_per_case=plan["sweep_steps_per_case"], completed_steps=offset)
    receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    solve(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
