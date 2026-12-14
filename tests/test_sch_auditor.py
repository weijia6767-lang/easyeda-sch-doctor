"""测试原理图静态规范体检器。"""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


DEFECTIVE_ESCH2 = "\n".join([
    '{"type":"DOCHEAD","ticket":1}||{"docType":"SYMBOL","uuid":"sym_gnd"}|',
    '{"type":"META","ticket":1,"id":"META"}||{"title":"Ground-GND","docType":18}|',
    '{"type":"DOCHEAD","ticket":2}||{"docType":"SYMBOL","uuid":"sym_res"}|',
    '{"type":"META","ticket":2,"id":"META"}||{"title":"R0805","docType":2}|',
    '{"type":"DOCHEAD","ticket":3}||{"docType":"SCH_PAGE","uuid":"p1"}|',
    '{"type":"META","ticket":3,"id":"META"}||{"title":"P1"}|',
    # 正常器件 R1
    '{"type":"COMPONENT","ticket":10,"id":"c_r1"}||{"partId":"R1","x":200,"y":300,"rotation":0,"isMirror":false}|',
    '{"type":"ATTR","ticket":10,"id":"a1"}||{"parentId":"c_r1","key":"Symbol","value":"sym_res"}|',
    '{"type":"ATTR","ticket":10,"id":"a2"}||{"parentId":"c_r1","key":"Device","value":"dev1"}|',
    '{"type":"ATTR","ticket":10,"id":"a3"}||{"parentId":"c_r1","key":"Footprint","value":"R0805"}|',
    '{"type":"ATTR","ticket":10,"id":"a4"}||{"parentId":"c_r1","key":"Designator","value":"R1"}|',
    # 缺失 Footprint 的器件 C1 (不可自动修复)
    '{"type":"COMPONENT","ticket":11,"id":"c_c1"}||{"partId":"C1","x":400,"y":300,"rotation":0,"isMirror":false}|',
    '{"type":"ATTR","ticket":11,"id":"b1"}||{"parentId":"c_c1","key":"Symbol","value":"sym_res"}|',
    '{"type":"ATTR","ticket":11,"id":"b2"}||{"parentId":"c_c1","key":"Device","value":""}|',
    '{"type":"ATTR","ticket":11,"id":"b3"}||{"parentId":"c_c1","key":"Footprint","value":null}|',
    '{"type":"ATTR","ticket":11,"id":"b4"}||{"parentId":"c_c1","key":"Designator","value":"C1"}|',
    # 倒置 GND (rotation=180)
    '{"type":"COMPONENT","ticket":12,"id":"gnd_up"}||{"partId":"pid","x":200,"y":350,"rotation":180,"isMirror":false}|',
    '{"type":"ATTR","ticket":12,"id":"g1"}||{"parentId":"gnd_up","key":"Symbol","value":"sym_gnd"}|',
    '{"type":"ATTR","ticket":12,"id":"g2"}||{"parentId":"gnd_up","key":"Global Net Name","value":"GND"}|',
    # 连接到倒置 GND 的导线且带冗余 NET 标签
    '{"type":"WIRE","ticket":13,"id":"w1"}||{"groupId":"","locked":false}|',
    '{"type":"LINE","ticket":13,"id":"l1"}||{"lineGroup":"w1","startX":200,"startY":330,"endX":200,"endY":350}|',
    '{"type":"ATTR","ticket":13,"id":"wn1"}||{"parentId":"w1","key":"NET","value":"GND","x":200,"y":340}|',
    # 离网信号线标签 (x=302.5)
    '{"type":"WIRE","ticket":14,"id":"w2"}||{"groupId":"","locked":false}|',
    '{"type":"LINE","ticket":14,"id":"l2"}||{"lineGroup":"w2","startX":300,"startY":300,"endX":305,"endY":300}|',
    '{"type":"ATTR","ticket":14,"id":"wn2"}||{"parentId":"w2","key":"NET","value":"SIG_A","x":302.5,"y":300}|',
]) + "\n"


class TestSchAuditor(unittest.TestCase):
    def test_static_audit_detects_all_rule_classes(self) -> None:
        from sch_doctor.sch_auditor import audit_esch2_static

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "P1.esch2"
            p.write_text(DEFECTIVE_ESCH2, encoding="utf-8", newline="\n")
            issues = audit_esch2_static(p)

            codes = {i["code"] for i in issues}
            self.assertIn("REDUNDANT_WIRE_NET", codes)
            self.assertIn("INVERTED_NET_FLAG", codes)
            self.assertIn("NET_LABEL_OFF_GRID", codes)
            self.assertIn("MISSING_FOOTPRINT_OR_DEVICE", codes)

            by_code = {i["code"]: i for i in issues}
            self.assertTrue(by_code["REDUNDANT_WIRE_NET"]["auto_fixable"])
            self.assertTrue(by_code["INVERTED_NET_FLAG"]["auto_fixable"])
            self.assertTrue(by_code["NET_LABEL_OFF_GRID"]["auto_fixable"])
            self.assertFalse(by_code["MISSING_FOOTPRINT_OR_DEVICE"]["auto_fixable"])


if __name__ == "__main__":
    unittest.main()
