"""Integration contracts for opt-in dense typography and reopened report evidence."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from sch_doctor.__main__ import main
from sch_doctor.run_agent import run_agent_workflow
from sch_doctor.visual_report import _items

BOARD = ROOT / "examples/case1_555_breathing_led"


class DenseWorkflow(unittest.TestCase):
    def test_explicit_switch_cannot_override_host_text_exclusion(self):
        report = run_agent_workflow(BOARD, host_rules=["REDUNDANT_WIRE_NET"], static_only=True,
                                    dense_labels=True, apply=True)
        self.assertEqual(report["decision"]["approved_rules"], ["REDUNDANT_WIRE_NET"])

    def test_dense_approval_cannot_be_injected_as_normal_rule(self):
        report = run_agent_workflow(BOARD, host_rules=["COMPONENT_TEXT_OVERLAP", "DENSE_LABELS"],
                                    static_only=True)
        self.assertEqual(report["decision"]["approved_rules"], ["COMPONENT_TEXT_OVERLAP"])

    def test_previews_solve_both_names_and_all_eight_flags_without_writes(self):
        source = next(BOARD.rglob("*.esch2"))
        original = source.read_bytes()
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()) as out:
            status = main(["verify-cases", "--cases-dir", str(ROOT / "examples"), "--work-dir", directory,
                           "--route-flags", "--dense-labels", "--static-only"])
        report = json.loads(out.getvalue())
        self.assertEqual(status, 0)
        self.assertEqual(source.read_bytes(), original)
        self.assertTrue(report["dense_labels"])
        for case in report["cases"]:
            self.assertEqual(case["fix_status"], "dry_run")
            self.assertIsNone(case["netlist_equivalent"])
            self.assertNotIn("INVERTED_NET_FLAG", case["manual_codes"])
            self.assertEqual(sum(a["rule"] == "ROUTE_FLAG" for a in case["actions"]), 8)
            self.assertGreaterEqual(sum(a["rule"] == "DENSE_LABELS" for a in case["actions"]), 2)

    def test_report_preserves_original_label_identity(self):
        issue = dict(code="COMPONENT_TEXT_OVERLAP", target_id="abc", designator_or_net="D12.Name")
        action = dict(rule="DENSE_LABELS", target_id="abc", detail="moved")
        result, = _items({"issues": [issue]}, {"issues": [], "dynamic_drc": []},
                         {"file_results": [{"applied_actions": [action]}]},
                         ({"abc": [21, -20]}, {"abc": [30, -24]}), {})
        self.assertEqual(result["name"], "D12.Name")
        self.assertEqual(result["new"], [30, -24])
