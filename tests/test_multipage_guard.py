"""Offline preflight and commit-time guards for the single-sheet repair boundary."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from sch_doctor.__main__ import main
from sch_doctor.run_agent import run_agent_workflow
from sch_doctor.sch_fixer import fix_esch2_static, fix_project_with_gate
from tests.test_sch_auditor import DEFECTIVE_ESCH2


class MultiPageGuard(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "Board"
        self.entry = self.root / "Board.eprj3"
        self.page = self.root / "sch" / "Sheet" / "P1.esch2"
        self.page.parent.mkdir(parents=True)
        self.entry.write_bytes(b"{}")
        self.original = DEFECTIVE_ESCH2.encode()
        self.page.write_bytes(self.original)
        self.extra = self.page.with_name("P2.esch2")

    def test_temp_path_alias_is_not_a_link_in_the_project(self):
        scratch = self.root.parent / "scratch"
        child = scratch / "alias"
        child.mkdir(parents=True)
        with patch("sch_doctor.sch_fixer.tempfile.TemporaryDirectory") as temporary:
            temporary.return_value.__enter__.return_value = str(child / "..")
            result = fix_project_with_gate(self.entry, static_only=True)
        self.assertEqual(result["status"], "dry_run", result.get("reason"))
        self.assertEqual(self.page.read_bytes(), self.original)

    def test_reject_all_modifying_commands_before_external_access_or_copy(self):
        self.extra.write_bytes(self.original)
        out = self.root.parent / "review"
        commands = [
            ["repair", str(self.root), "--out", str(out)],
            ["agent", str(self.root), "--apply"],
            ["agent", str(self.root), "--apply", "--static-only"],
            ["agent", str(self.root), "--apply", "--mode", "api", "--static-only"],
            ["fix", str(self.root)], ["fix", str(self.root), "--static-only"],
        ]
        for command in commands:
            with self.subTest(command=command), patch("sch_doctor.run_agent.audit_project",
                    side_effect=AssertionError("audit started before guard")), patch(
                    "sch_doctor.sch_fixer.EdaCliBridge", side_effect=AssertionError("CLI started")), \
                    redirect_stdout(io.StringIO()) as stdout, redirect_stderr(io.StringIO()) as stderr:
                self.assertEqual(main(command), 2)
                self.assertIn("audit", stdout.getvalue() + stderr.getvalue())
                self.assertFalse(out.exists())
                self.assertEqual(self.page.read_bytes(), self.original)
                self.assertEqual(self.extra.read_bytes(), self.original)

    def test_direct_agent_rejects_second_entry_before_api_decision(self):
        (self.root / "Other.eprj3").write_bytes(b"{}")
        with patch.dict("os.environ", {"TEST_API": "not-a-real-key"}), patch(
                "sch_doctor.run_agent.call_openai_compatible", side_effect=AssertionError("API started")):
            with self.assertRaises(ValueError):
                run_agent_workflow(self.entry, apply=True, mode="api", api_key_env="TEST_API",
                                   model="dummy", base_url="https://example.invalid", static_only=True)

    def test_reject_multiple_internal_page_headers_even_with_disjoint_ids(self):
        raw = self.original + b'{"type":"DOCHEAD"}||{"docType":"SCH_PAGE","uuid":"p2"}|\n'
        self.page.write_bytes(raw)
        self.assertEqual(fix_project_with_gate(self.entry, static_only=True)["status"], "rolled_back")
        with self.assertRaises(ValueError):
            fix_esch2_static(self.page)
        self.assertEqual(self.page.read_bytes(), raw)

    def test_reject_missing_extra_or_mismatched_declared_sheet(self):
        for sheets in ({}, {"p1": {}, "p2": {}}, {"p2": {"uuid": "p2"}}, {"p1": {"uuid": "p2"}}):
            with self.subTest(sheets=sheets):
                self.entry.write_text(json.dumps({"profile": {"sheets": sheets}}))
                rejected = fix_project_with_gate(self.root, static_only=True)
                self.assertEqual(rejected["status"], "rolled_back")
                self.assertEqual(rejected["file_results"], [])

    def test_single_sheet_with_or_without_manifest_remains_previewable(self):
        for manifest in ({}, {"profile": {"sheets": {"p1": {"uuid": "p1"}}}}):
            with self.subTest(manifest=manifest):
                self.entry.write_bytes(json.dumps(manifest).encode("utf-8-sig"))
                result = fix_project_with_gate(self.root, static_only=True)
                self.assertEqual(result["status"], "dry_run")
                self.assertTrue(result["file_results"][0]["applied_actions"])
                self.assertEqual(self.page.read_bytes(), self.original)

    def _simulate_validation(self, change):
        bridge = MagicMock()
        bridge.format_validate.return_value = {"ok": True, "value": {"ok": True, "summary": {"error": 0}}}
        before = {"pages": [{"pageUuid": "p1", "drc": []}], "netlistProtel": "(\nGND\nR1-1\nC1-1\n)\n"}
        phases = iter(("before", "after"))

        def collect(cli, project):
            if next(phases) == "before":
                return before
            self.assertNotEqual(next(project.parent.rglob("*.esch2")).read_bytes(), self.original)
            return change() or before

        with patch("sch_doctor.sch_fixer._cli_collect_sch_diagnostics", side_effect=collect):
            return fix_project_with_gate(self.root, bridge=bridge)

    def test_new_sheet_during_validation_prevents_commit(self):
        def add_sheet():
            self.extra.write_bytes(self.original)
        result = self._simulate_validation(add_sheet)
        self.assertEqual(result["status"], "rolled_back")
        self.assertEqual(self.page.read_bytes(), self.original)
        self.assertEqual(self.extra.read_bytes(), self.original)

    def test_manifest_change_during_validation_prevents_commit(self):
        def alter_entry():
            self.entry.write_bytes(b'{"name":"reopened"}')
        result = self._simulate_validation(alter_entry)
        self.assertEqual(result["status"], "rolled_back")
        self.assertEqual(self.page.read_bytes(), self.original)
        self.assertEqual(self.entry.read_bytes(), b'{"name":"reopened"}')

    def test_client_page_identity_change_cannot_pass_with_identical_netlist(self):
        result = self._simulate_validation(lambda: {
            "pages": [{"pageUuid": "other-sheet", "drc": []}], "netlistProtel": "(\nGND\nR1-1\nC1-1\n)\n"})
        self.assertEqual(result["status"], "rolled_back")
        self.assertEqual(self.page.read_bytes(), self.original)
