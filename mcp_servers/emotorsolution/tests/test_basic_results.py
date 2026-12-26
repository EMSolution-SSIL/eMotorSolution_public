"""Check P3 result readers and output presets without the product runtime."""

import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from emotorsolution_mcp.service import ProjectResults, ResultError


class BasicCharacteristicResultsTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.service = ProjectResults(self.root, self.root / "exports")
        (self.root / "Project.json").write_text(json.dumps({
            "machine": {},
            "stator": {},
            "analyses": {
                "dq_Analysis": {"type": "PMSM_dq_Analysis"},
                "Torque_vs_Current": {"type": "PMSM_Torque_Current"},
            },
        }), encoding="utf-8")
        flux_d = {}
        flux_q = {}
        torque = {}
        for current in (0, 1, 2):
            key = f"{current}Arms"
            flux_d[key], flux_q[key], torque[key] = {}, {}, {}
            for beta in (-90, 0, 90):
                phase = f"{beta}deg"
                d_flux = 0.03 + (0.004 * current if beta == -90 else -0.004 * current if beta == 90 else 0)
                q_flux = 0.003 * current if beta == 0 else 0
                flux_d[key][phase] = {"unit": "Wb", "data": [d_flux, d_flux]}
                flux_q[key][phase] = {"unit": "Wb", "data": [q_flux, q_flux]}
                torque[key][phase] = {"unit": "Nm", "data": [current, current + 0.2]}
        self.document = {
            "dataStructure": {"imUnit": "Arms", "betaUnit": "deg", "angleUnit": "deg",
                              "imValues": [0, 1, 2], "betaValues": [-90, 0, 90], "angleValues": [0, 12]},
            "resultData": {"dq Fluxes": {"d-Flux": flux_d, "q-Flux": flux_q}, "Torque": torque},
        }
        for name in ("dq_Analysis", "Torque_vs_Current"):
            path = self.root / name
            path.mkdir()
            (path / f"{name}_em2bm.json").write_text(json.dumps(self.document), encoding="utf-8")

    def test_dq_and_torque_export_native_operating_points(self):
        inspection = self.service.inspect_project("Project.json")
        self.assertEqual([row["status"] for row in inspection["results"]], ["present", "present"])
        for name, preset in (("dq_Analysis", "dq_inductance"), ("Torque_vs_Current", "torque_vs_current")):
            with self.subTest(name=name):
                result = self.service.summarize_result("Project.json", name)
                self.assertEqual(result["case_count"], 9)
                self.assertEqual(result["sample_count_per_case"], 2)
                self.assertAlmostEqual(result["operating_points"][-1]["mean_torque_nm"], 2.1)
                exported = self.service.export_plot("Project.json", name)
                self.assertEqual(exported["preset"], preset)
                paths = {a["mime_type"]: Path(a["absolute_path"]) for a in exported["artifacts"]}
                self.assertTrue(paths["image/png"].read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
                with paths["text/csv"].open(newline="", encoding="utf-8") as table:
                    self.assertEqual(len(list(csv.DictReader(table))), 9)
        dq = self.service.summarize_result("Project.json", "dq_Analysis")
        self.assertAlmostEqual(dq["magnet_d_flux_wb"], 0.03)
        self.assertAlmostEqual(dq["inductances"][0]["lq_mh"], 3 / (3 ** 0.5))

    def test_torque_vs_beta_exports_the_saved_grid(self):
        export = self.service.export_plot("Project.json", "Torque_vs_Current", "torque_vs_beta")
        self.assertEqual(export["preset"], "torque_vs_beta")
        paths = {a["mime_type"]: Path(a["absolute_path"]) for a in export["artifacts"]}
        self.assertTrue(paths["image/png"].read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
        with paths["text/csv"].open(newline="", encoding="utf-8") as table:
            rows = list(csv.DictReader(table))
        self.assertEqual([(int(row["current_rms_a"]), int(row["beta_deg"])) for row in rows],
                         [(current, beta) for current in (0, 1, 2) for beta in (-90, 0, 90)])
        self.assertAlmostEqual(float(rows[-1]["mean_torque_nm"]), 2.1)

    def test_invalid_units_and_incompatible_presets(self):
        with self.assertRaisesRegex(ResultError, "UNSUPPORTED_PRESET"):
            self.service.export_plot("Project.json", "dq_Analysis", "back_emf_waveforms")
        self.document["resultData"]["Torque"]["2Arms"]["90deg"]["unit"] = "Wb"
        (self.root / "Torque_vs_Current" / "Torque_vs_Current_em2bm.json").write_text(
            json.dumps(self.document), encoding="utf-8")
        with self.assertRaisesRegex(ResultError, "RESULT_INVALID"):
            self.service.summarize_result("Project.json", "Torque_vs_Current")


if __name__ == "__main__":
    unittest.main()
