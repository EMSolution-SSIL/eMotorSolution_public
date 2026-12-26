"""Validate and reduce the product's saved dq and torque EM2BM series."""

import math

from .service import ResultError, _object, _series

DQ_KIND = "PMSM_dq_Analysis"
TORQUE_KIND = "PMSM_Torque_Current"
TORQUE_BETA_PRESET = "torque_vs_beta"
PRESETS = {DQ_KIND: "dq_inductance", TORQUE_KIND: "torque_vs_current"}


def _axis(data, key):
    axis = data.get(key)
    if (not isinstance(axis, list) or not axis or
            any(type(item) not in (int, float) or not math.isfinite(item) for item in axis)
            or len(axis) != len(set(axis))):
        raise ResultError("RESULT_INVALID", f"Missing or invalid EM2BM axis: {key}")
    return axis


def summarize_sweep(document, kind):
    axes = _object(document.get("dataStructure"))
    if (axes.get("imUnit"), axes.get("betaUnit"), axes.get("angleUnit")) != ("Arms", "deg", "deg"):
        raise ResultError("RESULT_INVALID", "Expected EM2BM current in Arms and angles in degrees.")
    currents = _axis(axes, "imValues")
    phases = _axis(axes, "betaValues")
    angles = _axis(axes, "angleValues")
    if len(angles) < 2 or any(right <= left for left, right in zip(angles, angles[1:])):
        raise ResultError("RESULT_INVALID", "Expected increasing electrical angle samples.")
    if currents[0] < 0 or currents != sorted(currents):
        raise ResultError("RESULT_INVALID", "Expected increasing, nonnegative RMS currents.")
    data = _object(document.get("resultData"))
    torque = _object(data.get("Torque"))
    flux = _object(data.get("dq Fluxes"))
    records = []
    by_point = {}
    for current in currents:
        current_key = f"{current}Arms"
        for beta in phases:
            phase = f"{beta}deg"
            waveform = _series(_object(torque.get(current_key)), phase, {"Nm"})
            if len(waveform) != len(angles):
                raise ResultError("RESULT_INVALID", f"Unexpected torque sample count at {current_key}, {phase}.")
            point = {"current_rms_a": current, "beta_deg": beta, "mean_torque_nm": float(waveform.mean()),
                     "window_torque_peak_to_peak_nm": float(waveform.max() - waveform.min())}
            if kind == DQ_KIND:
                for axis in ("d", "q"):
                    samples = _series(_object(_object(flux.get(f"{axis}-Flux")).get(current_key)), phase, {"Wb"})
                    if len(samples) != len(angles):
                        raise ResultError("RESULT_INVALID", f"Unexpected flux sample count at {current_key}, {phase}.")
                    point[f"mean_{axis}_flux_wb"] = float(samples.mean())
            records.append(point)
            by_point[(current, beta)] = point

    result = {"case_count": len(records), "sample_count_per_case": len(angles),
              "electrical_angle_range_deg": [angles[0], angles[-1]], "operating_points": records}
    if kind == DQ_KIND:
        if 0 not in currents or not {-90, 0, 90}.issubset(phases) or len(currents) < 2:
            raise ResultError("RESULT_INVALID", "dq inductance requires 0 Arms and beta -90, 0 and 90 degrees.")
        mag = by_point[0, 0]["mean_d_flux_wb"]
        result["magnet_d_flux_wb"] = mag
        result["inductances"] = [
            {
                "current_rms_a": current,
                "ld_positive_mh": 1000 * (by_point[current, -90]["mean_d_flux_wb"] - mag) / (math.sqrt(3) * current),
                "ld_negative_mh": 1000 * (mag - by_point[current, 90]["mean_d_flux_wb"]) / (math.sqrt(3) * current),
                "lq_mh": 1000 * by_point[current, 0]["mean_q_flux_wb"] / (math.sqrt(3) * current),
            }
            for current in currents if current > 0
        ]
    return result
