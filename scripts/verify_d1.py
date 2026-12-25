"""Run or recheck the documented D1 sample over real local stdio MCP."""

from argparse import ArgumentParser
from base64 import b64decode
import csv
from hashlib import sha256
import json
import math
from pathlib import Path
import sys

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local" / "d1"
RESULTS = {"BackEMF": 30, "dq_Analysis": 9, "Torque_vs_Current": 9}


async def call(session, name, **arguments):
    result = await session.call_tool(name, arguments)
    if result.isError or not result.structuredContent:
        raise RuntimeError(f"{name}: {result.content}")
    return result


async def submit(session):
    capabilities = (await call(session, "get_capabilities")).structuredContent
    if not capabilities["back_emf_execution_enabled"]:
        raise RuntimeError("The local study queue is not configured.")
    model = (await call(session, "prepare_motor", motor_spec="d1_motor_spec.json")).structuredContent
    assert (model["poles"], model["slots"], model["tangential_divisions"]) == (4, 6, 30)
    plan = (await call(session, "plan_motor_study", model_id=model["model_id"],
                       conditions_json="p3_basic_conditions.json")).structuredContent
    original = (await call(session, "submit_job", plan_id=plan["plan_id"])).structuredContent
    repeat = (await call(session, "submit_job", plan_id=plan["plan_id"])).structuredContent
    assert repeat["job_id"] == original["job_id"]
    return original["job_id"]


async def wait_for_job(session, job_id):
    states = []
    with anyio.fail_after(900):
        while True:
            job = (await call(session, "get_job", job_id=job_id)).structuredContent
            progress = {key: job[key] for key in ("state", "stage", "steps_completed", "steps_total")}
            if not states or states[-1] != progress:
                states.append(progress)
                print(progress, flush=True)
            if job["state"] in ("failed", "cancelled"):
                raise RuntimeError(f"Job {job_id} {job['state']}: {job.get('error')}")
            if job["state"] == "succeeded":
                return job, states
            await anyio.sleep(2)


def verify_artifacts(response, summary, row_count):
    export = response.structuredContent
    assert export["result_sha256"] == summary["result_sha256"]
    paths = {item["mime_type"]: Path(item["absolute_path"]) for item in export["artifacts"]}
    png = paths["image/png"].read_bytes()
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert any(item.type == "image" and b64decode(item.data) == png for item in response.content)
    with paths["text/csv"].open(encoding="utf-8-sig", newline="") as stream:
        assert len(list(csv.DictReader(stream))) == row_count
    return [{"file": str(path), "sha256": sha256(path.read_bytes()).hexdigest()} for path in paths.values()]


async def recheck(params, job_id):
    # A fresh client/server session opens the same durable job id.
    async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as session:
        await session.initialize()
        project = (await call(session, "inspect_project", job_id=job_id)).structuredContent
        assert (project["poles"], project["slots"], project["turns_per_coil"]) == (4, 6, 35)
        verified = {}
        for result_id, row_count in RESULTS.items():
            args = {"job_id": job_id, "result_id": result_id}
            summary = (await call(session, "summarize_result", **args)).structuredContent
            if result_id == "BackEMF":
                assert summary["sample_count"] == row_count
                assert math.isclose(summary["electrical_frequency_hz"], 50, abs_tol=1e-6)
                assert math.isclose(summary["voltage"]["phase_1"]["fundamental_rms_v"], 12.0058747, rel_tol=1e-3)
            else:
                assert summary["case_count"] == row_count and summary["sample_count_per_case"] == 10
                if result_id == "dq_Analysis":
                    assert math.isclose(summary["magnet_d_flux_wb"], 0.0669950909, rel_tol=1e-3)
                else:
                    point = next(row for row in summary["operating_points"]
                                 if row["current_rms_a"] == 2 and row["beta_deg"] == 0)
                    assert math.isclose(point["mean_torque_nm"], 0.4652996162, rel_tol=1e-3)
            response = await call(session, "export_plot", **args, include_image=True)
            verified[result_id] = {"summary": summary, "artifacts": verify_artifacts(response, summary, row_count)}
        return project, verified


async def main(job_id):
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "emotorsolution_mcp.server", "--read-root", str(LOCAL / "inputs"),
              "--output-root", str(LOCAL / "exports"), "--back-emf-config", str(LOCAL / "study.toml")],
        env={"PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8",
             "MPLCONFIGDIR": str(LOCAL / "mpl-config")},
    )
    async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as session:
        await session.initialize()
        job_id = job_id or await submit(session)
        print(f"D1 job {job_id}", flush=True)
        job, progress = await wait_for_job(session, job_id)
    project, results = await recheck(params, job_id)
    receipt = LOCAL / f"verified-{job_id}.json"
    receipt.write_text(json.dumps({"job": job, "progress": progress, "project": project, "results": results},
                                  ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(receipt)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--job-id", help="Recheck a job submitted by a client.")
    anyio.run(main, parser.parse_args().job_id)
