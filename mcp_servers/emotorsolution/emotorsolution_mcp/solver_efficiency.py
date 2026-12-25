"""Product Python bridge for direct losses and NT operating points."""

from contextlib import closing
from importlib.metadata import version
import json
from pathlib import Path
import re
import sqlite3
import sys
import time

from solver_back_emf import file_sha, stage


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, value):
    Path(path).write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def setup(directory, plan):
    from eMotorSolution.CheckPoints.Analysis.PMSM.Efficiency_Map.PMSM_Efficiency_Map import PMSM_Efficiency_Map
    from eMotorSolution.Project import Project

    project = Project(str(directory / "Project.json"))
    source_project = read(directory / "source_project.json")
    source_project["analyses"] = {}
    if (error := project.load_props_dict(source_project)) is not None:
        raise RuntimeError(f"P3 project snapshot could not be read: {error}")
    conditions = plan["conditions"]
    materials = conditions["materials"]
    for name, values in materials["iron"].items():
        steel = project.materials.get_by_name(name)
        if steel is None or not hasattr(steel, "set_yamazaki_loss"):
            raise ValueError(f"P3 project does not have iron material {name!r}.")
        steel.set_conductivity(values["conductivity_s_per_m"])
        steel.set_yamazaki_loss(ke_expression=values["ke"], kh_expression=values["kh"],
                               mass_density_expression=values["density_kg_per_m3"])
    for name, sigma in materials["magnet_conductivity_s_per_m"].items():
        magnet = project.materials.get_by_name(name)
        if magnet is None or not hasattr(magnet, "set_radial"):
            raise ValueError(f"P3 project does not have magnet material {name!r}.")
        magnet.set_conductivity(sigma)

    case = PMSM_Efficiency_Map()
    case.project_data = project
    case.capture_project_settings()
    case._case_mesh_captured = True
    case.input_control = read(directory / "Efficiency_Map" / "source_input.json")
    case.set_rotor_position(plan["rotor_alignment_mech_deg"])
    bm = read(directory / "Efficiency_Map" / "source_em2bm.json")
    case.set_currents(bm["dataStructure"]["imValues"])
    case.set_phases(bm["dataStructure"]["betaValues"])
    case.loss_frequency.update(
        training_frequencies_hz=conditions["training_frequencies_hz"],
        validation_frequencies_hz=conditions["validation_frequencies_hz"],
        validation_points=[{"frequency_hz": row["frequency_hz"], "current_rms_A": row["current_rms_a"],
                            "beta_deg": row["beta_deg"]} for row in conditions["validation_points"]],
        samples_per_electrical_period=plan["samples_per_electrical_period"],
        material_regions=plan["iron_material_regions"], qvol_policy="none",
    )
    case.loss_batch.update(continue_on_error=False)
    cfg = case.loss_postprocess
    cfg["engine"]["work_directory"] = str(directory / "native")
    cfg["ordinary"]["enabled"] = True
    cfg["ordinary"]["parameters"]["iron_loss"]["model"] = "waveform"
    cfg["ordinary"]["material_ids"] = [int(mid) for mid in plan["iron_material_regions"]]
    cfg["pm_source"]["enabled"] = True
    cfg["pm"]["enabled"] = True
    cfg["pm"]["request"]["extrusion"]["segment_height_m"] = bm["eMachineGeometry"]["coreThickness"]
    cfg["pm"]["request"]["extrusion"]["z_divisions"] = conditions["pm_z_divisions"]
    project.analyses.collection.clear()
    project.analyses.collection[case.name] = case
    return project, case, bm


class Cancellation:
    def __init__(self, database, job_id):
        self.database = database
        self.job_id = job_id

    def wait(self, timeout):
        time.sleep(timeout)
        return self.is_set()

    def is_set(self):
        if self.database is None:
            return False
        with closing(sqlite3.connect(self.database)) as connection:
            row = connection.execute("SELECT cancel_requested FROM jobs WHERE job_id=?", (self.job_id,)).fetchone()
        return row is not None and bool(row[0])


def direct_losses(case, cancellation, resume):
    stage("direct_losses")

    def progress(message):
        print(message, flush=True)
        if match := re.match(r"Loss case (\d+)/\d+ complete:", message):
            print(f"EMOTOR_PROGRESS {match[1]}", flush=True)

    outcome = case.run_loss_batch(action="run", resume=resume, cancel=cancellation, progress=progress)
    if outcome["state"] != "complete":
        failed = next((row for row in outcome["record"]["cases"] if row.get("error")), {})
        raise RuntimeError(f"Loss batch {outcome['state']}: {failed.get('error')}")
    return outcome


def solve(plan_path, database=None, job_id=None):
    plan_path = plan_path.resolve(strict=True)
    plan = read(plan_path)
    directory = plan_path.parent
    sys.path.insert(0, plan["runtime"]["product_root"])
    project, case, bm = setup(directory, plan)
    cancellation = Cancellation(database, job_id)
    pointer = Path(case.directory) / "loss_postprocess" / "frequency_runs" / "latest_batch.json"
    resume = read(pointer)["summary"] if pointer.is_file() and database is not None else None
    result = direct_losses(case, cancellation, resume)
    write(directory / "direct_receipt.json", {
        "batch_id": result["record"]["id"], "summary": result["summary"],
        "direct_cases": len(result["record"]["cases"]),
    })
    if database is not None:
        finish(project, case, bm, result, plan, cancellation)
    return project, case, bm, result


