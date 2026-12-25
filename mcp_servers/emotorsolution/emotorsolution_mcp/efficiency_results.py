"""MCP summaries, operating-point lookups and exports for P4 results."""

from collections import Counter
import csv
import math

import numpy as np

from .service import ResultError

LOSS_COLUMNS = (
    "stator_eddy_w", "stator_hysteresis_w", "rotor_eddy_w", "rotor_hysteresis_w", "pm_eddy_w",
)
MAP_COLUMNS = (
    "application", "speed_rpm", "requested_torque_nm", "status", "feasible", "converged",
    "electrical_frequency_hz", "torque_nm", "current_arms", "im0_arms", "beta_deg", "voltage_v",
    "output_power_w", "input_power_w", "copper_loss_w", "stator_iron_loss_w", "rotor_iron_loss_w",
    "iron_loss_w", "magnet_loss_w", "total_loss_w", "efficiency_percent", *LOSS_COLUMNS,
    "dq_input_power_w", "power_balance_residual_w", "input_power_from_losses_w",
    "efficiency_pout_pin_percent", "affects_operating_point_search",
)
DIRECT_COLUMNS = (
    "operating_point_id", "role", "speed_rpm", "frequency_hz", "current_rms_a", "beta_deg",
    "stator_iron_loss_w", "rotor_iron_loss_w", *LOSS_COLUMNS, "iron_pm_total_w",
)


def mask_reason(row):
    return row["status"] != "OK" or row["feasible"] is not True or row["converged"] is not True


def _match(a, b):
    return math.isclose(a, b, rel_tol=1e-10, abs_tol=1e-10)


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def validate(document):
    try:
        conditions = document["conditions"]
        speeds, torques = conditions["speed_rpm"], conditions["torque_nm"]
        applications = conditions["applications"]
        direct, points = document["direct_losses"], document["map_points"]
        keys = {(row["application"], row["speed_rpm"], row["requested_torque_nm"]) for row in points}
        expected = {(mode, rpm, torque) for mode in applications for rpm in speeds for torque in torques}
        if (document["schema_version"] != "1.0" or not direct or not expected
                or len(points) != len(keys) or keys != expected
                or not any(row["role"] == "training" for row in direct)
                or document["production_use_allowed"] is not False):
            raise ValueError("Invalid result schema, grid or purpose.")
        for row in direct:
            if not all(_number(row[key]) and row[key] >= 0 for key in LOSS_COLUMNS):
                raise ValueError("Direct loss value is missing or invalid.")
        for row in points:
            value = row["efficiency_percent"]
            if mask_reason(row):
                if any(row.get(key) is not None for key in MAP_COLUMNS[6:]):
                    raise ValueError("Masked points must have null quantities.")
            elif (not _number(value) or not 0 <= value <= 100 or not all(
                    _number(row[key]) and row[key] >= 0
                    for key in ("copper_loss_w", "iron_loss_w", "magnet_loss_w"))):
                raise ValueError("Efficiency or plotted loss is missing or out of range.")
    except (KeyError, TypeError, ValueError) as error:
        raise ResultError("RESULT_INVALID", f"P4 results are invalid: {error}") from error
    return document


def summarize(document):
    points = document["map_points"]
    direct = document["direct_losses"]
    center = representative(direct)
    applications = {}
    for mode in document["conditions"]["applications"]:
        rows = [row for row in points if row["application"] == mode]
        evaluated = [row for row in rows if not mask_reason(row)]
        best = max(evaluated, key=lambda row: row["efficiency_percent"], default=None)
        applications[mode] = {
            "evaluated": len(evaluated), "masked": len(rows) - len(evaluated),
            "status_counts": dict(Counter(row["status"] for row in rows)),
            "best_efficiency_point": best,
        }
    conditions = document["conditions"]
    return {
        "source_job_id": document["source_job_id"], "model_state": document["model_state"],
        "purpose": conditions["purpose"], "production_use_allowed": document["production_use_allowed"],
        "strategy": document["strategy"], "validation": document["validation"], "model_axes": document["model_axes"],
        "material_inputs": conditions["materials"], "frequency_model_sha256": document["frequency_model_sha256"],
        "direct_case_count": len(direct), "direct_case_roles": dict(Counter(row["role"] for row in direct)),
        "representative_direct_point": center, "map_point_count": len(points), "applications": applications,
        "speed_rpm": conditions["speed_rpm"], "requested_torque_nm": conditions["torque_nm"],
    }


