"""Validate CSV planning and durable job transitions without a solver installation."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from emotorsolution_mcp.jobs import BackEmfConfig, BackEmfStudies, JobQueue, fingerprint
from emotorsolution_mcp.motor_studies import MotorStudies
from emotorsolution_mcp.service import ProjectResults, ResultError


class BackEmfQueueTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.project = self.root / "IPM8P12S.json"
        self.project.write_text(json.dumps({
            "machine": {"type": {"machine_type": "IPMSM", "_pole_number_expression": "8"}},
            "stator": {"slot": {"_slot_number_expression": "12"}, "winding": {"_phase_number_expression": "3"}},
            "mesh": {"_tangential_divisions_expression": "90", "segmentation": True},
            "analyses": {},
        }), encoding="utf-8")
        self.condition_path = self.root / "condition.csv"
        self.write_conditions("1500,0,90")
        (self.root / "Scripts").mkdir()
        (self.root / "Scripts" / "main.py").write_text("# fixture", encoding="utf-8")
        python = self.root / "python.exe"
        gmsh = self.root / "gmsh.exe"
        python.write_bytes(b"fixture: not executed")
        gmsh.write_bytes(b"fixture: not executed")
        self.config = BackEmfConfig(self.root, python, gmsh, self.project, self.root / "jobs")
        self.studies = BackEmfStudies(ProjectResults(self.root, self.root / "exports"), self.config)

    def write_conditions(self, row):
        self.condition_path.write_text(
            "rotor_speed_rpm,rotor_position_mech_deg,samples_per_electrical_cycle\n" + row + "\n",
            encoding="utf-8-sig",
        )

    def plan(self):
        return self.studies.plan_study(self.project.name, self.condition_path.name)

    def test_plan_locks_conditions_and_rejects_invalid_input(self):
        original = self.plan()
        self.assertEqual(self.plan()["plan_id"], original["plan_id"])
        self.assertEqual(original["transient_calculation_steps"], 91)
        self.assertEqual(original["mesh_radial_divisions"], 3)
        self.assertAlmostEqual(original["electrical_frequency_hz"], 100)
        self.write_conditions("1200,0,90")
        self.assertNotEqual(self.plan()["plan_id"], original["plan_id"])
        for row, diagnostic in (
            ("1500,0,40", "SAMPLES_MESH_MISMATCH"),
            ("0,0,90", "CONDITIONS_INVALID"),
            ("1500,0,90\n1600,0,90", "CONDITIONS_INVALID"),
        ):
            with self.subTest(row=row):
                self.write_conditions(row)
                with self.assertRaisesRegex(ResultError, diagnostic):
                    self.plan()

    def test_time_step_preserves_product_angle_count(self):
        self.write_conditions("606,0,90")
        plan = self.plan()
        period = 1 / plan["electrical_frequency_hz"]
        self.assertEqual(int(period / plan["delta_time_s"]), 90)

    def test_basic_sweep_can_stride_the_back_emf_mesh_grid(self):
        model_id = "a" * 32
        prepared = self.config.job_root / "models" / model_id
        (prepared / "Scripts").mkdir(parents=True)
        project = prepared / "Project.json"
        project.write_text("{}", encoding="utf-8")
        (prepared / "Scripts" / "main.py").write_text("# fixture", encoding="utf-8")
        (prepared / "prepared_model.json").write_text(json.dumps({
            "model_id": model_id, "project_sha256": fingerprint(project),
            "poles": 4, "sector_poles": 1, "tangential_divisions": 60,
        }), encoding="utf-8")
        conditions = {
            "rotor_speed_rpm": 1500, "rotor_position_mech_deg": 0, "samples_per_electrical_cycle": 120,
            "dq_currents_rms_a": [0, 3], "torque_currents_rms_a": [0, 3], "torque_beta_deg": [0, 30, 90],
        }
        path = self.root / "basic.json"
        studies = MotorStudies(self.studies)
        path.write_text(json.dumps(conditions), encoding="utf-8")
        default_plan = studies.plan_motor_study(model_id, path.name)
        self.assertEqual(default_plan["sweep_steps_per_case"], 40)
        self.assertEqual(default_plan["sweep_delta_time_s"], default_plan["delta_time_s"])
        path.write_text(json.dumps(conditions | {"sweep_samples_per_electrical_cycle": 60}), encoding="utf-8")
        stride_plan = studies.plan_motor_study(model_id, path.name)
        self.assertEqual(stride_plan["sweep_steps_per_case"], 20)
        self.assertEqual(stride_plan["transient_calculation_steps"], 121)
        self.assertEqual(stride_plan["progress_steps"], 121 + 12 * 20)
        self.assertAlmostEqual(stride_plan["sweep_delta_time_s"], 2 * stride_plan["delta_time_s"])
        path.write_text(json.dumps(conditions | {"sweep_samples_per_electrical_cycle": 90}), encoding="utf-8")
        with self.assertRaisesRegex(ResultError, "SAMPLES_MESH_MISMATCH"):
            studies.plan_motor_study(model_id, path.name)

    def test_idempotency_serial_dispatch_progress_and_retry(self):
        plan = self.plan()
        queue = self.studies.queue
        with ThreadPoolExecutor(max_workers=4) as threads:
            ids = set(threads.map(lambda _: queue.submit_job(plan["plan_id"])["job_id"], range(8)))
        first_id, = ids
        self.write_conditions("1200,0,90")
        other = queue.submit_job(self.plan()["plan_id"])
        running, frozen = queue.take_job()
        self.assertEqual(running["job_id"], first_id)
        self.assertEqual(frozen["conditions"]["rotor_speed_rpm"], 1500)
        self.assertIsNone(queue.take_job())

        queue.update_progress(first_id, "transient", 21)
        connected_again = JobQueue(self.config.job_root)
        self.assertEqual(connected_again.get_job(first_id)["steps_completed"], 21)
        self.assertTrue(connected_again.cancel_job(first_id)["cancel_requested"])
        queue.finish_job(first_id, success=True)
        self.assertEqual(queue.get_job(first_id)["state"], "cancelled")
        with self.assertRaisesRegex(ResultError, "JOB_RESULT_UNAVAILABLE"):
            self.studies.result_service(first_id)

        retry = queue.resume_job(first_id)
        self.assertNotEqual(retry["job_id"], first_id)
        self.assertEqual(queue.resume_job(first_id)["job_id"], retry["job_id"])
        self.assertEqual(queue.cancel_job(other["job_id"])["state"], "cancelled")
        running, frozen = queue.take_job()
        self.assertEqual(running["job_id"], retry["job_id"])
        self.assertEqual(frozen["conditions"]["rotor_speed_rpm"], 1500)
        queue.finish_job(retry["job_id"], success=False, error="Intentional test failure")
        self.assertEqual(queue.get_job(retry["job_id"])["error"], "Intentional test failure")


if __name__ == "__main__":
    unittest.main()
