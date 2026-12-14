"""测试安全自动修复引擎与网表门禁自动回滚。"""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tests.test_sch_auditor import DEFECTIVE_ESCH2


class TestSchFixer(unittest.TestCase):
    def test_static_fix_cleans_redundant_net_aligns_grid_and_preserves_manual(self) -> None:
        from sch_doctor.esch2_parser import Esch2Document
        from sch_doctor.sch_auditor import audit_esch2_static
        from sch_doctor.sch_fixer import fix_esch2_static

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "P1.esch2"
            p.write_text(DEFECTIVE_ESCH2, encoding="utf-8", newline="\n")

            # dry_run 不应写盘
            dry = fix_esch2_static(p, dry_run=True)
            self.assertGreater(len(dry["applied_actions"]), 0)
            self.assertEqual(p.read_text(encoding="utf-8"), DEFECTIVE_ESCH2)

            # 真实修复
            res = fix_esch2_static(p, dry_run=False)
            self.assertGreaterEqual(res["removed_redundant_nets"], 1)
            self.assertGreaterEqual(res["fixed_inverted_flags"], 1)
            self.assertGreaterEqual(res["aligned_net_labels"], 1)
            self.assertTrue(any(i["code"] == "MISSING_FOOTPRINT_OR_DEVICE" for i in res["skipped_manual_issues"]))

            # 复查修复后只剩不可自动修的人工项
            after_issues = audit_esch2_static(p)
            after_codes = {i["code"] for i in after_issues}
            self.assertNotIn("REDUNDANT_WIRE_NET", after_codes)
            self.assertNotIn("INVERTED_NET_FLAG", after_codes)
            self.assertNotIn("NET_LABEL_OFF_GRID", after_codes)
            self.assertIn("MISSING_FOOTPRINT_OR_DEVICE", after_codes)

            # 非冗余信号标签 SIG_A 仍保留且已对齐到 5 网格
            doc = Esch2Document.load(p)
            wires = {w["id"]: w for w in doc.get_wires()}
            self.assertEqual(len(wires["w2"]["net_attrs"]), 1)
            self.assertEqual(wires["w2"]["net_attrs"][0]["value"], "SIG_A")
            self.assertEqual(wires["w2"]["net_attrs"][0]["x"] % 5, 0)

    def test_gate_rolls_back_on_netlist_mismatch(self) -> None:
        from sch_doctor.sch_fixer import fix_project_with_gate

        with tempfile.TemporaryDirectory() as td:
            proj_dir = Path(td) / "DemoProj"
            sch_dir = proj_dir / "sch" / "Schematic1"
            sch_dir.mkdir(parents=True)
            eprj3 = proj_dir / "DemoProj.eprj3"
            eprj3.write_text("{}", encoding="utf-8")
            p1 = sch_dir / "P1.esch2"
            p1.write_bytes(DEFECTIVE_ESCH2.encode("utf-8"))
            original_bytes = p1.read_bytes()

            fake_bridge = MagicMock()
            fake_bridge.open_project.side_effect = ["sid-before", "sid-after"]
            fake_bridge.format_validate.return_value = {"ok": True, "value": {"ok": True, "summary": {"error": 0}}}
            # 模拟修复前后网表出现差异，触发强制回滚
            fake_bridge.invoke_js.side_effect = [
                {"ok": True, "value": {"pages": [], "netlistProtel": "(\nGND\nR1-1\nC1-1\n)\n"}},
                {"ok": True, "value": {"pages": [], "netlistProtel": "(\nGND\nR1-1\n)\n"}},
            ]

            res = fix_project_with_gate(eprj3, bridge=fake_bridge, dry_run=False)
            self.assertEqual(res["status"], "rolled_back")
            self.assertFalse(res["netlist_gate"]["equivalent"])
            self.assertEqual(p1.read_bytes(), original_bytes)


if __name__ == "__main__":
    unittest.main()
