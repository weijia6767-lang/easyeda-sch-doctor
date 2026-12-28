"""Exercise opt-in routing on isolated copies. All coordinates are fixture assertions."""
import sys
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from sch_doctor.esch2_parser import Esch2Document
from sch_doctor.sch_auditor import audit_esch2_static
from sch_doctor.sch_fixer import DEFAULT_AUTO_RULES, fix_esch2_static, fix_project_with_gate
from sch_doctor.run_agent import run_agent_workflow

EXAMPLE = ROOT / "examples/case1_555_breathing_led"
ROUTING = DEFAULT_AUTO_RULES | {"ROUTE_FLAG"}
RESET = "8747773c349c0cbb"


class FlagRoutes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.page = Path(tmp.name) / "P1.esch2"
        self.original = next(EXAMPLE.rglob("*.esch2")).read_bytes()
        self.page.write_bytes(self.original)

    def test_default_leaves_eight_inverted_flags_for_review(self):
        fix_esch2_static(self.page)
        self.assertEqual(sum(i["code"] == "INVERTED_NET_FLAG" for i in audit_esch2_static(self.page)), 8)

    def test_routes_existing_leaf_and_preserves_fixed_end_and_wire_group(self):
        result = fix_esch2_static(self.page, rules=ROUTING)
        routes = {a["target_id"]: a for a in result["applied_actions"] if a["rule"] == "ROUTE_FLAG"}
        self.assertIn(RESET, routes)
        self.assertTrue(any(a["detail"].find("GND") >= 0 for a in routes.values()))
        path = routes[RESET]["path"]
        self.assertEqual(path[0], (750, 485))
        self.assertEqual(path[1][0], 750)
        self.assertLess(path[1][1], 485)
        self.assertLessEqual(len(path), 7)
        self.assertLessEqual(sum(math.dist(a, b) for a, b in zip(path, path[1:])), 180)
        doc = Esch2Document.load(self.page)
        flag = next(c for c in doc.get_components() if c["id"] == RESET)
        self.assertEqual(flag["rotation"], 0)
        self.assertEqual((flag["x"], flag["y"]), path[-1])
        wire = next(w for w in doc.get_wires() if w["id"] == "da98228712d1be60")
        segments = [((l["startX"], l["startY"]), (l["endX"], l["endY"])) for l in wire["lines"]]
        self.assertEqual(segments, [((760, 485), (750, 485)), *zip(path, path[1:])])
        for a, b in segments:
            self.assertNotEqual(a[0] == b[0], a[1] == b[1])
        self.assertFalse(any(i["target_id"] in routes for i in audit_esch2_static(self.page)))
        self.assertFalse(any(i["target_id"] in routes for i in result["skipped_manual_issues"]))

    def test_locked_crossed_short_or_shared_leads_are_not_routed(self):
        for kind in ("locked", "crossing", "shared", "short", "disconnected", "blocked"):
            with self.subTest(kind=kind):
                self.page.write_bytes(self.original)
                doc = Esch2Document.load(self.page)
                if kind == "locked":
                    doc.update_record_payload("ace398806ed02fc9", lambda p: dict(p, locked=True))
                elif kind == "disconnected":
                    doc.update_record_payload("ca13a47d8b0caa65", lambda p: dict(p, startX=755))
                elif kind == "short":
                    doc.update_record_payload(RESET, lambda p: dict(p, y=480))
                    doc.update_record_payload("ace398806ed02fc9", lambda p: dict(p, endY=480))
                else:
                    y = {"crossing": 475, "shared": 470, "blocked": 480}[kind]
                    # Move a different wire through the leaf, or branch at its tip.
                    doc.update_record_payload("023f20d711ed0578", lambda p: dict(
                        p, startX=750 if kind == "shared" else 730, endX=775, startY=y, endY=y))
                doc.dump(self.page)
                fix_esch2_static(self.page, rules=ROUTING)
                flag = next(c for c in Esch2Document.load(self.page).get_components() if c["id"] == RESET)
                self.assertEqual(flag["rotation"], 180)

    def test_host_preview_reports_routes_without_changing_input(self):
        before = next(EXAMPLE.rglob("*.esch2"))
        out = run_agent_workflow(EXAMPLE, apply=True, static_only=True, route_flags=True)
        self.assertIn("ROUTE_FLAG", out["decision"]["approved_rules"])
        fix = out["fix_result"]
        self.assertEqual(fix["status"], "dry_run")
        self.assertLess(fix["after_static_summary"]["manual_only_count"], 13)
        self.assertEqual(before.read_bytes(), self.original)

    def test_boundary_board_keeps_missing_device_and_routes_independent_leads(self):
        project = ROOT / "examples/case3_boundary_fault_board"
        out = run_agent_workflow(project, apply=True, static_only=True, route_flags=True)
        fix = out["fix_result"]
        self.assertEqual(fix["status"], "dry_run")
        self.assertEqual(fix["file_results"][0]["fixed_inverted_flags"], 7)
        self.assertTrue(any(i["code"] == "MISSING_FOOTPRINT_OR_DEVICE"
                            for i in fix["remaining_manual_issues"]))

    def test_unapproved_text_and_labels_cannot_be_changed_by_routing(self):
        result = fix_esch2_static(self.page, rules={"ROUTE_FLAG"})
        self.assertEqual(result["applied_actions"], [])
        self.assertEqual(self.page.read_bytes(), self.original)

    def test_shifted_pin_and_renamed_net_do_not_depend_on_sample_coordinates(self):
        doc = Esch2Document.load(self.page)
        flag = next(c for c in doc.get_components() if c["id"] == RESET)
        for key in ("Name", "Global Net Name"):
            doc.update_record_payload(flag["attrs"][key]["id"], lambda p: dict(p, value="AUX"))
        doc.remove_records_by_ids({"baca0ffd4c916af9"})
        doc.update_record_payload(RESET, lambda p: dict(p, x=745))
        doc.update_record_payload("ca13a47d8b0caa65", lambda p: dict(p, endX=745))
        doc.update_record_payload("ace398806ed02fc9", lambda p: dict(p, startX=745, endX=745))
        doc.dump(self.page)
        result = fix_esch2_static(self.page, rules=ROUTING)
        action = next(a for a in result["applied_actions"] if a["target_id"] == RESET)
        self.assertEqual(action["path"][0], (745, 485))
        self.assertIn("AUX", action["detail"])

    def test_cli_exposes_opt_in_only_on_copy_workflows(self):
        from sch_doctor.__main__ import build_parser
        cli = build_parser()
        for command in (["repair", str(EXAMPLE), "--out", "new"], ["verify-cases", "--static-only"]):
            self.assertTrue(cli.parse_args([*command, "--route-flags"]).route_flags)
            self.assertFalse(cli.parse_args(command).route_flags)

    def test_new_physical_overlap_blocks_commit_even_with_matching_netlist(self):
        project = self.page.parent / "board"
        (project / "sch").mkdir(parents=True)
        (project / "board.eprj3").write_text("{}")
        page = project / "sch/P1.esch2"
        page.write_bytes(self.original)
        bridge = MagicMock()
        bridge.format_validate.return_value = {"ok": True, "value": {"ok": True, "summary": {"error": 0}}}
        def diag(overlaps):
            return {"pages": [{"drc": [], "overlaps": {"overlaps": overlaps}}],
                    "netlistProtel": "(\nGND\nR1-1\nC1-1\n)\n"}
        with patch("sch_doctor.sch_fixer._cli_collect_sch_diagnostics",
                   side_effect=[diag([]), diag([["U2", RESET]])]):
            result = fix_project_with_gate(project, rules=ROUTING, bridge=bridge)
        self.assertEqual(result["status"], "rolled_back")
        self.assertIn("重叠", result["reason"])
        self.assertEqual(page.read_bytes(), self.original)
