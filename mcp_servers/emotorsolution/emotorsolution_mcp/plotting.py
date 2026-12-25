"""The fixed, headless Back EMF waveform preset."""

import csv
import os
from pathlib import Path

from .service import BackEmf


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


def write_sweep(destination: Path, summary: dict) -> list[tuple[Path, str]]:
    from .sweep_results import DQ_KIND

    Figure, FigureCanvasAgg = _headless_figure()
    kind = summary["analysis_type"]
    preset = summary["preset"]
    figure = Figure(figsize=(8.8, 5.4), layout="constrained")
    FigureCanvasAgg(figure)
    axes = figure.subplots()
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
        for beta in sorted({row["beta_deg"] for row in rows}):
            selected = [row for row in rows if row["beta_deg"] == beta]
            axes.plot([row["current_rms_a"] for row in selected], [row["mean_torque_nm"] for row in selected],
                      marker="o", label=f"Beta {beta:g} deg")
        axes.set_ylabel("Mean torque [N m]")
        axes.set_title("Current vs Torque")
    axes.set_xlabel("Phase current [Arms]")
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
