"""Regression tests for the public repair and acceptance commands."""
import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import patch
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from sch_doctor.__main__ import main
from sch_doctor.netlist_gate import compare_netlists
from sch_doctor.sch_fixer import fix_project_with_gate

NET = "[\nDESIGNATOR\nR1\n0603\n*\n]\n(\nGND\nR1-1\n)\n"


class SafetyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.project = self.work / "board"
        shutil.copytree(ROOT / "examples/case1_555_breathing_led", self.project)
        self.page = next(self.project.rglob("*.esch2"))
        self.before = self.page.read_bytes()

    def test_invalid_netlists_cannot_match_even_themselves(self):
        for invalid in ("", "invalid", NET[:-2], NET * 2, "(\nGND\n)\n", NET.replace("R1-1", "?")):
            with self.subTest(invalid=invalid):
                self.assertFalse(compare_netlists(invalid, invalid)["equivalent"])

    def test_changed_component_record_fails(self):
        self.assertFalse(compare_netlists(NET, NET.replace("0603", "0805"))["equivalent"])

    def test_static_mode_never_writes_even_with_agent_apply(self):
        for cmd in (["fix"], ["agent", "--apply"]):
            with self.subTest(cmd=cmd), redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main([*cmd, str(self.project), "--static-only"]), 0)
                self.assertTrue(self.page.read_bytes() == self.before)
                result = json.loads(out.getvalue())
                self.assertEqual(result.get("fix_result", result)["status"], "dry_run")

    def test_verify_preserves_existing_work(self):
        dest = self.work / "verify"
        dest.mkdir()
        marker = dest / "existing.txt"
        marker.write_bytes(b"keep")
        with redirect_stdout(io.StringIO()) as out:
            status = main(["verify-cases", "--static-only", "--work-dir", str(dest),
                           "--cases-dir", str(ROOT / "examples")])
        self.assertTrue(marker.exists())
        self.assertEqual(status, 0)
        report = json.loads(out.getvalue())
        self.assertTrue(report["passed"])
        self.assertEqual(len(report["cases"]), 3)
        self.assertTrue(all(c["netlist_equivalent"] is None for c in report["cases"]))

    def test_rejected_format_or_exception_must_leave_page_intact(self):
        good = {"ok": True, "value": {"ok": True, "summary": {"error": 0}}}
        diag = {"pages": [{"drc": []}], "netlistProtel": NET}
        for checks in ([{}], [good, {}], [good, TimeoutError("timeout")]):
            with self.subTest(checks=checks):
                self.page.write_bytes(self.before)
                bridge = MagicMock()
                bridge.format_validate.side_effect = checks
                with patch("sch_doctor.sch_fixer._cli_collect_sch_diagnostics", return_value=diag):
                    result = fix_project_with_gate(self.project, bridge=bridge)
                self.assertTrue(self.page.read_bytes() == self.before)
                self.assertEqual(result["status"], "rolled_back")

    def test_no_early_writes_during_gate(self):
        bridge = MagicMock()
        bridge.format_validate.return_value = {"ok": True, "value": {"ok": True, "summary": {"error": 0}}}
        seen = []

        def collect(cli, path):
            seen.append(self.page.read_bytes() == self.before)
            return {"pages": [{"drc": []}], "netlistProtel": NET}

        with patch("sch_doctor.sch_fixer._cli_collect_sch_diagnostics", side_effect=collect):
            result = fix_project_with_gate(self.project, bridge=bridge)
        self.assertEqual(result["status"], "applied")
        self.assertEqual(seen, [True, True])
        self.assertEqual([fc["phase"] for fc in result["format_checks"]], ["before", "after"])
        self.assertTrue(self.page.read_bytes() != self.before)

    def test_preserve_bom_mixed_endings_embedded_ids_and_last_record(self):
        from sch_doctor.esch2_parser import Esch2Document
        raw = (b'\xef\xbb\xbf{"type":"DOCHEAD"}||{"docType":"SYMBOL"}|\r\n'
               b'{"type":"ATTR","id":"a"}||{}|\n'
               b'{"type":"DOCHEAD"}||{"docType":"SCH_PAGE"}|\r\n'
               b'{"type":"ATTR","id":"a"}||{"x":1}')
        self.page.write_bytes(raw)
        doc = Esch2Document.load(self.page)
        doc.update_record_payload("a", lambda p: {"x": 2})
        doc.dump(self.page)
        self.assertEqual(self.page.read_bytes(), raw.replace(b'"x":1', b'"x":2'))
        self.assertEqual(doc.remove_records_by_ids({"a"}), 1)

    def test_incomplete_suite_cannot_pass(self):
        root = self.work / "cases"
        shutil.copytree(self.project, root / "case1_555_breathing_led")
        with redirect_stdout(io.StringIO()):
            self.assertNotEqual(main(["verify-cases", "--cases-dir", str(root),
                                      "--work-dir", str(self.work / "out"), "--static-only"]), 0)

    def test_agent_does_not_approve_absent_rules_or_hide_manual_items(self):
        from sch_doctor.run_agent import run_agent_workflow
        reply = {"decision": {"approved_rules": ["FLAG_WIRE_OVERLAP", "REDUNDANT_WIRE_NET",
                                                  "REDUNDANT_WIRE_NET", "ADD_NC"]}}
        with patch.dict("os.environ", {"TEST_KEY": "dummy"}), patch(
                "sch_doctor.run_agent.call_openai_compatible", return_value=reply):
            result = run_agent_workflow(self.project, mode="api", model="demo", static_only=True,
                                        base_url="https://example.invalid", api_key_env="TEST_KEY")
        self.assertEqual(result["decision"]["approved_rules"], ["REDUNDANT_WIRE_NET"])
        self.assertTrue(result["decision"]["reject_manual_notes"])

    def test_agent_rollback_has_failure_exit(self):
        with patch("sch_doctor.__main__.run_agent_workflow",
                   return_value={"fix_result": {"status": "rolled_back"}}), redirect_stdout(io.StringIO()):
            self.assertEqual(main(["agent", str(self.project), "--apply"]), 2)

    def test_report_cannot_overwrite_input_page(self):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertNotEqual(main(["audit", str(self.project), "--static-only",
                                      "--out-json", str(self.page)]), 0)
        self.assertTrue(self.page.read_bytes() == self.before)

    def test_blocked_flag_and_too_short_lead_are_manual(self):
        from tests.test_sch_auditor import DEFECTIVE_ESCH2
        from sch_doctor.sch_auditor import audit_esch2_static
        from sch_doctor.sch_fixer import fix_esch2_static
        sample = DEFECTIVE_ESCH2.replace('"rotation":180', '"rotation":0').replace(
            '"startY":330', '"startY":345').replace('"endY":330', '"endY":345')
        self.page.write_bytes(sample.encode())
        flags = [i for i in audit_esch2_static(self.page) if i["code"] == "FLAG_WIRE_OVERLAP"]
        self.assertTrue(flags and not flags[0]["auto_fixable"])
        result = fix_esch2_static(self.page, rules=["FLAG_WIRE_OVERLAP"])
        self.assertEqual(result["applied_actions"], [])
        self.assertEqual(self.page.read_bytes(), sample.encode())

    def test_visible_name_can_move_but_not_its_component(self):
        from sch_doctor.esch2_parser import Esch2Document
        from sch_doctor.sch_fixer import fix_esch2_static
        doc = Esch2Document.load(self.page)
        part = next(c for c in doc.get_components() if c["designator"] == "R1")
        name = part["attrs"]["Name"]["id"]
        mark = part["attrs"]["Designator"]
        doc.update_record_payload(name, lambda p: dict(p, x=mark["x"], y=mark["y"], value="LONG-PART-12345"))
        doc.dump(self.page)
        result = fix_esch2_static(self.page, rules=["COMPONENT_TEXT_OVERLAP"])
        self.assertTrue(result["applied_actions"])
        new = next(c for c in Esch2Document.load(self.page).get_components() if c["id"] == part["id"])
        for key in ("x", "y", "device", "effective_footprint", "designator"):
            self.assertEqual(new[key], part[key])
        attrs = new["attrs"]
        self.assertEqual(attrs["Name"]["value"], "LONG-PART-12345")
        self.assertNotEqual((attrs["Name"]["x"], attrs["Name"]["y"]),
                            (attrs["Designator"]["x"], attrs["Designator"]["y"]))

    def test_audit_lists_physical_overlap_for_manual_review(self):
        from sch_doctor.sch_auditor import audit_project
        diag = {"netlistProtel": NET, "pages": [{"pageName": "P1", "drc": [],
                "overlaps": {"overlaps": [{"ids": ["a", "b"]}]}}]}
        with patch("sch_doctor.sch_auditor._cli_collect_sch_diagnostics", return_value=diag):
            report = audit_project(self.project, bridge=MagicMock())
        self.assertTrue(any(i["code"] == "COMPONENT_OVERLAP" and not i["auto_fixable"]
                            for i in report["issues"]))

    def test_host_can_limit_the_rule_set(self):
        from sch_doctor.run_agent import run_agent_workflow
        result = run_agent_workflow(self.project, static_only=True, apply=True,
                                    host_rules=["REDUNDANT_WIRE_NET", "ADD_NC"])
        self.assertEqual(result["decision"]["approved_rules"], ["REDUNDANT_WIRE_NET"])
        self.assertGreater(result["fix_result"]["after_static_summary"]["auto_fixable_count"], 0)

    def test_new_drc_error_blocks_commit(self):
        bridge = MagicMock()
        bridge.format_validate.return_value = {"ok": True, "value": {"ok": True, "summary": {"error": 0}}}
        diagnostics = [{"netlistProtel": NET, "pages": [{"drc": drc}]}
                       for drc in ([], [{"type": "error", "rule": "MISSDEVICE"}])]
        with patch("sch_doctor.sch_fixer._cli_collect_sch_diagnostics", side_effect=diagnostics):
            result = fix_project_with_gate(self.project, bridge=bridge)
        self.assertEqual(result["status"], "rolled_back")
        self.assertTrue(self.page.read_bytes() == self.before)

    def test_empty_or_missing_drc_and_disappearing_page_are_not_success(self):
        bridge = MagicMock()
        bridge.format_validate.return_value = {"ok": True, "value": {"ok": True, "summary": {"error": 0}}}
        for pages in ([], [{}]):
            with patch("sch_doctor.sch_fixer._cli_collect_sch_diagnostics",
                       return_value={"pages": pages, "netlistProtel": NET}):
                result = fix_project_with_gate(self.project, bridge=bridge)
            self.assertEqual(result["status"], "rolled_back")
            self.assertTrue(self.page.read_bytes() == self.before)

    def test_ambiguous_ids_block_commit(self):
        from tests.test_sch_auditor import DEFECTIVE_ESCH2
        sample = DEFECTIVE_ESCH2.replace('"id":"wn2"', '"id":"wn1"').encode()
        self.page.write_bytes(sample)
        self.assertEqual(fix_project_with_gate(self.project, static_only=True)["status"], "rolled_back")
        self.assertEqual(self.page.read_bytes(), sample)