def representative(direct):
    training = [row for row in direct if row["role"] == "training"]
    frequencies = sorted({row["frequency_hz"] for row in training})
    currents = sorted({row["current_rms_a"] for row in training})
    middle_f, middle_i = frequencies[len(frequencies) // 2], currents[len(currents) // 2]
    return min(training, key=lambda row: (abs(row["frequency_hz"] - middle_f),
                                          abs(row["current_rms_a"] - middle_i), abs(row["beta_deg"])))


def select_map_point(document, application, speed_rpm, torque_nm):
    if not _number(speed_rpm) or not _number(torque_nm):
        raise ResultError("OPERATING_POINT_INVALID", "Provide finite speed and torque.")
    for row in document["map_points"]:
        if (row["application"] == application and _match(row["speed_rpm"], speed_rpm)
                and _match(row["requested_torque_nm"], torque_nm)):
            return row
    raise ResultError("OPERATING_POINT_NOT_IN_MAP", "Choose saved speed, torque and application axes. No extrapolation.")


def select_direct_point(document, frequency_hz, current_rms_a, beta_deg):
    if not all(_number(value) for value in (frequency_hz, current_rms_a, beta_deg)):
        raise ResultError("OPERATING_POINT_INVALID", "Provide finite frequency, current and beta.")
    for row in document["direct_losses"]:
        if (_match(row["frequency_hz"], frequency_hz) and _match(row["current_rms_a"], current_rms_a)
                and _match(row["beta_deg"], beta_deg)):
            return row
    raise ResultError("DIRECT_POINT_NOT_SAVED", "The requested direct FEM operating point was not calculated.")


def _edges(axis):
    values = np.array(axis, dtype=float)
    if len(values) == 1:
        width = max(abs(values[0]) * 0.05, 0.01)
        return values[0] + np.array([-width, width])
    middle = (values[:-1] + values[1:]) / 2
    return np.concatenate(([2 * values[0] - middle[0]], middle, [2 * values[-1] - middle[-1]]))


def plot_map(fig, document, quantities):
    from matplotlib import colormaps
    from matplotlib.patches import Patch

    conditions = document["conditions"]
    speeds, torques = conditions["speed_rpm"], conditions["torque_nm"]
    modes = conditions["applications"]
    rows = document["map_points"]
    evaluated = [row for row in rows if not mask_reason(row)]
    cmap = colormaps["viridis"].with_extremes(bad="#d3d8df")
    axes = fig.subplots(len(quantities), len(modes), squeeze=False, sharex=True, sharey=True)
    labels = {"postprocess": "NT postprocessing", "combined_conductance": "NT combined conductance"}
    for index, (key, color_label) in enumerate(quantities):
        grid = {(row["application"], row["speed_rpm"], row["requested_torque_nm"]): row[key]
                for row in evaluated}
        values = list(grid.values())
        low, high = (min(values), max(values)) if values else (0, 1)
        for ax, mode in zip(axes[index], modes, strict=True):
            z = [[grid.get((mode, rpm, torque), np.nan) for rpm in speeds] for torque in torques]
            image = ax.pcolormesh(_edges(speeds), _edges(torques), np.ma.masked_invalid(z),
                                  cmap=cmap, vmin=low, vmax=high, shading="flat")
            if index == 0:
                ax.set_title(labels[mode])
            if index == len(quantities) - 1:
                ax.set_xlabel("Speed (rpm)")
        axes[index, 0].set_ylabel("Requested torque (N·m)")
        fig.colorbar(image, ax=axes[index], label=color_label, shrink=0.85)
    if len(evaluated) < len(rows):
        axes[0, 0].legend(handles=[Patch(facecolor="#d3d8df", label="Unavailable")], loc="lower right")
    name = "Motor efficiency" if len(quantities) == 1 else "Full motor losses"
    fig.suptitle(f"{name} · experimental · {document['model_state']}")


def plot_losses(fig, document):
    direct = document["direct_losses"]
    point = representative(direct)
    rows = sorted((row for row in direct if row["role"] == "training"
                   and row["current_rms_a"] == point["current_rms_a"] and row["beta_deg"] == point["beta_deg"]),
                  key=lambda row: row["frequency_hz"])
    ax, parts = fig.subplots(1, 2, gridspec_kw={"width_ratios": [1.5, 1]})
    categories = ("Stator eddy", "Stator hysteresis", "Rotor eddy", "Rotor hysteresis", "PM eddy")
    colors = ("#337ca0", "#71b0cb", "#d06d30", "#e6a36c", "#6648a1")
    positions = np.arange(len(rows))
    bottom = np.zeros(len(rows))
    for key, label, color in zip(LOSS_COLUMNS, categories, colors, strict=True):
        values = [row[key] for row in rows]
        ax.bar(positions, values, bottom=bottom, label=label, color=color)
        bottom += values
    ax.set_xticks(positions, [f"{row['frequency_hz']:g}" for row in rows])
    ax.set(xlabel="Electrical frequency (Hz)", ylabel="Full motor loss (W)",
           title=f"{point['current_rms_a']:g} Arms · β {point['beta_deg']:g}°")
    ax.legend(fontsize=8)
    values = [point[key] for key in LOSS_COLUMNS]
    parts.barh(categories, values, color=colors)
    if all(value > 0 for value in values):
        parts.set_xscale("log")
    parts.invert_yaxis()
    parts.set(xlabel="Full motor loss (W)", title=f"At {point['frequency_hz']:g} Hz")
    fig.suptitle("Direct FEM loss breakdown · experimental material inputs")


def write_export(destination, document, preset):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    is_map = preset != "direct_loss_breakdown"
    columns = MAP_COLUMNS if is_map else DIRECT_COLUMNS
    values = document["map_points" if is_map else "direct_losses"]
    csv_path = destination / f"{preset}.csv"
    with csv_path.open("w", newline="", encoding="utf-8-sig") as stream:
        context = {"purpose": document["conditions"]["purpose"], "model_state": document["model_state"],
                   "independent_validation_passed": document["validation"]["passed"],
                   "production_use_allowed": document["production_use_allowed"]}
        writer = csv.DictWriter(stream, fieldnames=(*columns, *context), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(row | context for row in values)
    png_path = destination / f"{preset}.png"
    fig = Figure(figsize=(10.5, 9.3 if preset == "loss_maps" else 4.8), layout="constrained")
    canvas = FigureCanvasAgg(fig)
    if preset == "loss_maps":
        plot_map(fig, document, [("copper_loss_w", "Copper (W)"), ("iron_loss_w", "Iron (W)"),
                                 ("magnet_loss_w", "PM eddy current (W)")])
    elif is_map:
        plot_map(fig, document, [("efficiency_percent", "Efficiency (%)")])
    else:
        plot_losses(fig, document)
    canvas.print_png(png_path)
    return [(png_path, "image/png"), (csv_path, "text/csv")]
