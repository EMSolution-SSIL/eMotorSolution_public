import base64
import csv
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from emotorsolution_mcp.service import ProjectResults, ResultError


def save_json(path, document, encoding="utf-8"):
    path.write_text(json.dumps(document, ensure_ascii=False), encoding=encoding)


def make_fixture(root):
    source = root / "試験 motor"
    case = source / "BackEMF"
    case.mkdir(parents=True)
    project = source / "Example.json"
    save_json(project, {
        "version": "0.7",
        "machine": {"type": {"machine_type": "IPMSM", "_pole_number_expression": "8"}},
        "stator": {
            "slot": {"_slot_number_expression": "12"},
            "winding": {"_phase_number_expression": "3", "_turns_per_coil_expression": "15 * 2"},
        },
        "analyses": {
            "BackEMF": {"type": "PMSM_Back_EMF"},
            "NoResult": {"type": "PMSM_Back_EMF"},
            "Other": {"type": "PMSM_Transient"},
        },
        "label": "試験機",
    }, encoding="cp932")
    series = lambda values, unit: {"data": values, "unit": unit}
    voltage = {
        f"Phase{phase + 1}": series([math.sqrt(2) * 10 * math.cos(math.radians(angle - phase * 120))
                                    for angle in range(360)], "V")
        for phase in range(3)
    }
    save_json(case / "back_emf.json", {
        "metaData": {"Type": "PMSM_Back_EMF"},
        "Time": series([index / 36000 for index in range(360)], "s"),
        "Electrical Position": series(list(range(360)), "deg."),
        "Induced Voltage": voltage,
    }, encoding="utf-8-sig")
    save_json(case / "BackEMF.json", {"18_Time_Function": [{"TIME_ID": 9999, "C1": 9000}]})
    return project


