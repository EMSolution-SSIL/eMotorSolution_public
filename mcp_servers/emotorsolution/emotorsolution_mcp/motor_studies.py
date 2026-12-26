"""Prepare a validated motor revision and plan its three basic analyses."""

from dataclasses import replace
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import subprocess
from uuid import uuid4

from .jobs import BackEmfConfig, BackEmfStudies, fingerprint
from .runtime_env import product_environment
from .service import ResultError, SCHEMA_VERSION, _read_json

MOTOR_PROJECT = "Project.json"
BASIC_RESULTS = ("BackEMF", "dq_Analysis", "Torque_vs_Current")


def prepared_path(root: Path, model_id: str) -> tuple[Path, dict]:
    if re.fullmatch(r"[a-f0-9]{32}", model_id) is None:
        raise ResultError("MODEL_UNKNOWN", "Use a model_id returned by prepare_motor.")
    base = (root / "models").resolve()
    directory = (base / model_id).resolve()
    if directory.parent != base:
        raise ResultError("MODEL_UNKNOWN", "The prepared model is outside the configured model directory.")
    report, _ = _read_json(directory / "prepared_model.json", "MODEL")
    if report["model_id"] != model_id or fingerprint(directory / MOTOR_PROJECT) != report["project_sha256"]:
        raise ResultError("MODEL_CHANGED", "The prepared model changed. Prepare a new model revision.")
    return directory, report


def _positive(value, name):
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise ResultError("BASIC_CONDITIONS_INVALID", f"{name} must be a finite positive number.")
    return value


def _ordered_points(value, name, lower, upper=None):
    if not isinstance(value, list) or len(value) < 2 or any(
        type(point) not in (int, float) or not math.isfinite(point) or point < lower
        or (upper is not None and point > upper) for point in value
    ):
        raise ResultError("BASIC_CONDITIONS_INVALID", f"Provide at least two finite in-range values for {name}.")
    if value != sorted(set(value)):
        raise ResultError("BASIC_CONDITIONS_INVALID", f"{name} must be strictly increasing.")
    return value


