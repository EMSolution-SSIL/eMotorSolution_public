"""CSV planning and durable local Back EMF job state."""

from contextlib import closing, contextmanager
import csv
from dataclasses import dataclass
from hashlib import sha256
import io
import json
import math
from pathlib import Path
import sqlite3
import time
import tomllib
from uuid import uuid4

from .service import ProjectResults, ResultError, SCHEMA_VERSION

CSV_COLUMNS = ("rotor_speed_rpm", "rotor_position_mech_deg", "samples_per_electrical_cycle")
FINAL_STATES = ("succeeded", "failed", "cancelled")
PROJECT_FILE = "IPM8P12S.json"
RESULT_ID = "BackEMF"


def fingerprint(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class BackEmfConfig:
    product_root: Path
    solver_python: Path
    gmsh: Path
    template_project: Path
    job_root: Path

    @property
    def template_script(self) -> Path:
        return self.template_project.parent / "Scripts" / "main.py"

    @classmethod
    def load(cls, config_path: Path) -> "BackEmfConfig":
        try:
            with config_path.open("rb") as file:
                data = tomllib.load(file)
            config = cls(**{
                name: (config_path.resolve().parent / data[name]).resolve()
                for name in cls.__annotations__
            })
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise ResultError("CONFIG_INVALID", "Check the local Back EMF configuration paths.") from error
        if not (config.product_root / "eMotorSolution" / "Project.py").is_file():
            raise ResultError("CONFIG_INVALID", "product_root must be the eMotorSolution source checkout.")
        for path in (config.solver_python, config.gmsh, config.template_project, config.template_script):
            if not path.is_file():
                raise ResultError("CONFIG_INVALID", f"Required configured file is missing: {path}")
        return config

    def input_hashes(self) -> dict[str, str]:
        try:
            return {
                "project_sha256": fingerprint(self.template_project),
                "script_sha256": fingerprint(self.template_script),
                "solver_python_sha256": fingerprint(self.solver_python),
                "gmsh_entry_sha256": fingerprint(self.gmsh),
            }
        except OSError as error:
            raise ResultError("STUDY_INPUT_UNREADABLE", "A configured project or runtime file cannot be read.") from error

    def runtime(self) -> dict[str, str]:
        return {key: str(getattr(self, key)) for key in ("product_root", "solver_python", "gmsh", "template_project")}


def read_conditions(path: Path) -> tuple[dict, str]:
    if path.suffix.casefold() != ".csv":
        raise ResultError("CONDITIONS_INVALID", "Specify the single-row Back EMF conditions CSV.")
    try:
        raw = path.read_bytes()
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        if reader.fieldnames != list(CSV_COLUMNS):
            raise ValueError
        row = next(reader)
        if None in row or next(reader, None) is not None:
            raise ValueError
        speed = float(row[CSV_COLUMNS[0]])
        position = float(row[CSV_COLUMNS[1]])
        samples = int(row[CSV_COLUMNS[2]])
        if not math.isfinite(speed * 6) or speed <= 0 or not math.isfinite(position) or samples < 3:
            raise ValueError
    except OSError as error:
        raise ResultError("CONDITIONS_UNREADABLE", "Cannot read the Back EMF conditions CSV.") from error
    except (ValueError, TypeError, csv.Error, StopIteration) as error:
        raise ResultError(
            "CONDITIONS_INVALID",
            "Use one UTF-8 CSV row with the documented headers, a positive speed, a finite angle, and integer samples.",
        ) from error
    return dict(zip(CSV_COLUMNS, (speed, position, samples), strict=True)), sha256(raw).hexdigest()


class JobQueue:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.database = self.root / "back_emf_jobs.sqlite3"
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS plans (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    plan_id TEXT NOT NULL REFERENCES plans(id),
                    retry_of TEXT UNIQUE REFERENCES jobs(job_id),
                    state TEXT NOT NULL,
                    stage TEXT NOT NULL DEFAULT 'queued',
                    steps_completed INTEGER NOT NULL DEFAULT 0,
                    steps_total INTEGER NOT NULL,
                    updated_at REAL NOT NULL,
                    cancel_requested INTEGER NOT NULL DEFAULT 0,
                    error TEXT
                );
                CREATE UNIQUE INDEX IF NOT EXISTS job_initial ON jobs(plan_id) WHERE retry_of IS NULL;
            """)

    @contextmanager
    def _connect(self):
        with closing(sqlite3.connect(self.database, timeout=15)) as connection, connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys=ON")
            yield connection

    def save_plan(self, payload: dict) -> dict:
        serialized = json.dumps(payload, sort_keys=True, allow_nan=False, ensure_ascii=True)
        plan_id = sha256(serialized.encode("ascii")).hexdigest()
        with self._connect() as db:
            db.execute("INSERT OR IGNORE INTO plans VALUES (?, ?)", (plan_id, serialized))
        return {"plan_id": plan_id, **payload}

    def _plan(self, db, plan_id: str) -> dict:
        row = db.execute("SELECT payload FROM plans WHERE id=?", (plan_id,)).fetchone()
        if row is None:
            raise ResultError("PLAN_UNKNOWN", "Call plan_study and use its plan_id.")
        return json.loads(row["payload"])

    def _job(self, db, job_id: str) -> dict:
        row = db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if row is None:
            raise ResultError("JOB_UNKNOWN", "Use a job_id returned by submit_job or resume_job.")
        job = dict(row)
        job["cancel_requested"] = bool(job["cancel_requested"])
        return job

    def _enqueue(self, db, plan_id: str, retry_of: str | None) -> dict:
        plan = self._plan(db, plan_id)
        match = db.execute("SELECT job_id FROM jobs WHERE plan_id=? AND retry_of IS ?", (plan_id, retry_of)).fetchone()
        if match is not None:
            return self._job(db, match["job_id"])
        job_id = uuid4().hex
        db.execute(
            "INSERT INTO jobs (job_id,plan_id,retry_of,state,steps_total,updated_at) VALUES (?,?,?,?,?,?)",
            (job_id, plan_id, retry_of, "queued", plan.get("progress_steps", plan["transient_calculation_steps"]), time.time()),
        )
        return self._job(db, job_id)

    def submit_job(self, plan_id: str) -> dict:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            return self._enqueue(db, plan_id, None)

    def get_job(self, job_id: str) -> dict:
        with self._connect() as db:
            job = self._job(db, job_id)
            plan = self._plan(db, job["plan_id"])
        result_dir = self.root / "runs" / job["job_id"]
        if result_dir.is_dir():
            job["run_directory"] = str(result_dir)
        if "progress_unit" in plan:
            job["progress_unit"] = plan["progress_unit"]
        if job["state"] == "succeeded":
            ids = plan.get("result_ids", [RESULT_ID])
            job.update(result_id=ids[0], result_ids=ids,
                       result_project=str(result_dir / plan.get("project_file", PROJECT_FILE)))
        return job

    def cancel_job(self, job_id: str) -> dict:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            job = self._job(db, job_id)
            if job["state"] == "queued":
                db.execute("UPDATE jobs SET state='cancelled', stage='cancelled', cancel_requested=1, updated_at=? "
                           "WHERE job_id=?", (time.time(), job_id))
            elif job["state"] == "running":
                db.execute("UPDATE jobs SET cancel_requested=1, updated_at=? WHERE job_id=?", (time.time(), job_id))
        return self.get_job(job_id)

    def resume_job(self, job_id: str) -> dict:
        """Retry a failed or cancelled job from the frozen plan in a new directory."""
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            job = self._job(db, job_id)
            if job["state"] not in ("failed", "cancelled"):
                raise ResultError("JOB_NOT_RETRYABLE", "Only failed and cancelled jobs can be retried.")
            return self._enqueue(db, job["plan_id"], job_id)

    def take_job(self) -> tuple[dict, dict] | None:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT job_id FROM jobs WHERE state='queued' AND NOT EXISTS "
                "(SELECT 1 FROM jobs WHERE state='running') ORDER BY updated_at, job_id LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            job_id = row["job_id"]
            db.execute("UPDATE jobs SET state='running', stage='starting', updated_at=? WHERE job_id=?",
                       (time.time(), job_id))
            job = self._job(db, job_id)
            return job, self._plan(db, job["plan_id"])

    def update_progress(self, job_id: str, stage: str, completed: int) -> None:
        with self._connect() as db:
            db.execute(
                "UPDATE jobs SET stage=?, steps_completed=max(steps_completed,?), updated_at=? "
                "WHERE job_id=? AND state='running'", (stage, completed, time.time(), job_id)
            )

    def finish_job(self, job_id: str, success: bool, error: str | None = None) -> None:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            job = self._job(db, job_id)
            state = "cancelled" if job["cancel_requested"] else ("succeeded" if success else "failed")
            db.execute(
                "UPDATE jobs SET state=?, stage=?, error=?, updated_at=? WHERE job_id=? AND state='running'",
                (state, state, error if state == "failed" else None, time.time(), job_id),
            )


class BackEmfStudies:
    def __init__(self, results: ProjectResults, config: BackEmfConfig):
        self.results = results
        self.config = config
        self.queue = JobQueue(config.job_root)

    def plan_study(self, project_path: str, conditions_csv: str) -> dict:
        path, project, revision = self.results._project(project_path)
        if path != self.config.template_project:
            raise ResultError("PROJECT_NOT_REGISTERED", "Select the IPM8P12S project registered by the operator.")
        summary = self.results.inspect_project(project_path)
        if (summary["machine_type"], summary["poles"], summary["slots"], summary["phase_count"]) != ("IPMSM", 8, 12, 3):
            raise ResultError("MODEL_UNSUPPORTED", "This workflow requires the 8-pole, 12-slot, three-phase IPMSM.")
        if project["analyses"]:
            raise ResultError("MODEL_UNSUPPORTED", "Register the original IPM8P12S template with no saved analyses.")
        conditions, csv_hash = read_conditions(self.results._checked_path(self.results.read_root / conditions_csv))
        try:
            mesh = project["mesh"]
            divisions = int(mesh["_tangential_divisions_expression"])
            sector_poles = 8 if mesh.get("full_mesh") else 2
            samples, remainder = divmod(2 * divisions, sector_poles)
        except (KeyError, TypeError, ValueError) as error:
            raise ResultError("MODEL_UNSUPPORTED", "A literal tangential mesh division count is required.") from error
        if remainder or samples != conditions["samples_per_electrical_cycle"]:
            raise ResultError("SAMPLES_MESH_MISMATCH", f"The registered mesh requires {samples} samples per electrical cycle.")
        frequency = conditions["rotor_speed_rpm"] / 60 * 4
        period = 1 / frequency if frequency > 0 else math.inf
        time_step = period / samples
        if not math.isfinite(period) or time_step <= 0:
            raise ResultError("CONDITIONS_INVALID", "The requested speed does not produce a usable time step.")
        # The product result writer truncates TCYCLE / DELTA_TIME to an integer.
        if int(period / time_step) < samples:
            time_step = math.nextafter(time_step, 0.0)
        hashes = self.config.input_hashes()
        if hashes["project_sha256"] != revision:
            raise ResultError("STUDY_INPUT_CHANGED", "The project changed during planning. Inspect it again.")
        return self.queue.save_plan({
            "schema_version": SCHEMA_VERSION,
            "analysis_type": "back_emf",
            "project_path": self.results._relative(path),
            "conditions_path": self.results._relative(self.results._checked_path(self.results.read_root / conditions_csv)),
            "conditions_sha256": csv_hash,
            "conditions": conditions,
            "runtime": self.config.runtime(),
            "input_hashes": hashes,
            "electrical_frequency_hz": frequency,
            "delta_time_s": time_step,
            "case_count": 1,
            "transient_calculation_steps": samples + 1,
            "mesh_radial_divisions": 3 if mesh.get("segmentation") else None,
        })

    def result_service(self, job_id: str) -> ProjectResults:
        job = self.queue.get_job(job_id)
        if job["state"] != "succeeded":
            raise ResultError("JOB_RESULT_UNAVAILABLE", f"Study job state is {job['state']}.")
        return ProjectResults(Path(job["result_project"]).parent, self.results.output_root)
