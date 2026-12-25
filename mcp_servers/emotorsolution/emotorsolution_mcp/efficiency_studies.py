"""Plan P4 studies against immutable outputs of completed basic motor jobs."""

import math

from .jobs import BackEmfStudies, fingerprint
from .service import ResultError, _read_json

EFFICIENCY_ID = "Efficiency_Map"
APPLICATIONS = ("postprocess", "combined_conductance")
SOURCE_FILES = {
    "Project.json": "source_project.json",
    "dq_Analysis/dq_Analysis.json": "Efficiency_Map/source_input.json",
    "dq_Analysis/dq_Analysis_em2bm.json": "Efficiency_Map/source_em2bm.json",
    "dq_Analysis/pre_geom2D.msh": "Efficiency_Map/pre_geom2D.msh",
    "dq_Analysis/rotor_mesh2D.msh": "Efficiency_Map/rotor_mesh2D.msh",
    "run_receipt.json": "source_receipt.json",
}


def _invalid(message):
    return ResultError("LOSS_CONDITIONS_INVALID", message)


def _keys(value, fields):
    if not isinstance(value, dict) or set(value) != set(fields.split()):
        raise _invalid("Expected fields: " + fields)


def _number(value, label, minimum=0, *, inclusive=False):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise _invalid(f"{label} must be finite.")
    if value < minimum or (value == minimum and not inclusive):
        raise _invalid(f"{label} must be {'at least' if inclusive else 'greater than'} {minimum:g}.")
    return float(value)


def _axis(values, label, *, empty=False):
    if not isinstance(values, list) or (not values and not empty):
        raise _invalid(f"{label} must be a numeric array.")
    axis = [_number(value, label) for value in values]
    if sorted(set(axis)) != axis:
        raise _invalid(f"{label} must be strictly increasing.")
    return axis


def _range(value, lo, hi, name):
    if not lo <= value <= hi:
        raise _invalid(f"{name} is outside [{lo:g}, {hi:g}].")
    return value


def _conditions(data, poles, currents, phases):
    _keys(data, "training_frequencies_hz validation_frequencies_hz validation_points "
                "speed_rpm torque_nm vdc_v pm_z_divisions materials purpose applications")
    if data["purpose"] == "production":
        raise ResultError("PRODUCTION_UNAVAILABLE", "NT 0.7.1 frequency review tables allow experimental use only.")
    if data["purpose"] != "experimental":
        raise _invalid("Set purpose to experimental.")
    apps = data["applications"]
    if not isinstance(apps, list) or not apps or any(app not in APPLICATIONS for app in apps) or len(set(apps)) != len(apps):
        raise _invalid("Choose postprocess, combined_conductance, or both.")
    f_train = _axis(data["training_frequencies_hz"], "training_frequencies_hz")
    f_valid = _axis(data["validation_frequencies_hz"], "validation_frequencies_hz", empty=True)
    if set(f_train) & set(f_valid):
        raise _invalid("Training frequencies and holdout frequencies must be distinct.")
    for f in f_valid:
        _range(f, f_train[0], f_train[-1], "Holdout frequency")
    speeds = _axis(data["speed_rpm"], "speed_rpm")
    for rpm in speeds:
        _range(rpm * poles / 120, f_train[0], f_train[-1], "Electrical frequency for requested speed")
    _axis(data["torque_nm"], "torque_nm")
    _number(data["vdc_v"], "vdc_v")
    if type(data["pm_z_divisions"]) is not int or data["pm_z_divisions"] < 2:
        raise _invalid("pm_z_divisions must be an integer of at least 2.")
    points = data["validation_points"]
    if not isinstance(points, list):
        raise _invalid("validation_points must be an array.")
    coordinates = set()
    for row in points:
        _keys(row, "frequency_hz current_rms_a beta_deg")
        f = _range(_number(row["frequency_hz"], "frequency_hz"), f_train[0], f_train[-1], "Frequency")
        i = _range(_number(row["current_rms_a"], "current_rms_a", inclusive=True), currents[0], currents[-1], "Current")
        beta = _range(_number(row["beta_deg"], "beta_deg", -90, inclusive=True), phases[0], phases[-1], "Beta")
        if ((f, i, beta) in coordinates or (f in f_train + f_valid and i in currents and beta in phases)):
            raise _invalid("Validation points must be distinct from the rectangular FEM grids and each other.")
        coordinates.add((f, i, beta))
    materials = data["materials"]
    _keys(materials, "provenance iron magnet_conductivity_s_per_m")
    if not isinstance(materials["provenance"], str) or not materials["provenance"].strip():
        raise _invalid("Provide the source of the material loss parameters.")
    for field in ("iron", "magnet_conductivity_s_per_m"):
        if not isinstance(materials[field], dict) or not materials[field]:
            raise _invalid(f"{field} must identify the matching P3 materials by name.")
    for values in materials["iron"].values():
        _keys(values, "conductivity_s_per_m ke kh density_kg_per_m3")
        for name, value in values.items():
            _number(value, name, inclusive=name in ("ke", "kh"))
        if values["ke"] == values["kh"] == 0:
            raise _invalid("At least one iron-loss coefficient must be positive.")
    for value in materials["magnet_conductivity_s_per_m"].values():
        _number(value, "magnet conductivity")
    return (len(f_train) + len(f_valid)) * len(currents) * len(phases) + len(points)