class SavedBackEmfTest(unittest.IsolatedAsyncioTestCase):
    async def test_inspect_summarize_and_export_over_stdio(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            inputs, output = root / "input", root / "exports"
            project = make_fixture(inputs)
            relative = project.relative_to(inputs).as_posix()
            source = project.parent / "BackEMF" / "back_emf.json"
            source_bytes = source.read_bytes()
            project_bytes = project.read_bytes()
            arguments = {"project_path": relative, "result_id": "BackEMF"}
            params = StdioServerParameters(
                command=sys.executable,
                args=["-m", "emotorsolution_mcp.server", "--read-root", str(inputs), "--output-root", str(output)],
                env={"MPLCONFIGDIR": str(root / "mpl-config")},
                cwd=Path(__file__).resolve().parents[1],
            )
            async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as client:
                await client.initialize()
                tools = await client.list_tools()
                self.assertEqual({tool.name for tool in tools.tools},
                                 {"get_capabilities", "inspect_project", "summarize_result", "export_plot",
                                  "get_efficiency_point", "get_direct_loss_point"})
                capabilities = (await client.call_tool("get_capabilities")).structuredContent
                self.assertFalse(capabilities["solver_required"])
                self.assertIn("cogging_torque", capabilities["plot_presets"])
                self.assertIn("torque_vs_beta", capabilities["plot_presets"])
                inspected = (await client.call_tool("inspect_project", {"project_path": relative})).structuredContent
                self.assertEqual((inspected["poles"], inspected["slots"], inspected["phase_count"]), (8, 12, 3))
                self.assertIsNone(inspected["turns_per_coil"])
                self.assertEqual([item["status"] for item in inspected["results"]],
                                 ["present", "missing", "unsupported"])

                result = (await client.call_tool("summarize_result", arguments)).structuredContent
                self.assertAlmostEqual(result["voltage"]["phase_1"]["fundamental_rms_v"], 10)
                self.assertAlmostEqual(result["voltage"]["line_1_2"]["fundamental_rms_v"], 10 * math.sqrt(3))
                self.assertAlmostEqual(result["relative_fundamental_phase_deg"]["phase_2"], -120)
                self.assertAlmostEqual(result["electrical_frequency_hz"], 100)
                self.assertEqual(result["rotor_speed_rpm"], 1500)

                exported = await client.call_tool("export_plot", arguments | {"include_image": True})
                self.assertFalse(exported.isError, exported.content)
                files = exported.structuredContent["artifacts"]
                self.assertEqual(exported.structuredContent["result_sha256"], result["result_sha256"])
                paths = {item["mime_type"]: output / item["path"] for item in files}
                image = next(item for item in exported.content if item.type == "image")
                self.assertEqual(base64.b64decode(image.data), paths["image/png"].read_bytes())
                with paths["text/csv"].open(newline="", encoding="utf-8") as handle:
                    rows = list(csv.DictReader(handle))
                self.assertEqual(len(rows), 360)
                self.assertAlmostEqual(float(rows[0]["line_1_2_V"]), 15 * math.sqrt(2))

                for tool, values, code in (
                    ("inspect_project", {"project_path": str(root / "Outside.json")}, "PATH_OUTSIDE_READ_ROOT"),
                    ("summarize_result", arguments | {"result_id": "NoResult"}, "RESULT_MISSING"),
                    ("summarize_result", arguments | {"result_id": "Other"}, "RESULT_UNSUPPORTED"),
                    ("export_plot", arguments | {"preset": "unknown"}, "UNSUPPORTED_PRESET"),
                ):
                    error = await client.call_tool(tool, values)
                    self.assertTrue(error.isError)
                    self.assertIn(code, error.content[0].text)

            self.assertEqual(source.read_bytes(), source_bytes)
            self.assertEqual(project.read_bytes(), project_bytes)

    def test_partial_period_and_invalid_series(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            project = make_fixture(root)
            source = project.parent / "BackEMF" / "back_emf.json"
            waveform = json.loads(source.read_text(encoding="utf-8-sig"))
            series = [waveform["Time"], waveform["Electrical Position"], *waveform["Induced Voltage"].values()]
            for item in series:
                del item["data"][45:]
            save_json(source, waveform)
            service = ProjectResults(root, root / "output")
            result = service.summarize_result(str(project), "BackEMF")
            self.assertEqual(result["sample_count"], 45)
            self.assertIsNone(result["voltage"]["phase_1"]["fundamental_rms_v"])
            self.assertEqual(result["diagnostics"][0]["code"], "SPECTRUM_UNAVAILABLE")

            waveform["Induced Voltage"]["Phase2"]["data"].pop()
            save_json(source, waveform)
            with self.assertRaisesRegex(ValueError, "RESULT_INVALID"):
                service.summarize_result(str(project), "BackEMF")

    def test_cogging_uses_saved_rotor_torque_and_ignores_repeated_endpoint_for_metrics(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            project = make_fixture(root)
            source = project.parent / "BackEMF" / "back_emf.json"
            result = json.loads(source.read_text(encoding="utf-8-sig"))
            service = ProjectResults(root, root / "output")
            with self.assertRaisesRegex(ResultError, "RESULT_UNAVAILABLE"):
                service.export_plot(str(project), "BackEMF", "cogging_torque")
            result["Time"]["data"].append(0.01)
            result["Electrical Position"]["data"].append(360)
            for phase in result["Induced Voltage"].values():
                phase["data"].append(phase["data"][0])
            rotor = [0.005 + 0.08 * math.cos(math.radians(12 * angle)) for angle in range(361)]
            result["Torque"] = {"Rotor": {"unit": "Nm", "data": rotor},
                                "Stator": {"unit": "Nm", "data": [-value for value in rotor]}}
            save_json(source, result)

            metrics = service.summarize_result(str(project), "BackEMF")["cogging_torque"]
            self.assertEqual(metrics["sample_count"], 360)
            self.assertAlmostEqual(metrics["dominant_electrical_order"], 12)
            self.assertAlmostEqual(metrics["dominant_harmonic_peak_nm"], 0.08)
            self.assertAlmostEqual(metrics["peak_to_peak_nm"], 0.16)
            self.assertAlmostEqual(metrics["mean_nm"], 0.005)
            export = service.export_plot(str(project), "BackEMF", "cogging_torque")
            paths = {a["mime_type"]: Path(a["absolute_path"]) for a in export["artifacts"]}
            self.assertTrue(paths["image/png"].read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            with paths["text/csv"].open(newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 361)
            self.assertAlmostEqual(float(rows[0]["cogging_torque_Nm"]), 0.085)


if __name__ == "__main__":
    unittest.main()
