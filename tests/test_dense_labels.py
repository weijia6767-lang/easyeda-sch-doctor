"""Regression tests for optional vertical placement of long component names."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from sch_doctor.esch2_parser import Esch2Document
from sch_doctor.sch_auditor import audit_esch2_static
from sch_doctor.sch_fixer import DEFAULT_AUTO_RULES, fix_esch2_static

DENSE = DEFAULT_AUTO_RULES | {"DENSE_LABELS"}


def names(page):
    return {c["designator"]: c["attrs"]["Name"] for c in Esch2Document.load(page).get_components()
            if c["designator"] in {"LED1", "LED2"}}


class DenseLabels(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.page = Path(temp.name) / "P1.esch2"
        self.original = next((ROOT / "examples/case1_555_breathing_led").rglob("*.esch2")).read_bytes()
        self.page.write_bytes(self.original)

    def test_only_approved_moving_and_dense_rules_can_reposition_manual_names(self):
        for rules in (DEFAULT_AUTO_RULES, DENSE - {"COMPONENT_TEXT_OVERLAP"}, {"DENSE_LABELS"}):
            with self.subTest(rules=rules):
                self.page.write_bytes(self.original)
                before = names(self.page)
                result = fix_esch2_static(self.page, rules=rules)
                self.assertEqual(names(self.page), before)
                self.assertNotIn("DENSE_LABELS", [a["rule"] for a in result["applied_actions"]])

    def test_visible_names_reflow_even_without_routing_preserving_style_and_source_text(self):
        before = names(self.page)
        preview = fix_esch2_static(self.page, rules=DENSE, dry_run=True)
        self.assertEqual(self.page.read_bytes(), self.original)
        result = fix_esch2_static(self.page, rules=DENSE)
        self.assertEqual(result["applied_actions"], preview["applied_actions"])
        moved = [a["target_id"] for a in result["applied_actions"] if a["rule"] == "DENSE_LABELS"]
        self.assertCountEqual(moved, [a["id"] for a in before.values()])
        for key, a in names(self.page).items():
            self.assertEqual(a["payload"], dict(before[key]["payload"], x=a["x"], y=a["y"], rotation=90))
        for issues in (audit_esch2_static(self.page), result["skipped_manual_issues"]):
            self.assertFalse(any(i["target_id"] in moved for i in issues))
            self.assertEqual(sum(i["code"] == "INVERTED_NET_FLAG" for i in issues), 8)

    def test_protected_name_or_owner_does_not_move(self):
        for lock_owner in (True, False):
            with self.subTest(lock_owner=lock_owner):
                self.page.write_bytes(self.original)
                doc = Esch2Document.load(self.page)
                attr = names(self.page)["LED2"]
                uid = attr["payload"]["parentId"] if lock_owner else attr["id"]
                doc.update_record_payload(uid, lambda p: dict(p, locked=True))
                doc.dump(self.page)
                before = names(self.page)["LED2"]
                result = fix_esch2_static(self.page, rules=DENSE | {"ROUTE_FLAG"})
                self.assertEqual(names(self.page)["LED2"], before)
                self.assertTrue(any(i["target_id"] == attr["id"] for i in result["skipped_manual_issues"]))
                self.assertLess(result["fixed_inverted_flags"], 8)

    def test_routing_after_reflow_clears_eight_inversions_without_new_label_overlap(self):
        for project in sorted((ROOT / "examples").glob("case*")):
            with self.subTest(project=project.name):
                self.page.write_bytes(next(project.rglob("*.esch2")).read_bytes())
                result = fix_esch2_static(self.page, rules=DENSE | {"ROUTE_FLAG"})
                self.assertEqual(result["fixed_inverted_flags"], 8)
                issues = audit_esch2_static(self.page)
                self.assertFalse(any(i["auto_fixable"] or i["code"] in {
                    "INVERTED_NET_FLAG", "FLAG_WIRE_OVERLAP"} for i in issues))
                self.assertEqual([i["designator_or_net"] for i in issues
                                  if i["code"] == "COMPONENT_TEXT_OVERLAP"], ["U1.Designator"])
