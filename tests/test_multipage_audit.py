import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sch_doctor.sch_auditor import audit_project, render_markdown_report


class MultiAudit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.entry = Path(tmp.name) / "demo.eprj3"
        self.entry.write_text(json.dumps({"profile": {"sheets": {
            uid: {"uuid": uid, "schematic_uuid": "one"} for uid in ("a", "b")}}}))
        self.paths = []
        self.pages = []
        for uid in ("a", "b"):
            path = self.entry.parent / "sch" / uid / "P1.esch2"
            path.parent.mkdir(parents=True)
            path.write_text('{"type":"DOCHEAD"}||{"docType":"SCH_PAGE","uuid":"' + uid + '"}|')
            self.paths.append(path)
            self.pages.append(dict(pageUuid=uid, pageName="P1", overlaps={"overlaps": []}, drc=[]))
        self.issue = dict(type="warn", rule="CHECKFLOATPIN",
                          primitives=[dict(name="R9.2", sheet="b", primitiveId="t")])

    def audit(self):
        diag = dict(pages=self.pages, netlistProtel="[\nDESIGNATOR\nR1\n0603\n*\n]\n(\nGND\nR1-1\n)\n")
        with patch("sch_doctor.sch_auditor._cli_collect_sch_diagnostics", return_value=diag):
            return audit_project(self.entry, bridge=MagicMock())

    def test_duplicate_observations_keep_multiplicity_and_real_owner(self):
        for pg in self.pages:
            pg["drc"] = [self.issue, copy.deepcopy(self.issue)]
        self.pages[1]["overlaps"]["overlaps"].append({"ids": ["A", "B"]})
        result = self.audit()
        self.assertEqual(result["summary"]["drc_total"], 2)
        for issue in result["issues"]:
            expected = self.entry if issue["code"] == "SINGLE_PIN_NET_OR_DANGLING" else self.paths[1]
            self.assertEqual(issue["file"], expected.resolve().as_posix())
        md = render_markdown_report(result)
        self.assertIn("b/P1.esch2", md)
        self.assertIn("只读", md)

    def test_distinct_sheet_ids_and_cross_sheet_rule(self):
        cross = dict(self.issue, primitives=[dict(sheet=s, name="U") for s in ("b", "a")])
        for pg in self.pages:
            pg["drc"] = [cross, dict(self.issue, primitives=[dict(sheet=pg["pageUuid"], name="A")])]
        result = self.audit()
        self.assertEqual(result["summary"]["drc_total"], 3)
        self.assertEqual(result["dynamic_drc"][0]["sheet_ids"], ["a", "b"])
        self.assertIn("a/P1.esch2", render_markdown_report(result))

    def test_missing_duplicated_unknown_or_invalid_page_fails(self):
        good = self.pages
        for pages in ([], good[:1], [good[0], good[0]], [good[0], dict(good[1], pageUuid="z")],
                      [good[0], dict(good[1], drc=None)], [good[0], dict(good[1], overlaps={})]):
            self.pages = pages
            with self.subTest(pages=pages), self.assertRaises(ValueError):
                self.audit()

    def test_missing_manifest_sheet_fails_before_client(self):
        self.paths[1].unlink()
        with self.assertRaises(ValueError):
            audit_project(self.entry, static_only=True)

    def test_two_schematics_require_static_mode(self):
        data = json.loads(self.entry.read_text())
        data["profile"]["sheets"]["b"]["schematic_uuid"] = "other"
        self.entry.write_text(json.dumps(data))
        self.assertTrue(audit_project(self.entry, static_only=True)["static_only"])
        with self.assertRaisesRegex(ValueError, "static-only"):
            self.audit()

    def test_no_pages_or_malformed_profile_is_not_clean(self):
        self.entry.write_text('{"profile":null}')
        with self.assertRaises(ValueError):
            audit_project(self.entry, static_only=True)
        for path in self.paths:
            path.unlink()
        with self.assertRaises(ValueError):
            audit_project(self.entry, static_only=True)
