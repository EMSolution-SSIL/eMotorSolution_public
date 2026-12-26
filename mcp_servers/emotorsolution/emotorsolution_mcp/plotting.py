"""Headless plot and CSV presets for PMSM basic characteristics."""

import csv
import os
from pathlib import Path

from .service import BackEmf, COGGING_PRESET


def _headless_figure():
    # The Windows MCP launcher forwards SystemRoot. Matplotlib also looks for WINDIR.
    if os.name == "nt" and (system_root := os.environ.get("SYSTEMROOT")):
        os.environ.setdefault("WINDIR", system_root)
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    return Figure, FigureCanvasAgg


def write_waveforms(destination: Path, waveform: BackEmf, summary: dict) -> list[tuple[Path, str]]:
    Figure, FigureCanvasAgg = _headless_figure()
    table = destination / "back_emf_waveforms.csv"
    with table.open("x", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("time_s", "electrical_angle_deg", "phase_1_V", "phase_2_V", "phase_3_V", "line_1_2_V"))
        writer.writerows(zip(waveform.time_s, waveform.angle_deg, *waveform.voltage_v, strict=True))

    figure = Figure(figsize=(9, 5.8), layout="constrained")
    FigureCanvasAgg(figure)
    phases, line = figure.subplots(2, 1, sharex=True)
    for number, values in enumerate(waveform.voltage_v[:3], start=1):
        phases.plot(waveform.angle_deg, values, linewidth=1.7, label=f"Phase {number}")
    line.plot(waveform.angle_deg, waveform.voltage_v[3], color="#344582", linewidth=1.7, label="Line 1–2")
    for axis in (phases, line):
        axis.grid(alpha=0.25)
        axis.legend(loc="upper right")
        axis.set_ylabel("Induced voltage [V]")
    line.set_xlabel("Electrical angle [deg]")

    title = [Path(waveform.project_path).stem, waveform.result_id]
    if waveform.rotor_speed_rpm is not None:
        title.append(f"{waveform.rotor_speed_rpm:g} rpm")
    frequency = summary["electrical_frequency_hz"]
    if frequency is not None:
        title.append(f"{frequency:g} Hz")
    figure.suptitle(" | ".join(title), parse_math=False)

    image = destination / "back_emf_waveforms.png"
    figure.savefig(image, dpi=160)
    return [(image, "image/png"), (table, "text/csv")]


def write_cogging(destination: Path, waveform: BackEmf) -> list[tuple[Path, str]]:
    Figure, FigureCanvasAgg = _headless_figure()
    table = destination / f"{COGGING_PRESET}.csv"
    with table.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("time_s", "electrical_angle_deg", "cogging_torque_Nm"))
        writer.writerows(zip(waveform.time_s, waveform.angle_deg, waveform.cogging_nm, strict=True))
    figure = Figure(figsize=(8.8, 4.4), layout="constrained")
    FigureCanvasAgg(figure)
    axes = figure.subplots()
    axes.plot(waveform.angle_deg, waveform.cogging_nm, color="#344582", linewidth=1.5)
    axes.set(xlabel="Electrical angle [deg]", ylabel="Rotor torque [N m]",
             title="Cogging torque | Open circuit")
    axes.grid(alpha=0.25)
    image = destination / f"{COGGING_PRESET}.png"
    figure.savefig(image, dpi=160)
    return [(image, "image/png"), (table, "text/csv")]


def write_sweep(destination: Path, summary: dict, preset: str) -> list[tuple[Path, str]]:
    from .sweep_results import DQ_KIND, TORQUE_BETA_PRESET

    Figure, FigureCanvasAgg = _headless_figure()
    kind = summary["analysis_type"]
    figure = Figure(figsize=(8.8, 5.4), layout="constrained")
    FigureCanvasAgg(figure)
    axes = figure.subplots()
    x_label = "Phase current [Arms]"
    if kind == DQ_KIND:
        inductances = summary["inductances"]
        for key, label in (("ld_positive_mh", "Ld (+Id)"), ("ld_negative_mh", "Ld (-Id)"), ("lq_mh", "Lq")):
            axes.plot([row["current_rms_a"] for row in inductances], [row[key] for row in inductances], marker="o", label=label)
        axes.set_ylabel("Apparent inductance [mH]")
        axes.set_title("dq Analysis")
        by_current = {row["current_rms_a"]: row for row in inductances}
        rows = []
        for row in summary["operating_points"]:
            values = dict(row)
            values["magnet_d_flux_wb"] = summary["magnet_d_flux_wb"]
            for key in ("ld_positive_mh", "ld_negative_mh", "lq_mh"):
                values[key] = by_current.get(row["current_rms_a"], {}).get(key)
            rows.append(values)
    else:
        rows = summary["operating_points"]
        if preset == TORQUE_BETA_PRESET:
            x_key, group_key = "beta_deg", "current_rms_a"
            x_label, group_label = "Current advance angle beta [deg]", "{:g} Arms"
            axes.set_title("Torque vs Current Advance Angle")
        else:
            x_key, group_key = "current_rms_a", "beta_deg"
            group_label = "Beta {:g} deg"
            axes.set_title("Current vs Torque")
        for group in sorted({row[group_key] for row in rows}):
            selected = sorted((row for row in rows if row[group_key] == group), key=lambda row: row[x_key])
            axes.plot([row[x_key] for row in selected], [row["mean_torque_nm"] for row in selected],
                      marker="o", label=group_label.format(group))
        axes.set_ylabel("Mean torque [N m]")
    axes.set_xlabel(x_label)
    axes.grid(alpha=0.25)
    axes.legend()
    table = destination / f"{preset}.csv"
    with table.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    image = destination / f"{preset}.png"
    figure.savefig(image, dpi=160)
    return [(image, "image/png"), (table, "text/csv")]
