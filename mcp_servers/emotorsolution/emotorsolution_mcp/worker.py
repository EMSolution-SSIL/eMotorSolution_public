"""Independent local worker for the local study queue."""

import argparse
from dataclasses import replace
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import subprocess
import time

from .jobs import BackEmfConfig, JobQueue, PROJECT_FILE, RESULT_ID
from .loss_worker import solve_efficiency
from .motor_studies import BASIC_RESULTS, MOTOR_PROJECT, prepared_path
from .runtime_env import product_environment
from .service import ProjectResults, ResultError

CALCULATING = re.compile(r"^Calculating Step No\.\s*(\d+)\s*/\s*(\d+)")


def _copy_input(source: Path, target: Path, expected_sha: str) -> None:
    content = source.read_bytes()
    if sha256(content).hexdigest() != expected_sha:
        raise ResultError("STUDY_INPUT_CHANGED", f"Configured input changed after planning: {source.name}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as destination:
        destination.write(content)


def run_bridge(config, queue, job, plan, directory, bridge_name, plan_path, work_directory):
    bridge = Path(__file__).with_name(bridge_name)
    environment = product_environment(config.solver_python, queue.root / "mpl-config")

    job_id = job["job_id"]
    stage, completed = "starting", 0
    with (directory / "solver.log").open("x", encoding="utf-8", buffering=1) as log, subprocess.Popen(
        [str(config.solver_python), "-u", str(bridge), str(plan_path), str(queue.database), job_id],
        cwd=work_directory, env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
    ) as process:
        try:
            for line in process.stdout:
                log.write(line)
                text = line.strip()
                if text.startswith("EMOTOR_STAGE "):
                    stage = text.removeprefix("EMOTOR_STAGE ")
                elif text.startswith("EMOTOR_PROGRESS "):
                    completed = int(text.removeprefix("EMOTOR_PROGRESS "))
                elif stage in ("static", "transient") and (match := CALCULATING.match(text)):
                    now, total = map(int, match.groups())
                    if total == plan["transient_calculation_steps"]:
                        stage, completed = "transient", max(0, min(total, now - 1))
                elif text.startswith("Postprocessing Step") and stage in ("transient", "postprocessing"):
                    stage, completed = "postprocessing", plan["transient_calculation_steps"]
                else:
                    continue
                queue.update_progress(job_id, stage, completed)
        except KeyboardInterrupt:
            process.terminate()
            raise
        status = process.wait()
    if queue.get_job(job_id)["cancel_requested"]:
        return
    if status != 0:
        raise ResultError("SOLVER_FAILED", f"The solver process exited with code {status}. Check solver.log.")


def _solve(config: BackEmfConfig, queue: JobQueue, job: dict, plan: dict) -> None:
    if plan["analysis_type"] == "efficiency_map":
        if not queue.get_job(job["job_id"])["cancel_requested"]:
            solve_efficiency(config, queue, job, plan, run_bridge, _copy_input)
        return
    basic = plan["analysis_type"] == "basic_characteristics"
    project_file = MOTOR_PROJECT if basic else PROJECT_FILE
    if basic:
        directory, _ = prepared_path(queue.root, plan["model_id"])
        config = replace(config, template_project=directory / project_file)
    if config.runtime() != plan["runtime"] or config.input_hashes() != plan["input_hashes"]:
        raise ResultError("STUDY_INPUT_CHANGED", "The registered input or runtime changed. Create a new plan.")
    job_id = job["job_id"]
    if queue.get_job(job_id)["cancel_requested"]:
        return
    directory = queue.root / "runs" / job_id
    directory.mkdir(parents=True, exist_ok=False)
    (directory / "plan.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    _copy_input(config.template_project, directory / project_file, plan["input_hashes"]["project_sha256"])
    _copy_input(config.template_script, directory / "Scripts" / "main.py", plan["input_hashes"]["script_sha256"])
    run_bridge(config, queue, job, plan, directory, "solver_basic.py" if basic else "solver_back_emf.py",
               directory / "plan.json", directory)
    if queue.get_job(job_id)["cancel_requested"]:
        return
    if not (directory / "run_receipt.json").is_file():
        raise ResultError("SOLVER_FAILED", "The solver process did not record successful output validation.")
    results = ProjectResults(directory, directory)
    result = results.summarize_result(project_file, RESULT_ID)
    samples = plan["conditions"]["samples_per_electrical_cycle"]
    frequency = result["electrical_frequency_hz"]
    if (result["sample_count"] != samples or result["spectral_sample_count"] != samples
            or frequency is None or not math.isclose(frequency, plan["electrical_frequency_hz"], rel_tol=1e-5)):
        raise ResultError("SOLVER_FAILED", "Back EMF result does not match the planned sample count and frequency.")
    if basic:
        receipt = json.loads((directory / "run_receipt.json").read_text(encoding="utf-8"))
        if receipt.get("completed_steps") != job["steps_total"]:
            raise ResultError("SOLVER_FAILED", "The three analyses did not complete all planned steps.")
        for result_id, key in zip(BASIC_RESULTS[1:], ("dq_analysis", "torque_current"), strict=True):
            summary = results.summarize_result(project_file, result_id)
            if (summary["case_count"] != plan["case_counts"][key]
                    or summary["sample_count_per_case"] != plan["sweep_steps_per_case"]):
                raise ResultError("SOLVER_FAILED", f"{result_id} results do not match the planned sweep.")
    queue.update_progress(job_id, "validation", job["steps_total"])


def run_worker(config: BackEmfConfig, once: bool) -> None:
    queue = JobQueue(config.job_root)
    while True:
        item = queue.take_job()
        if item is None:
            time.sleep(0.5)
            continue
        job, plan = item
        job_id = job["job_id"]
        print(f"eMotorSolution job {job_id} started", flush=True)
        try:
            _solve(config, queue, job, plan)
        except KeyboardInterrupt:
            queue.finish_job(job_id, False, "The local worker was interrupted.")
            raise
        except Exception as error:
            queue.finish_job(job_id, False, str(error))
        else:
            queue.finish_job(job_id, True)
        print(f"eMotorSolution job {job_id} {queue.get_job(job_id)['state']}", flush=True)
        if once:
            return


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--back-emf-config", type=Path, required=True)
    parser.add_argument("--once", action="store_true", help="Wait for and process one queued job, then exit")
    args = parser.parse_args()
    try:
        config = BackEmfConfig.load(args.back_emf_config)
    except ResultError as error:
        parser.error(str(error))
    try:
        run_worker(config, args.once)
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    main()