class MotorStudies:
    def __init__(self, studies: BackEmfStudies):
        self.studies = studies
        self.config = studies.config
        self.results = studies.results

    def _source(self, value: str, kind: str) -> Path:
        if not isinstance(value, str) or not value:
            raise ResultError("MOTOR_SPEC_INVALID", f"Specify a {kind} source file.")
        path = self.results._checked_path(self.results.read_root / value)
        if path.suffix.casefold() != kind:
            raise ResultError("MOTOR_SPEC_INVALID", f"Expected a {kind} file: {path.name}")
        return path

    def prepare_motor(self, spec_path: str) -> dict:
        source = self._source(spec_path, ".json")
        spec, spec_hash = _read_json(source, "MOTOR_SPEC")
        geometry = spec.get("geometry")
        if not isinstance(geometry, dict) or geometry.get("kind") not in ("dmodel_dxf", "d1_dxf", "line_arc"):
            raise ResultError("MOTOR_SPEC_INVALID", "Select dmodel_dxf, d1_dxf or line_arc with explicit slot and rotor geometry.")
        if geometry["kind"] in ("dmodel_dxf", "d1_dxf"):
            inputs = {"source.dxf": self._source(geometry.get("cad_path"), ".dxf")}
        else:
            inputs = {"slot_source.json": self._source(geometry.get("slot_path"), ".json"),
                      "rotor_source.json": self._source(geometry.get("rotor_path"), ".json")}
        model_id = uuid4().hex
        directory = self.config.job_root / "models" / model_id
        directory.mkdir(parents=True, exist_ok=False)
        (directory / "motor_spec.json").write_text(json.dumps(spec, indent=2, ensure_ascii=True), encoding="utf-8")
        provenance = {}
        for name, input_path in inputs.items():
            contents = input_path.read_bytes()
            (directory / name).write_bytes(contents)
            provenance[name] = {"path": self.results._relative(input_path), "sha256": sha256(contents).hexdigest()}
        bridge = Path(__file__).with_name("model_bridge.py")
        with (directory / "prepare.log").open("w", encoding="utf-8") as log:
            try:
                run = subprocess.run(
                    [str(self.config.solver_python), "-u", str(bridge), str(self.config.product_root), str(directory)],
                    cwd=directory, env=product_environment(self.config.solver_python, self.config.job_root / "mpl-config"),
                    stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                    timeout=120, check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as error:
                raise ResultError("MODEL_PREPARATION_FAILED", f"Product geometry process failed; see {log.name} in {directory}") from error
        if run.returncode:
            raise ResultError("MODEL_PREPARATION_FAILED", f"Geometry or electric model validation failed; see {directory / 'prepare.log'}")
        report, _ = _read_json(directory / "geometry_report.json", "MODEL")
        prepared = {
            "schema_version": SCHEMA_VERSION, "model_id": model_id, "model_spec_sha256": spec_hash,
            "sources": provenance, "project_sha256": fingerprint(directory / MOTOR_PROJECT),
            "project_path": str(directory / MOTOR_PROJECT), "geometry_report": str(directory / "geometry_report.json"),
            "slot_svg": str(directory / "slot.svg"), "rotor_svg": str(directory / "rotor.svg"),
            "slot_dimensions": str(directory / "slot_dimensions.json"),
            "rotor_dimensions": str(directory / "rotor_dimensions.json"),
            **{key: report[key] for key in ("geometry_kind", "poles", "slots", "sector_poles",
                                            "tangential_divisions", "machine", "winding", "materials", "magnetization")},
        }
        (directory / "prepared_model.json").write_text(json.dumps(prepared, indent=2, ensure_ascii=True), encoding="utf-8")
        return prepared

    def plan_motor_study(self, model_id: str, conditions_path: str) -> dict:
        directory, model = prepared_path(self.config.job_root, model_id)
        path = self._source(conditions_path, ".json")
        conditions, condition_hash = _read_json(path, "BASIC_CONDITIONS")
        speed = _positive(conditions.get("rotor_speed_rpm"), "rotor_speed_rpm")
        position = conditions.get("rotor_position_mech_deg")
        if type(position) not in (int, float) or not math.isfinite(position):
            raise ResultError("BASIC_CONDITIONS_INVALID", "Supply a finite initial rotor mechanical angle for Back EMF.")
        dq_currents = _ordered_points(conditions.get("dq_currents_rms_a"), "dq_currents_rms_a", 0)
        torque_currents = _ordered_points(conditions.get("torque_currents_rms_a"), "torque_currents_rms_a", 0)
        phases = _ordered_points(conditions.get("torque_beta_deg"), "torque_beta_deg", -90, 90)
        if len(phases) < 3 or 0 not in phases:
            raise ResultError("BASIC_CONDITIONS_INVALID", "Torque beta needs at least three values including zero.")
        if dq_currents[0] != 0 or torque_currents[0] != 0:
            raise ResultError("BASIC_CONDITIONS_INVALID", "Include 0 Arms for the permanent-magnet flux reference.")
        sector = model["sector_poles"]
        samples, remainder = divmod(model["tangential_divisions"] * 2, sector)
        if remainder or samples < 6 or samples % 3 or conditions.get("samples_per_electrical_cycle") != samples:
            raise ResultError("SAMPLES_MESH_MISMATCH", f"Use the prepared mesh's {samples} samples per cycle, divisible by three.")
        frequency = speed / 60 * model["poles"] / 2
        period = 1 / frequency if frequency > 0 else math.inf
        dt = period / samples
        if not math.isfinite(period) or dt <= 0:
            raise ResultError("BASIC_CONDITIONS_INVALID", "The speed does not produce a usable time step.")
        if int(period / dt) < samples:
            dt = math.nextafter(dt, 0.0)
        sweep_samples = conditions.get("sweep_samples_per_electrical_cycle", samples)
        if (type(sweep_samples) is not int or sweep_samples < 6 or sweep_samples % 3
                or sweep_samples > samples or samples % sweep_samples):
            raise ResultError("SAMPLES_MESH_MISMATCH",
                              "Use a sweep grid divisible by three and an integer stride of the sliding mesh.")
        sweep_dt = period / sweep_samples
        if int(period / sweep_dt) < sweep_samples:
            sweep_dt = math.nextafter(sweep_dt, 0.0)
        steps_per_sweep = sweep_samples // 3
        count = len(dq_currents) * 3 + len(torque_currents) * len(phases)
        runtime = replace(self.config, template_project=directory / MOTOR_PROJECT)
        cases = {"back_emf": 1, "dq_analysis": len(dq_currents) * 3, "torque_current": len(torque_currents) * len(phases)}
        return self.studies.queue.save_plan({
            "schema_version": SCHEMA_VERSION, "analysis_type": "basic_characteristics",
            "model_id": model_id, "project_file": MOTOR_PROJECT, "result_ids": list(BASIC_RESULTS),
            "conditions_path": self.results._relative(path), "conditions_sha256": condition_hash,
            "conditions": {"rotor_speed_rpm": speed, "rotor_position_mech_deg": position,
                           "samples_per_electrical_cycle": samples, "sweep_samples_per_electrical_cycle": sweep_samples,
                           "dq_currents_rms_a": dq_currents,
                           "torque_currents_rms_a": torque_currents, "torque_beta_deg": phases},
            "runtime": runtime.runtime(), "input_hashes": runtime.input_hashes(),
            "electrical_frequency_hz": frequency, "delta_time_s": dt, "mesh_radial_divisions": 3,
            "case_counts": cases, "transient_calculation_steps": samples + 1, "sweep_steps_per_case": steps_per_sweep,
            "sweep_delta_time_s": sweep_dt,
            "progress_steps": samples + 1 + count * steps_per_sweep,
        })
