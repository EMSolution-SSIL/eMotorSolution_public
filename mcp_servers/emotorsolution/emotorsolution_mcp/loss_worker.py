from __future__ import annotations

import json
import os
from pathlib import Path
from shutil import copyfile
from tempfile import gettempdir

from .efficiency_studies import EFFICIENCY_ID, SOURCE_FILES
from .jobs import fingerprint
from .service import EFFICIENCY_RESULT, ResultError, _read_json


def solve_efficiency(config, queue, job, plan, run_bridge, copy_input):
    if config.runtime() != plan["runtime"] or fingerprint(config.solver_python) != plan["solver_python_sha256"]:
        raise ResultError("STUDY_INPUT_CHANGED", "The configured solver changed after loss planning.")
    job_id = job["job_id"]
    origin = job
    while origin["retry_of"] is not None:
        origin = queue.get_job(origin["retry_of"])
    base = Path(os.environ.get("EMOTOR_LOSS_WORK_ROOT") or gettempdir()).resolve()
    scratch = base / f"emotor-loss-{origin['job_id']}"
    if not str(scratch).isascii():
        raise ResultError("LOSS_WORK_ROOT_INVALID", "Set EMOTOR_LOSS_WORK_ROOT to a writable ASCII path.")
    base.mkdir(parents=True, exist_ok=True)
    if scratch.resolve() != scratch:
        raise ResultError("LOSS_WORK_ROOT_INVALID", "The loss study directory cannot be a link.")
    run = queue.root / "runs" / job_id
    run.mkdir()
    wire_plan = json.dumps(plan, indent=2, sort_keys=True, allow_nan=False) + "\n"
    (run / "plan.json").write_text(wire_plan, encoding="utf-8")
    source = queue.root / "runs" / plan["source_job_id"]
    for name, expected in plan["source_hashes"].items():
        if fingerprint(source / name) != expected:
            raise ResultError("LOSS_SOURCE_CHANGED", f"P3 source changed after planning: {name}.")
    scratch.mkdir(exist_ok=job["retry_of"] is not None)
    plan_file = scratch / "plan.json"
    if plan_file.exists():
        if plan_file.read_text(encoding="utf-8") != wire_plan:
            raise ResultError("LOSS_SOURCE_CHANGED", "The staged loss plan changed.")
    else:
        plan_file.write_text(wire_plan, encoding="utf-8")
    for name, target in SOURCE_FILES.items():
        staged = scratch / target
        expected = plan["source_hashes"][name]
        if not staged.is_file():
            copy_input(source / name, staged, expected)
        elif fingerprint(staged) != expected:
            raise ResultError("LOSS_SOURCE_CHANGED", f"The staged P3 input changed: {name}.")
    run_bridge(config, queue, job, plan, run, "solver_efficiency.py", plan_file, scratch)
    if queue.get_job(job_id)["cancel_requested"]:
        return
    receipt, _ = _read_json(scratch / "run_receipt.json", "RESULT")
    case = scratch / EFFICIENCY_ID
    result, revision = _read_json(case / EFFICIENCY_RESULT, "RESULT")
    if (receipt["completed_steps"] != job["steps_total"] or receipt["direct_cases"] != plan["direct_cases"]
            or receipt["map_points"] != plan["map_points"] or receipt["result_sha256"] != revision
            or receipt["source_hashes"] != plan["source_hashes"] or receipt["gui_loaded"]
            or len(result["map_points"]) != plan["map_points"]
            or len(result["direct_losses"]) != plan["direct_cases"]
            or not any(row["efficiency_percent"] is not None for row in result["map_points"])):
        raise ResultError("SOLVER_FAILED", "P4 receipt, maps or direct FEM cases did not match the plan.")
    dest = run / EFFICIENCY_ID
    dest.mkdir()
    for name in (EFFICIENCY_RESULT, "Efficiency_Map.json", "frequency_loss_model.json", "validation_report.json",
                 "loss_summary.json", "nt_settings.json", "source_em2bm.json", "pre_geom2D.msh", "rotor_mesh2D.msh"):
        copyfile(case / name, dest / name)
    for name in ("Project.json", "run_receipt.json", "direct_receipt.json"):
        copyfile(scratch / name, run / name)
    queue.update_progress(job_id, "validation", job["steps_total"])
