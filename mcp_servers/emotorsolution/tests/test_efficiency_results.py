"""Verify P4 masking, draft status and artifact contracts without a solver."""

import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from emotorsolution_mcp.efficiency_results import LOSS_COLUMNS
from emotorsolution_mcp.efficiency_studies import _conditions
from emotorsolution_mcp.service import EFFICIENCY_RESULT, ProjectResults, ResultError


class EfficiencyResultsTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.result = self.root / "Efficiency_Map" / EFFICIENCY_RESULT
        self.result.parent.mkdir()
        self.service = ProjectResults(self.root, self.root / "exports")
        (self.root / "Project.json").write_text(json.dumps({
            "machine": {}, "stator": {}, "analyses": {"Efficiency_Map": {"type": "PMSM_Efficiency_Map"}},
        }), encoding="utf-8")
        available = {
            "application": "postprocess", "speed_rpm": 1500, "requested_torque_nm": 0.25,
            "status": "OK", "feasible": True, "converged": True, "efficiency_percent": 87.7,
            "copper_loss_w": 3.2, "iron_loss_w": 1.3, "magnet_loss_w": 0.003,
        }
        masked = {
            "application": "postprocess", "speed_rpm": 1500, "requested_torque_nm": 0.6,
            "status": "INFEASIBLE", "feasible": False, "converged": None, "efficiency_percent": None,
        }
        direct = {
            "operating_point_id": "f_example", "role": "training", "speed_rpm": 1500, "frequency_hz": 50,
            "current_rms_a": 1, "beta_deg": 0, "iron_pm_total_w": 1.303,
        } | dict(zip(LOSS_COLUMNS, [0.1, 1, 0.02, 0.18, 0.003], strict=True))
        self.document = {
            "schema_version": "1.0", "source_job_id": "p3", "model_state": "draft",
            "model_axes": [[50], [1], [0]], "frequency_model_sha256": "example",
            "validation": {"passed": False}, "production_use_allowed": False, "strategy": "MIN_CURRENT",
            "conditions": {"speed_rpm": [1500], "torque_nm": [0.25, 0.6], "applications": ["postprocess"],
                           "materials": {"provenance": "test fixture"}, "purpose": "experimental"},
            "direct_losses": [direct], "map_points": [available, masked],
        }
        self.save()

    def save(self):
        self.result.write_text(json.dumps(self.document), encoding="utf-8")

    def test_operating_points_and_exports(self):
        inspection = self.service.inspect_project("Project.json")
        self.assertEqual(inspection["results"][0]["status"], "present")
        summary = self.service.summarize_result("Project.json", "Efficiency_Map")
        self.assertEqual(summary["model_state"], "draft")
        self.assertEqual(summary["applications"]["postprocess"]["masked"], 1)
        self.assertFalse(summary["production_use_allowed"])
        direct = self.service.direct_loss_point("Project.json", "Efficiency_Map", 50, 1, 0)
        self.assertAlmostEqual(direct["point"]["pm_eddy_w"], 0.003)
        with self.assertRaisesRegex(ResultError, "OPERATING_POINT_NOT_IN_MAP"):
            self.service.efficiency_point("Project.json", "Efficiency_Map", "postprocess", 1600, 0.25)
        point = self.service.efficiency_point("Project.json", "Efficiency_Map", "postprocess", 1500, 0.6)
        self.assertIsNone(point["point"]["efficiency_percent"])
        for preset, expected in (("efficiency_map", 2), ("loss_maps", 2), ("direct_loss_breakdown", 1)):
            output = self.service.export_plot("Project.json", "Efficiency_Map", preset)
            images, tables = (Path(item["absolute_path"]) for item in output["artifacts"])
            self.assertTrue(images.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            with tables.open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), expected)
            self.assertEqual(rows[0]["model_state"], "draft")
            if expected == 2:
                self.assertEqual(rows[1]["status"], "INFEASIBLE")
                self.assertEqual(rows[1]["efficiency_percent"], "")

    def test_rejects_zero_filling_a_masked_point(self):
        self.document["map_points"][1]["efficiency_percent"] = 0
        self.save()
        with self.assertRaisesRegex(ResultError, "RESULT_INVALID"):
            self.service.summarize_result("Project.json", "Efficiency_Map")

    def test_plans_reject_extrapolation_and_production(self):
        example = Path(__file__).resolve().parents[1] / "examples" / "d1-efficiency-map.json"
        data = json.loads(example.read_text(encoding="utf-8"))
        self.assertEqual(_conditions(data, 4, [0, 1, 2], [-90, 0, 90]), 29)
        with self.assertRaisesRegex(ResultError, "PRODUCTION_UNAVAILABLE"):
            _conditions(data | {"purpose": "production"}, 4, [0, 1, 2], [-90, 0, 90])
        with self.assertRaisesRegex(ResultError, "outside"):
            _conditions(data | {"speed_rpm": [749]}, 4, [0, 1, 2], [-90, 0, 90])


if __name__ == "__main__":
    unittest.main()
