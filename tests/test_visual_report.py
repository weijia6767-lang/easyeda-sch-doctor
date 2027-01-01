"""Exercise report generation using small offline stand-ins for EDA exports."""
import base64
import io
import json
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from sch_doctor.__main__ import main
from sch_doctor.visual_report import drawing

SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="-8 -100 200 120"><text id="n" x="60" y="-20">X</text></svg>'
NET = "(\nGND\nR1-1\nR2-2\n)\n"
FORMAT = {"ok": True, "summary": {"error": 0, "warning": 1, "info": 0}}


class VisualReportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.project = self.root / "sample"
        self.project.mkdir()
        (self.project / "sample.eprj3").write_text("{}")
        sch = self.project / "sch"
        sch.mkdir()
        self.page = sch / "p.esch2"
        self.page.write_text('{"type":"DOCHEAD"}||{"docType":"SCH_PAGE","uuid":"p"}|\n')
        self.out = self.root / "review"
        self.entry = ["repair", str(self.project), "--out", str(self.out)]

    def audit(self, after=False):
        target = self.out / "repaired/sample"
        issue = {"code": "REDUNDANT_WIRE_NET", "target_id": "n", "designator_or_net": "</script><script>bad()</script>",
                 "location": {"x": 60, "y": 20}}
        return {"project": str(target / "sample.eprj3"), "esch2_files": [str(target / "sch/p.esch2")],
                "netlist_protel": NET, "svg": SVG.replace('id="n"', 'id="a"') if after else SVG,
                "format_validate": [FORMAT], "dynamic_drc": [], "summary": {"drc_total": 0}, "issues": [] if after else [issue]}

    def run_example(self, after):
        def act(project, **kwargs):
            snap = self.audit()
            kwargs["capture_before"].update(snap)
            action = {"rule": "REDUNDANT_WIRE_NET", "target_id": "n", "detail": "删除标签"}
            checks = [dict(FORMAT, phase=phase) for phase in ("before", "after")]
            return {"decision": {"approved_rules": ["REDUNDANT_WIRE_NET"]},
                    "fix_result": {"status": "applied", "project": snap["project"],
                                   "format_checks": checks, "netlist_gate": {"equivalent": True},
                                   "file_results": [{"applied_actions": [action]}]}}

        with patch("sch_doctor.__main__.run_agent_workflow", side_effect=act), \
             patch("sch_doctor.__main__.audit_project", return_value=after), \
             redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return main(self.entry)

    def test_standalone_report_and_removed_text(self):
        self.assertEqual(self.run_example(self.audit(True)), 0)
        html = (self.out / "report.html").read_text(encoding="utf8")
        self.assertNotIn("</script><script>bad()", html)
        self.assertNotIn(self.root.as_posix(), html)
        payload = json.loads(html.split('type="application/json">')[1].split("</script>")[0])
        self.assertEqual(len(payload["pictures"]), 2)
        self.assertEqual(payload["items"][0]["old"], [60, -20])
        self.assertTrue(payload["items"][0]["removed"])
        self.assertIsNone(payload["items"][0]["new"])
        self.assertEqual(payload["items"][0]["name"], "</script><script>bad()</script>")
        self.assertEqual((self.out / "before.svg").read_bytes(), SVG.encode())
        self.assertEqual(self.page.read_text(), '{"type":"DOCHEAD"}||{"docType":"SCH_PAGE","uuid":"p"}|\n')
        self.assertEqual(self.run_example(self.audit(True)), 2)
        self.assertEqual((self.out / "report.html").read_text(encoding="utf8"), html)

    def test_bad_reopen_netlist_blocks_positive_report(self):
        self.assertEqual(self.run_example(dict(self.audit(True), netlist_protel=NET.replace("R2-2", "R2-3"))), 2)
        self.assertFalse((self.out / "report.html").exists())

    def test_routed_flag_report_uses_net_name_and_both_real_positions(self):
        from sch_doctor.visual_report import _items
        issue = dict(self.audit()["issues"][0], code="INVERTED_NET_FLAG", designator_or_net="AUX")
        route = dict(rule="ROUTE_FLAG", target_id="n", detail="AUX", path=[[60, 35], [60, 25], [90, 25]])
        item, = _items({"issues": [issue]}, self.audit(True),
                       {"file_results": [{"applied_actions": [route]}]}, ({}, {}), {"n": [90, -25]})
        self.assertEqual((item["name"], item["old"], item["new"]), ("AUX", [60, -20], [90, -25]))
        self.assertEqual(item["path"], route["path"])

    def test_missing_reopen_format_check_blocks_publish(self):
        self.assertEqual(self.run_example(dict(self.audit(True), format_validate=[])), 2)
        self.assertFalse((self.out / "report.html").exists())

    def test_offline_html_cannot_claim_live_validation(self):
        with redirect_stderr(io.StringIO()):
            self.assertEqual(main(["verify-cases", "--html", "--static-only", "--work-dir", str(self.out)]), 2)
        self.assertFalse(self.out.exists())

    def test_unsafe_input_or_bad_viewbox_rejected(self):
        for bad in ("<!DOCTYPE svg>"+SVG, SVG.replace("120", "nan"), "<svg>", "<other/>"):
            with self.subTest(svg=bad), self.assertRaises(ValueError):
                drawing(bad)

    def test_real_export_coordinate_convention_for_pin_and_text(self):
        text = SVG.replace("</svg>", '<g id="r-pin" c_partid="part_pin"><path d="M 30 -25 h -10"/></g></svg>')
        picture, anchors = drawing(text)
        self.assertEqual(picture["box"], [-8, -100, 200, 120])
        self.assertEqual(anchors, {"n": [60, -20], "r-pin": [30, -25]})

    def test_route_reports_match_reopened_svg_pins_and_every_segment(self):
        for name, total, manual, errors in (("555-routed", 57, 6, 0), ("labels-routed", 59, 6, 0),
                                            ("boundary-routed", 57, 8, 2), ("555-dense", 60, 3, 0),
                                            ("labels-dense", 62, 3, 0), ("boundary-dense", 60, 5, 2)):
            with self.subTest(name=name):
                text = (ROOT / "docs/reports" / f"{name}.html").read_text(encoding="utf8")
                raw = text.split('type="application/json">', 1)[1].split("</script>", 1)[0]
                data = json.loads(raw)
                self.assertEqual(data["after"]["drc_errors"], errors)
                self.assertEqual(data["after"]["overlaps"], 0)
                self.assertEqual(data["after"]["manual_only_count"], manual)
                self.assertTrue(data["gate"]["equivalent"])
                changes = [i for i in data["items"] if i["kind"] == "fixed"]
                self.assertEqual(len(changes), total)
                routes = [i for i in changes if i["code"] == "ROUTE_FLAG"]
                self.assertEqual(len(routes), 8 if name.endswith("-dense") else 7)
                svgs = [base64.b64decode(p["image"]).decode() for p in data["pictures"]]
                anchors = [drawing(svg)[1] for svg in svgs]
                wires = {tuple(map(float, el.get("points").split())) for el in ET.fromstring(svgs[1]).iter()
                         if el.get("c_partid") == "wire"}
                for item in routes:
                    for side, coords in zip(anchors, ("old", "new")):
                        pins = [p for key, p in side.items() if key.startswith(item["target"] + "-")]
                        self.assertEqual(pins, [item[coords]])
                    path = item["path"]
                    self.assertEqual(item["new"], [path[-1][0], -path[-1][1]])
                    for (x, y), (u, v) in zip(path, path[1:]):
                        self.assertTrue((x, -y, u, -v) in wires or (u, -v, x, -y) in wires)

    def test_dense_exports_keep_both_model_strings_and_turn_them_vertical(self):
        for case in ("555", "labels", "boundary"):
            with self.subTest(case=case):
                text = (ROOT / "docs/reports" / f"{case}-dense.html").read_text(encoding="utf8")
                data = json.loads(text.split('type="application/json">', 1)[1].split("</script>", 1)[0])
                labels = [i for i in data["items"] if i["code"] == "DENSE_LABELS"]
                self.assertCountEqual([i["name"] for i in labels], ["LED1.Name", "LED2.Name"])
                svgs = [ET.fromstring(base64.b64decode(p["image"])) for p in data["pictures"]]
                for item in labels:
                    uid = item["target"]
                    before, after = [svg.find(f".//{{*}}text[@id='{uid}']") for svg in svgs]
                    self.assertTrue("".join(before.itertext()).strip())
                    self.assertEqual("".join(before.itertext()), "".join(after.itertext()))
                    self.assertEqual(before.attrib["style"], after.attrib["style"])
                    self.assertTrue(after.attrib["transform"].startswith("rotate(-90,"))
                    self.assertEqual(item["new"], [float(after.get("x")), float(after.get("y"))])

    def test_packaged_samples_keep_matched_drawing_targets(self):
        samples = ROOT / "docs" / "reports"
        for filename, num_fixed, manual, errors in (("555", 50, 13, 0), ("labels", 52, 13, 0),
                                                   ("boundary", 50, 15, 2)):
            with self.subTest(filename=filename):
                text = (samples / f"{filename}.html").read_text(encoding="utf-8")
                raw = text.split('type="application/json">', 1)[1].split("</script>", 1)[0]
                doc = json.loads(raw)
                self.assertEqual(doc["after"]["drc_errors"], errors)
                template = (ROOT / "src/sch_doctor/report.html").read_text(encoding="utf-8")
                self.assertEqual(text, template.replace("__REPORT_DATA__", raw))
                self.assertEqual(doc["before"]["auto_fixable_count"], num_fixed)
                self.assertTrue(doc["gate"]["equivalent"])
                self.assertEqual(doc["after"]["auto_fixable_count"], 0)
                self.assertEqual(doc["after"]["manual_only_count"], manual)
                anchors = [drawing(base64.b64decode(p["image"]).decode())[1] for p in doc["pictures"]]
                changes = [i for i in doc["items"] if i["kind"] == "fixed"]
                self.assertEqual(len(changes), num_fixed)
                self.assertEqual(sum(c["removed"] for c in changes), 41)
                for item in changes:
                    self.assertEqual(item["old"], anchors[0][item["target"]])
                    self.assertEqual(item["new"], anchors[1].get(item["target"]))
                if errors:
                    floating = next(i for i in doc["items"] if i["code"] == "DRC_CHECKFLOATPIN")
                    self.assertEqual(floating["ends"], [[[1000,-430],[1030,-430]]]*2)
