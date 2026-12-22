"""针对 3 个内置案例的端到端静态+安全门禁回归测试（可离线运行，不污染 examples/ 原件）。"""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sch_doctor.run_agent import run_agent_workflow
from sch_doctor.sch_auditor import audit_project, resolve_project_eprj3


class TestEndToEndCases(unittest.TestCase):
    def test_three_cases_static_end_to_end(self) -> None:
        cases_dir = ROOT / "examples"
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)

            # Case 1
            c1 = work / "case1"
            shutil.copytree(cases_dir / "case1_555_breathing_led", c1)
            res1 = run_agent_workflow(resolve_project_eprj3(c1), mode="host", apply=True, static_only=True)
            preview1 = res1["fix_result"]
            self.assertEqual(preview1["status"], "dry_run")
            after1 = {"summary": preview1["after_static_summary"], "issues": preview1["after_static_issues"]}
            self.assertGreater(res1["audit_before"]["auto_fixable_count"], 0)
            self.assertEqual(after1["summary"]["auto_fixable_count"], 0)
            self.assertFalse(any(i["code"] == "FLAG_WIRE_OVERLAP" for i in after1["issues"]))
            self.assertFalse(any(i["code"] == "REDUNDANT_WIRE_NET" for i in after1["issues"]))

            # Case 2
            c2 = work / "case2"
            shutil.copytree(cases_dir / "case2_lint_defects_board", c2)
            res2 = run_agent_workflow(resolve_project_eprj3(c2), mode="host", apply=True, static_only=True)
            preview2 = res2["fix_result"]
            self.assertEqual(preview2["status"], "dry_run")
            after2 = {"summary": preview2["after_static_summary"], "issues": preview2["after_static_issues"]}
            self.assertIn("NET_LABEL_OFF_GRID", res2["decision"]["approved_rules"])
            self.assertIn("LABEL_PIN_OVERLAP", res2["decision"]["approved_rules"])
            self.assertEqual(after2["summary"]["auto_fixable_count"], 0)
            self.assertFalse(any(i["code"] == "FLAG_WIRE_OVERLAP" for i in after2["issues"]))

            # Case 3
            c3 = work / "case3"
            shutil.copytree(cases_dir / "case3_boundary_fault_board", c3)
            res3 = run_agent_workflow(resolve_project_eprj3(c3), mode="host", apply=True, static_only=True)
            preview3 = res3["fix_result"]
            self.assertEqual(preview3["status"], "dry_run")
            after3 = {"summary": preview3["after_static_summary"], "issues": preview3["after_static_issues"]}
            self.assertEqual(after3["summary"]["auto_fixable_count"], 0)
            self.assertFalse(any(i["code"] == "FLAG_WIRE_OVERLAP" for i in after3["issues"]))
            self.assertGreaterEqual(after3["summary"]["manual_only_count"], 1)
            self.assertTrue(
                any(i["code"] == "MISSING_FOOTPRINT_OR_DEVICE" for i in after3["issues"])
            )
            self.assertTrue(
                any(n["code"] == "MISSING_FOOTPRINT_OR_DEVICE" for n in res3["decision"]["reject_manual_notes"])
            )


if __name__ == "__main__":
    unittest.main()
