"""Read eMotorSolution project and Back EMF JSON as data."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import math
from pathlib import Path
from shutil import rmtree
from tempfile import mkdtemp
from typing import Any

import numpy as np
from numpy.typing import NDArray

BACK_EMF_TYPE = "PMSM_Back_EMF"
EFFICIENCY_TYPE = "PMSM_Efficiency_Map"
EFFICIENCY_RESULT = "loss_efficiency_results.json"
EFFICIENCY_PRESET = "efficiency_map"
DIRECT_LOSS_PRESET = "direct_loss_breakdown"
LOSS_MAP_PRESET = "loss_maps"
RESULT_TYPES = (BACK_EMF_TYPE, "PMSM_dq_Analysis", "PMSM_Torque_Current", EFFICIENCY_TYPE)
WAVEFORM_PRESET = "back_emf_waveforms"
COGGING_PRESET = "cogging_torque"
SCHEMA_VERSION = "1.0"
PHASE_NAMES = ("phase_1", "phase_2", "phase_3", "line_1_2")


class ResultError(ValueError):
    """A diagnostic suitable for a CLI or MCP client."""

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


def _object(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _read_json(path: Path, kind: str) -> tuple[dict[str, Any], str]:
    try:
        raw = path.read_bytes()
    except (FileNotFoundError, IsADirectoryError) as error:
        raise ResultError(f"{kind}_MISSING", f"Required JSON file is missing: {path.name}") from error
    except OSError as error:
        raise ResultError(f"{kind}_UNREADABLE", f"Cannot read JSON file: {path.name}") from error

    try:
        try:
            document = json.loads(raw.decode("utf-8-sig"))
        except UnicodeDecodeError:
            document = json.loads(raw.decode("cp932"))
    except (ValueError, RecursionError) as error:
        raise ResultError(f"{kind}_INVALID", f"Invalid JSON file: {path.name}") from error
    if not isinstance(document, dict):
        raise ResultError(f"{kind}_INVALID", f"Expected a JSON object in {path.name}")
    return document, sha256(raw).hexdigest()


def _literal_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _count(value: Any) -> int | None:
    number = _literal_number(value)
    return int(number) if number is not None and number > 0 and number.is_integer() else None


def _series(container: dict[str, Any], name: str, units: set[str]) -> NDArray[np.float64]:
    series = _object(container.get(name))
    values = series.get("data")
    unit = series.get("unit")
    if not isinstance(unit, str) or unit not in units or not isinstance(values, list) or len(values) < 2:
        raise ResultError("RESULT_INVALID", f"Missing series, incompatible unit, or too few samples: {name}")
    if any(type(value) not in (int, float) for value in values):
        raise ResultError("RESULT_INVALID", f"Expected numeric samples: {name}")
    try:
        array = np.asarray(values, dtype=float)
    except (ValueError, OverflowError) as error:
        raise ResultError("RESULT_INVALID", f"Invalid samples: {name}") from error
    if not np.isfinite(array).all():
        raise ResultError("RESULT_INVALID", f"Non-finite samples: {name}")
    return array


@dataclass(frozen=True)
class BackEmf:
    project_path: str
    result_id: str
    source_path: str
    source_sha256: str
    rotor_speed_rpm: float | None
    time_s: NDArray[np.float64]
    angle_deg: NDArray[np.float64]
    voltage_v: NDArray[np.float64]
    cogging_nm: NDArray[np.float64] | None = None


def _uniform_step(values: NDArray[np.float64]) -> float | None:
    increments = np.diff(values)
    representative = float(np.median(increments))
    if np.allclose(increments, representative, rtol=1e-5, atol=1e-12):
        return representative
    return None


def _spectral_window(waveform: BackEmf, angle_step: float) -> tuple[int, int] | None:
    # Drop a repeated end angle for harmonic analysis only. Exports keep every sample.
    count = len(waveform.time_s)
    for samples in (count, count - 1):
        cycles = samples * abs(angle_step) / 360
        fundamental_bin = round(cycles)
        if fundamental_bin >= 1 and 2 * fundamental_bin < samples and math.isclose(
            cycles, fundamental_bin, rel_tol=1e-5, abs_tol=1e-8
        ):
            return samples, fundamental_bin
    return None


def _cogging_summary(torque: NDArray[np.float64], window: tuple[int, int] | None) -> dict[str, Any]:
    values = torque if window is None else torque[:window[0]]
    scale = float(np.max(np.abs(values)))
    scaled = values / scale if scale > 0 else values
    order = amplitude = None
    if window is not None and scale > 0 and np.ptp(scaled) > 0:
        count, fundamental_bin = window
        magnitudes = np.abs(np.fft.rfft((scaled - scaled.mean()) / count))
        magnitudes[1:] *= 2
        if count % 2 == 0:
            magnitudes[-1] /= 2
        peak_bin = int(np.argmax(magnitudes[1:])) + 1
        order = peak_bin / fundamental_bin
        amplitude = float(scale * magnitudes[peak_bin])
    return {
        "source": "Torque.Rotor",
        "sample_count": len(values),
        "min_nm": float(values.min()),
        "max_nm": float(values.max()),
        "peak_to_peak_nm": float(np.ptp(values)),
        "mean_nm": float(scale * scaled.mean()),
        "rms_nm": float(scale * np.sqrt(np.mean(np.square(scaled)))),
        "dominant_electrical_order": order,
        "dominant_harmonic_peak_nm": amplitude,
    }


def _summarize(waveform: BackEmf) -> dict[str, Any]:
    dt = _uniform_step(waveform.time_s)
    delta_angle = _uniform_step(waveform.angle_deg)
    frequency = None
    window = None
    diagnostics = []
    if dt is not None and delta_angle is not None:
        frequency = abs(delta_angle) / (360 * dt)
        window = _spectral_window(waveform, delta_angle)
    if window is None:
        diagnostics.append({
            "code": "SPECTRUM_UNAVAILABLE",
            "message": "Harmonics require uniformly sampled whole electrical cycles.",
        })

    samples = None
    harmonic_max_order = None
    relative_phase = None
    fundamental = [None] * len(PHASE_NAMES)
    thd = [None] * len(PHASE_NAMES)
    if window is not None:
        samples, fundamental_bin = window
        spectrum = np.fft.rfft(waveform.voltage_v[:, :samples] / samples, axis=1)
        base = spectrum[:, fundamental_bin]
        magnitude = np.abs(base)
        fundamental = (math.sqrt(2) * magnitude).tolist()
        phases = np.angle(base[:3], deg=True)
        if np.all(magnitude[:3] > 0):
            relative_phase = dict(zip(PHASE_NAMES[:3], ((phases - phases[0] + 180) % 360 - 180).tolist()))
        harmonic_max_order = min(10, (samples - 1) // (2 * fundamental_bin))
        if harmonic_max_order >= 2:
            harmonics = np.abs(spectrum[:, 2 * fundamental_bin:(harmonic_max_order + 1) * fundamental_bin:fundamental_bin])
            thd = [
                float(100 * np.linalg.norm(orders / first)) if first > 0 else None
                for orders, first in zip(harmonics, magnitude, strict=True)
            ]

    peaks = np.max(np.abs(waveform.voltage_v), axis=1)
    scaled = waveform.voltage_v / np.where(peaks > 0, peaks, 1)[:, None]
    rms = peaks * np.sqrt(np.mean(np.square(scaled), axis=1))
    summary = {
        "schema_version": SCHEMA_VERSION,
        "project_path": waveform.project_path,
        "result_id": waveform.result_id,
        "result_path": waveform.source_path,
        "result_sha256": waveform.source_sha256,
        "analysis_type": BACK_EMF_TYPE,
        "sample_count": len(waveform.time_s),
        "time_range_s": waveform.time_s[[0, -1]].tolist(),
        "electrical_angle_range_deg": waveform.angle_deg[[0, -1]].tolist(),
        "rotor_speed_rpm": waveform.rotor_speed_rpm,
        "electrical_frequency_hz": frequency,
        "spectral_sample_count": samples,
        "harmonic_max_order": harmonic_max_order,
        "relative_fundamental_phase_deg": relative_phase,
        "voltage": {
            name: {
                "waveform_rms_v": float(rms[index]),
                "fundamental_rms_v": fundamental[index],
                "absolute_peak_v": float(peaks[index]),
                "thd_h2_to_reported_order_percent": thd[index],
            }
            for index, name in enumerate(PHASE_NAMES)
        },
        "diagnostics": diagnostics,
    }
    if waveform.cogging_nm is not None:
        summary["cogging_torque"] = _cogging_summary(waveform.cogging_nm, window)
    return summary


class ProjectResults:
    """Shared Python API for the local CLI and the stdio MCP server."""

    def __init__(self, read_root: str | Path, output_root: str | Path):
        self.read_root = Path(read_root).resolve()
        self.output_root = Path(output_root).resolve()
        if not self.read_root.is_dir():
            raise ResultError("INVALID_READ_ROOT", "The configured read root must be an existing directory.")

    def get_capabilities(self) -> dict[str, Any]:
        from .sweep_results import TORQUE_BETA_PRESET

        return {
            "schema_version": SCHEMA_VERSION,
            "read_root": str(self.read_root),
            "output_root": str(self.output_root),
            "readable_result_types": list(RESULT_TYPES),
            "plot_presets": [WAVEFORM_PRESET, COGGING_PRESET, "dq_inductance", "torque_vs_current", TORQUE_BETA_PRESET,
                             EFFICIENCY_PRESET, DIRECT_LOSS_PRESET, LOSS_MAP_PRESET],
            "export_formats": ["png", "csv"],
            "solver_required": False,
        }

    def _checked_path(self, path: Path) -> Path:
        try:
            resolved = path.resolve()
        except (OSError, RuntimeError, ValueError) as error:
            raise ResultError("INVALID_PATH", "Cannot resolve the requested path.") from error
        if not resolved.is_relative_to(self.read_root):
            raise ResultError("PATH_OUTSIDE_READ_ROOT", "Select a path within the configured read root.")
        return resolved

    def _project(self, project_path: str) -> tuple[Path, dict[str, Any], str]:
        path = self._checked_path(self.read_root / project_path)
        if path.suffix.lower() != ".json":
            raise ResultError("PROJECT_INVALID", "Provide a saved eMotorSolution project JSON.")
        document, revision = _read_json(path, "PROJECT")
        if not all(isinstance(document.get(key), dict) for key in ("machine", "stator", "analyses")):
            raise ResultError("PROJECT_INVALID", "Project JSON requires machine, stator, and analyses objects.")
        return path, document, revision

    def _case_dir(self, project: Path, result_id: str) -> Path:
        if (not result_id or result_id in {".", ".."} or result_id.endswith((".", " "))
                or any(character in result_id for character in '<>:"/\\|?*\x00')):
            raise ResultError("INVALID_RESULT_ID", "Choose a result ID returned by inspect_project.")
        return self._checked_path(project.parent / result_id)

    def _relative(self, path: Path) -> str:
        return path.relative_to(self.read_root).as_posix()

    def inspect_project(self, project_path: str) -> dict[str, Any]:
        path, document, revision = self._project(project_path)
        machine = _object(document["machine"].get("type"))
        stator = document["stator"]
        slots = _object(stator.get("slot"))
        winding = _object(stator.get("winding"))
        mesh = _object(document.get("mesh"))

        results = []
        for result_id, entry in document["analyses"].items():
            analysis = _object(entry)
            kind = analysis.get("type")
            result = {"result_id": result_id, "analysis_type": kind, "status": "unsupported"}
            if kind in RESULT_TYPES:
                filename = {
                    BACK_EMF_TYPE: "back_emf.json", EFFICIENCY_TYPE: EFFICIENCY_RESULT,
                }.get(kind, f"{result_id}_em2bm.json")
                source = self._checked_path(self._case_dir(path, result_id) / filename)
                result.update(status="present" if source.is_file() else "missing", result_path=self._relative(source),
                              mesh_snapshot_captured=analysis.get("mesh_snapshot_captured"))
            results.append(result)

        return {
            "schema_version": SCHEMA_VERSION,
            "project_path": self._relative(path),
            "project_name": path.stem,
            "project_version": document.get("version"),
            "project_revision_sha256": revision,
            "machine_type": machine.get("_machine_type", machine.get("machine_type")),
            "poles": _count(machine.get("_pole_number_expression")),
            "slots": _count(slots.get("_slot_number_expression")),
            "phase_count": _count(winding.get("_phase_number_expression")),
            "turns_per_coil": _count(winding.get("_turns_per_coil_expression")),
            "mesh_source_mode": _object(mesh.get("mesh_build_provenance")).get("mode"),
            "results": results,
        }

    def _load_waveform(self, project_path: str, result_id: str) -> BackEmf:
        project, document, _ = self._project(project_path)
        analyses = document["analyses"]
        if result_id not in analyses:
            raise ResultError("RESULT_NOT_REGISTERED", "Choose a result ID returned by inspect_project.")
        if _object(analyses[result_id]).get("type") != BACK_EMF_TYPE:
            raise ResultError("RESULT_UNSUPPORTED", "This version reads saved PMSM Back EMF results.")

        directory = self._case_dir(project, result_id)
        source = self._checked_path(directory / "back_emf.json")
        result, fingerprint = _read_json(source, "RESULT")
        if _object(result.get("metaData")).get("Type") != BACK_EMF_TYPE:
            raise ResultError("RESULT_INVALID", "back_emf.json has an unexpected result type.")
        time = _series(result, "Time", {"s"})
        angle = _series(result, "Electrical Position", {"deg", "deg."})
        voltages = _object(result.get("Induced Voltage"))
        if set(voltages) - {"Phase1", "Phase2", "Phase3"}:
            raise ResultError("RESULT_UNSUPPORTED", "This waveform preset supports three phase voltages.")
        phase = [_series(voltages, f"Phase{index}", {"V"}) for index in (1, 2, 3)]
        if any(len(series) != len(time) for series in (angle, *phase)):
            raise ResultError("RESULT_INVALID", "Time, angle, and voltage series must have identical lengths.")
        angle_steps = np.diff(angle)
        if not np.all(np.diff(time) > 0) or not (np.all(angle_steps > 0) or np.all(angle_steps < 0)):
            raise ResultError("RESULT_INVALID", "Expected strictly ordered time and electrical angle samples.")
        try:
            with np.errstate(over="raise"):
                voltage = np.stack((*phase, phase[0] - phase[1]))
        except FloatingPointError as error:
            raise ResultError("RESULT_INVALID", "Line voltage is outside the supported numeric range.") from error
        speed = self._saved_speed(directory, result_id)
        torque = _object(result.get("Torque"))
        cogging = _series(torque, "Rotor", {"Nm"}) if "Rotor" in torque else None
        if cogging is not None and len(cogging) != len(time):
            raise ResultError("RESULT_INVALID", "Rotor torque must align with the time and angle samples.")
        return BackEmf(self._relative(project), result_id, self._relative(source), fingerprint,
                       speed, time, angle, voltage, cogging)

    def _saved_speed(self, directory: Path, result_id: str) -> float | None:
        path = self._checked_path(directory / f"{result_id}.json")
        if not path.is_file():
            return None
        try:
            saved_input, _ = _read_json(path, "CASE_INPUT")
        except ResultError:
            return None
        functions = saved_input.get("18_Time_Function")
        if isinstance(functions, list):
            for entry in functions:
                data = _object(entry)
                if data.get("TIME_ID") == 9999:
                    speed = _literal_number(data.get("C1"))
                    return speed / 6 if speed is not None else None
        return None

    def _supported_result(self, project_path: str, result_id: str) -> tuple[Path, str]:
        project, document, _ = self._project(project_path)
        if result_id not in document["analyses"]:
            raise ResultError("RESULT_NOT_REGISTERED", "Choose a result ID returned by inspect_project.")
        kind = _object(document["analyses"][result_id]).get("type")
        if kind not in RESULT_TYPES:
            raise ResultError("RESULT_UNSUPPORTED", "Choose a supported motor analysis.")
        return project, kind

    def _sweep_summary(self, project: Path, result_id: str, kind: str) -> dict[str, Any]:
        from .sweep_results import PRESETS, summarize_sweep

        source = self._checked_path(self._case_dir(project, result_id) / f"{result_id}_em2bm.json")
        document, fingerprint = _read_json(source, "RESULT")
        return {
            "schema_version": SCHEMA_VERSION, "project_path": self._relative(project), "result_id": result_id,
            "result_path": self._relative(source), "result_sha256": fingerprint, "analysis_type": kind,
            "preset": PRESETS[kind], **summarize_sweep(document, kind),
        }

    def _efficiency_data(self, project: Path, result_id: str) -> tuple[dict, dict]:
        from .efficiency_results import validate

        source = self._checked_path(self._case_dir(project, result_id) / EFFICIENCY_RESULT)
        document, fingerprint = _read_json(source, "RESULT")
        return validate(document), {
            "schema_version": SCHEMA_VERSION, "project_path": self._relative(project), "result_id": result_id,
            "result_path": self._relative(source), "result_sha256": fingerprint, "analysis_type": EFFICIENCY_TYPE,
            "preset": EFFICIENCY_PRESET,
        }

    def efficiency_point(self, project_path: str, result_id: str, application: str,
                         speed_rpm: float, torque_nm: float) -> dict:
        from .efficiency_results import select_map_point

        project, kind = self._supported_result(project_path, result_id)
        if kind != EFFICIENCY_TYPE:
            raise ResultError("RESULT_UNSUPPORTED", "Choose a saved P4 efficiency result.")
        document, provenance = self._efficiency_data(project, result_id)
        return provenance | {"model_state": document["model_state"], "production_use_allowed": False,
                             "point": select_map_point(document, application, speed_rpm, torque_nm)}

    def direct_loss_point(self, project_path: str, result_id: str, frequency_hz: float,
                          current_rms_a: float, beta_deg: float) -> dict:
        from .efficiency_results import select_direct_point

        project, kind = self._supported_result(project_path, result_id)
        if kind != EFFICIENCY_TYPE:
            raise ResultError("RESULT_UNSUPPORTED", "Choose a saved P4 efficiency result.")
        document, provenance = self._efficiency_data(project, result_id)
        return provenance | {"materials": document["conditions"]["materials"],
                             "point": select_direct_point(document, frequency_hz, current_rms_a, beta_deg)}

    def summarize_result(self, project_path: str, result_id: str) -> dict[str, Any]:
        project, kind = self._supported_result(project_path, result_id)
        if kind == BACK_EMF_TYPE:
            return _summarize(self._load_waveform(project_path, result_id))
        if kind == EFFICIENCY_TYPE:
            from .efficiency_results import summarize

            document, provenance = self._efficiency_data(project, result_id)
            return provenance | summarize(document)
        return self._sweep_summary(project, result_id, kind)

    def export_plot(self, project_path: str, result_id: str, preset: str | None = None) -> dict[str, Any]:
        from .plotting import write_cogging, write_sweep, write_waveforms
        from .sweep_results import PRESETS, TORQUE_BETA_PRESET, TORQUE_KIND

        project, kind = self._supported_result(project_path, result_id)
        if kind == EFFICIENCY_TYPE:
            from .efficiency_results import write_export

            if preset not in (None, EFFICIENCY_PRESET, DIRECT_LOSS_PRESET, LOSS_MAP_PRESET):
                raise ResultError("UNSUPPORTED_PRESET", "Use efficiency_map, direct_loss_breakdown or loss_maps.")
            expected = preset or EFFICIENCY_PRESET
            document, summary = self._efficiency_data(project, result_id)
            summary.update(map_point_count=len(document["map_points"]), direct_case_count=len(document["direct_losses"]))
        else:
            if kind == BACK_EMF_TYPE:
                allowed = (WAVEFORM_PRESET, COGGING_PRESET)
            elif kind == TORQUE_KIND:
                allowed = (PRESETS[kind], TORQUE_BETA_PRESET)
            else:
                allowed = (PRESETS[kind],)
            expected = allowed[0] if preset is None else preset
            if expected not in allowed:
                raise ResultError("UNSUPPORTED_PRESET", f"Choose a preset from {', '.join(allowed)}.")
            if kind == BACK_EMF_TYPE:
                waveform = self._load_waveform(project_path, result_id)
                if expected == COGGING_PRESET and waveform.cogging_nm is None:
                    raise ResultError("RESULT_UNAVAILABLE", "The saved Back EMF result has no rotor torque series.")
                summary = _summarize(waveform)
            else:
                summary = self._sweep_summary(project, result_id, kind)
        try:
            self.output_root.mkdir(parents=True, exist_ok=True)
            destination = Path(mkdtemp(prefix=f"{expected}-", dir=self.output_root))
        except OSError as error:
            raise ResultError("EXPORT_FAILED", "Cannot create a directory under the configured output root.") from error
        try:
            if kind == EFFICIENCY_TYPE:
                artifacts = write_export(destination, document, expected)
            elif expected == COGGING_PRESET:
                artifacts = write_cogging(destination, waveform)
            elif kind == BACK_EMF_TYPE:
                artifacts = write_waveforms(destination, waveform, summary)
            else:
                artifacts = write_sweep(destination, summary, expected)
        except Exception as error:
            rmtree(destination, ignore_errors=True)
            raise ResultError("EXPORT_FAILED", "Plot rendering or CSV writing failed.") from error
        count = {key: summary[key] for key in ("sample_count", "case_count", "sample_count_per_case") if key in summary}
        return {
            "schema_version": SCHEMA_VERSION, "project_path": self._relative(project), "result_id": result_id,
            "result_sha256": summary["result_sha256"], "preset": expected, **count,
            "artifacts": [
                {"path": path.relative_to(self.output_root).as_posix(), "absolute_path": str(path), "mime_type": mime}
                for path, mime in artifacts
            ],
        }