def verify_direct_cases(batch_directory, rows):
    """Check the actual periodic source behind every adopted loss result."""
    roots = batch_directory.resolve()
    steps, saved, reused = 0, 0, 0
    for row in rows:
        manifest = (roots / row["case_manifest"]["path"]).resolve()
        if not manifest.is_relative_to(roots) or file_sha(manifest) != row["case_manifest"]["sha256"]:
            raise RuntimeError("The direct case manifest no longer matches the native summary.")
        path = manifest.parent
        timing = row["sampling"]
        expected_steps = timing["calculation_steps"]
        expected_saved = timing["independent_samples"] + 1
        flags = read(path / "convergence_history.json")["convergenceHistory"]["convergence"]
        output = read(path / "output.json")["timeStep"]["stepNo"]
        if (len(flags) != expected_steps or not all(step and all(flag is True for flag in step) for step in flags)
                or output != list(range(1, expected_saved + 1))):
            raise RuntimeError(f"Missing or unconverged periodic FEM source: {row['operating_point_id']}.")
        steps += expected_steps
        saved += expected_saved
        reused += row.get("reused_result") is True
    return {"case_count": len(rows), "converged_calculation_steps": steps,
            "saved_steps_with_endpoint": saved, "reused_result_count": reused}



def finish(project, case, bm, outcome, plan, cancellation):
    from eMotorSolution.CheckPoints.Analysis.Postprocess.LossFrequencyModel import components
    from shutil import copyfile
    from solver_nt_map import evaluate

    from ems_motor_nt_loss import read_loss_model
    import eMotorSolution

    stage("frequency_model")
    model = case.build_frequency_loss_model()
    batch_dir = Path(outcome["batch_directory"])
    output = Path(case.directory)
    model_path = output / "frequency_loss_model.json"
    copyfile(batch_dir / model_path.name, model_path)
    copyfile(batch_dir / "validation_report.json", output / "validation_report.json")
    copyfile(batch_dir / "loss_summary.json", output / "loss_summary.json")
    record = outcome["record"]
    if len(record["cases"]) != plan["direct_cases"]:
        raise RuntimeError("The completed direct case count differs from the plan.")
    source_audit = verify_direct_cases(batch_dir, record["cases"])
    native_model = read_loss_model(model_path, purpose="experimental", expected_sha256=file_sha(model_path))
    direct = []
    maximum_training_error = 0.0
    for row in record["cases"]:
        condition = row["condition"]
        power = components(row, plan["iron_material_regions"])
        if condition["frequency_role"] == "training":
            calculated = native_model.evaluate({
                "electrical_frequency_hz": [condition["electrical_frequency_Hz"]],
                "current_rms_a": [condition["current_rms_A"]], "beta_deg": [condition["beta_deg"]],
            })["components_w"]
            maximum_training_error = max(maximum_training_error,
                                         *(abs(calculated[key][0] - value) for key, value in power.items()))
        direct.append({
            "operating_point_id": row["operating_point_id"], "role": condition["frequency_role"],
            "speed_rpm": condition["rotor_speed_rpm"], "frequency_hz": condition["electrical_frequency_Hz"],
            "current_rms_a": condition["current_rms_A"], "beta_deg": condition["beta_deg"],
            "stator_iron_loss_w": power["stator_eddy"] + power["stator_hysteresis"],
            "rotor_iron_loss_w": power["rotor_eddy"] + power["rotor_hysteresis"],
            "iron_pm_total_w": sum(power.values()),
            **{key + "_w": value for key, value in power.items()},
        })
    if maximum_training_error > 1e-9:
        raise RuntimeError("NT did not reproduce the directly evaluated training points.")
    rows, settings = evaluate(case, bm, model_path, plan, cancellation)
    write(output / "nt_settings.json", settings)
    case.efficiency_map_input = settings[plan["conditions"]["applications"][0]]
    write(output / "Efficiency_Map.json", case.input_control)
    write(Path(project.path), project.to_dict())
    result = {
        "schema_version": "1.0", "source_job_id": plan["source_job_id"], "source_hashes": plan["source_hashes"],
        "conditions": plan["conditions"], "model_state": model["state"], "model_axes": model["axes"],
        "frequency_model_sha256": file_sha(model_path), "validation": model["validation"],
        "production_use_allowed": False, "strategy": "MIN_CURRENT",
        "direct_losses": direct, "map_points": rows,
    }
    write(output / "loss_efficiency_results.json", result)
    write(Path(project.directory) / "run_receipt.json", {
        "direct_cases": len(direct), "map_points": len(rows), "direct_batch_id": record["id"],
        "fem_source_audit": source_audit,
        "completed_steps": len(direct) + len(rows),
        "max_training_reconstruction_error_w": maximum_training_error,
        "source_hashes": plan["source_hashes"], "nt_version": version("ems-motor-nt"),
        "pyemsol_version": record["engine"]["package_version"], "pyemsol_native_sha256": record["engine"]["sha256"],
        "result_sha256": file_sha(output / "loss_efficiency_results.json"),
        "gui_loaded": "GUI" in sys.modules or eMotorSolution.IS_GUI,
    })


if __name__ == "__main__":
    solve(Path(sys.argv[1]), Path(sys.argv[2]) if len(sys.argv) > 2 else None,
          sys.argv[3] if len(sys.argv) > 3 else None)