def plan_efficiency_map(studies: BackEmfStudies, source_job_id: str, conditions_json: str) -> dict:
    queue = studies.queue
    source_job = queue.get_job(source_job_id)
    if source_job["state"] != "succeeded" or "dq_Analysis" not in source_job["result_ids"]:
        raise ResultError("LOSS_SOURCE_INVALID", "Use a succeeded basic motor study with a dq EM2BM.")
    directory = queue.root / "runs" / source_job["job_id"]
    receipt, _ = _read_json(directory / "run_receipt.json", "SOURCE")
    bm, _ = _read_json(directory / "dq_Analysis" / "dq_Analysis_em2bm.json", "SOURCE")
    native, _ = _read_json(directory / "dq_Analysis" / "dq_Analysis.json", "SOURCE")
    project, _ = _read_json(directory / "Project.json", "SOURCE")
    path = studies.results._checked_path(studies.results.read_root / conditions_json)
    conditions, conditions_hash = _read_json(path, "LOSS_CONDITIONS")
    try:
        hashes = {name: fingerprint(directory / name) for name in SOURCE_FILES}
        for part, filename in (("stator", "pre_geom2D.msh"), ("rotor", "rotor_mesh2D.msh")):
            if hashes[f"dq_Analysis/{filename}"] != receipt["mesh_sha256"][part]:
                raise ResultError("LOSS_SOURCE_CHANGED", f"P3 mesh fingerprint changed: {part}.")
        grid, geo = bm["dataStructure"], bm["eMachineGeometry"]
        poles = geo["rotorPoleNumber"]
        if grid["imUnit"] != "Arms" or grid["betaUnit"] != "deg" or geo["phaseNumber"] != 3:
            raise ValueError("dq units or phase count")
        reference = receipt["rotor_alignment_mech_deg"]
        samples = receipt["saved_samples"]
        if type(samples) is not int or samples < 3 or type(reference) not in (int, float):
            raise ValueError("P3 transient sampling or alignment")
        materials = project["materials"]
        rows = native["16_Material_Properties"]["16_1_3D_Element_Properties"]
        regions = {str(row["MAT_ID"]): row["MAT_NAME"].lower() for row in rows
                   if row.get("MAT_NAME", "").lower() in ("stator", "rotor")}
        bindings = native["metaData"]["eMotorSolution"]["material_sources"]
        iron_names = {bindings[mid] for mid in regions}
        magnets = {name for name in bindings.values() if materials.get(name, {}).get("type") == "magnet"}
        if not iron_names or not magnets or set(regions.values()) != {"stator", "rotor"}:
            raise ValueError("P3 iron/magnet regions")
        cases = _conditions(conditions, poles, grid["imValues"], grid["betaValues"])
        if (set(conditions["materials"]["iron"]) != iron_names
                or set(conditions["materials"]["magnet_conductivity_s_per_m"]) != magnets):
            raise _invalid(f"Specify iron {sorted(iron_names)} and magnets {sorted(magnets)}.")
    except (KeyError, TypeError, OSError, ValueError) as error:
        if isinstance(error, ResultError):
            raise
        raise ResultError("LOSS_SOURCE_INVALID", "P3 project, mesh, receipt or dq input is missing or invalid.") from error

    map_points = len(conditions["speed_rpm"]) * len(conditions["torque_nm"]) * len(conditions["applications"])
    return queue.save_plan({
        "schema_version": "1.0", "analysis_type": "efficiency_map", "project_file": "Project.json",
        "result_ids": [EFFICIENCY_ID], "source_job_id": source_job["job_id"],
        "source_hashes": hashes, "conditions_sha256": conditions_hash, "conditions": conditions,
        "runtime": studies.config.runtime(), "solver_python_sha256": fingerprint(studies.config.solver_python),
        "iron_material_regions": regions, "rotor_alignment_mech_deg": reference,
        "samples_per_electrical_period": samples, "direct_cases": cases, "map_points": map_points,
        "transient_calculation_steps": cases * (samples + 2), "progress_steps": cases + map_points,
        "progress_unit": "operating_points",
    })
