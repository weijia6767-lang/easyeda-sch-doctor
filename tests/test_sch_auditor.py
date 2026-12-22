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
    # 倒置 GND (rotation=180)，带水平折弯且下方无阻挡，可安全镜像引线扶正
    '{"type":"COMPONENT","ticket":12,"id":"gnd_up"}||{"partId":"pid","x":240,"y":350,"rotation":180,"isMirror":false}|',
    '{"type":"ATTR","ticket":12,"id":"g1"}||{"parentId":"gnd_up","key":"Symbol","value":"sym_gnd"}|',
    '{"type":"ATTR","ticket":12,"id":"g2"}||{"parentId":"gnd_up","key":"Global Net Name","value":"GND"}|',
    # 连接到倒置 GND 的导线且带冗余 NET 标签
    '{"type":"WIRE","ticket":13,"id":"w1"}||{"groupId":"","locked":false}|',
    '{"type":"LINE","ticket":13,"id":"l1a"}||{"lineGroup":"w1","startX":220,"startY":330,"endX":240,"endY":330}|',
    '{"type":"LINE","ticket":13,"id":"l1"}||{"lineGroup":"w1","startX":240,"startY":330,"endX":240,"endY":350}|',
    '{"type":"ATTR","ticket":13,"id":"wn1"}||{"parentId":"w1","key":"NET","value":"GND","x":240,"y":340}|',
    # 离网信号线标签 (x=302.5)
    '{"type":"WIRE","ticket":14,"id":"w2"}||{"groupId":"","locked":false}|',
    '{"type":"LINE","ticket":14,"id":"l2"}||{"lineGroup":"w2","startX":300,"startY":300,"endX":335,"endY":300}|',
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

    def test_short_off_grid_wire_requires_manual_review(self):
        from sch_doctor.sch_auditor import audit_esch2_static
        from sch_doctor.sch_fixer import fix_esch2_static

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "P1.esch2"
            sample = DEFECTIVE_ESCH2.replace('"endX":335', '"endX":305').encode()
            p.write_bytes(sample)
            issue = next(i for i in audit_esch2_static(p) if i["code"] == "NET_LABEL_OFF_GRID")
            self.assertFalse(issue["auto_fixable"])
            fix_esch2_static(p, rules=["NET_LABEL_OFF_GRID"])
            self.assertEqual(p.read_bytes(), sample)

    def test_inherited_device_footprint_and_component_duplicate_net_label(self) -> None:
        from sch_doctor.sch_auditor import audit_esch2_static

        esch2 = "\n".join([
            '{"type":"DOCHEAD","ticket":1}||{"docType":"SYMBOL","uuid":"sym_res"}|',
            '{"type":"META","ticket":1,"id":"META"}||{"title":"R0805","docType":2}|',
            '{"type":"DOCHEAD","ticket":2}||{"docType":"DEVICE","uuid":"dev_with_fp"}|',
            '{"type":"META","ticket":2,"id":"META"}||{"title":"R1","attributes":{"Footprint":"fp_0805","Symbol":"sym_res"}}|',
            '{"type":"DOCHEAD","ticket":3}||{"docType":"SCH_PAGE","uuid":"p1"}|',
            '{"type":"META","ticket":3,"id":"META"}||{"title":"P1"}|',
            '{"type":"COMPONENT","ticket":10,"id":"c_r1"}||{"partId":"R1","x":200,"y":300,"rotation":0,"isMirror":false}|',
            '{"type":"ATTR","ticket":10,"id":"a1"}||{"parentId":"c_r1","key":"Symbol","value":"sym_res"}|',
            '{"type":"ATTR","ticket":10,"id":"a2"}||{"parentId":"c_r1","key":"Device","value":"dev_with_fp"}|',
            '{"type":"ATTR","ticket":10,"id":"a3"}||{"parentId":"c_r1","key":"Footprint","value":null}|',
            '{"type":"ATTR","ticket":10,"id":"a4"}||{"parentId":"c_r1","key":"Designator","value":"R1"}|',
            # 两条首尾相接的导线共享同一个网络标签名 TRI_WAVE -> 第2个应判冗余
            '{"type":"WIRE","ticket":11,"id":"w1"}||{"groupId":""}|',
            '{"type":"LINE","ticket":11,"id":"l1"}||{"lineGroup":"w1","startX":100,"startY":100,"endX":150,"endY":100}|',
            '{"type":"ATTR","ticket":11,"id":"n1"}||{"parentId":"w1","key":"NET","value":"TRI_WAVE","x":125,"y":100}|',
            '{"type":"WIRE","ticket":12,"id":"w2"}||{"groupId":""}|',
            '{"type":"LINE","ticket":12,"id":"l2"}||{"lineGroup":"w2","startX":150,"startY":100,"endX":200,"endY":100}|',
            '{"type":"ATTR","ticket":12,"id":"n2"}||{"parentId":"w2","key":"NET","value":"TRI_WAVE","x":175,"y":100}|',
        ]) + "\n"

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "P1.esch2"
            p.write_text(esch2, encoding="utf-8", newline="\n")
            issues = audit_esch2_static(p)
            codes = [i["code"] for i in issues]
            self.assertNotIn("MISSING_FOOTPRINT_OR_DEVICE", codes)
            self.assertEqual(codes.count("REDUNDANT_WIRE_NET"), 1)
            self.assertEqual(issues[0]["target_id"], "n2")

    def test_inverted_flag_obstructed_marked_manual_and_flag_wire_overlap_detected(self) -> None:
        from sch_doctor.sch_auditor import audit_esch2_static

        esch2 = "\n".join([
            '{"type":"DOCHEAD","ticket":1}||{"docType":"SYMBOL","uuid":"sym_gnd"}|',
            '{"type":"META","ticket":1,"id":"META"}||{"title":"Ground-GND","docType":18}|',
            '{"type":"DOCHEAD","ticket":2}||{"docType":"SCH_PAGE","uuid":"p1"}|',
            '{"type":"META","ticket":2,"id":"META"}||{"title":"P1"}|',
            # 场景 A：rot=0 GND 主体压在向下引线上 -> 检出 FLAG_WIRE_OVERLAP
            '{"type":"COMPONENT","ticket":10,"id":"gnd_overlap"}||{"partId":"p","x":100,"y":200,"rotation":0,"isMirror":false}|',
            '{"type":"ATTR","ticket":10,"id":"ga1"}||{"parentId":"gnd_overlap","key":"Symbol","value":"sym_gnd"}|',
            '{"type":"ATTR","ticket":10,"id":"ga2"}||{"parentId":"gnd_overlap","key":"Global Net Name","value":"GND"}|',
            '{"type":"WIRE","ticket":11,"id":"w_ov"}||{"groupId":""}|',
            '{"type":"LINE","ticket":11,"id":"lov1"}||{"lineGroup":"w_ov","startX":80,"startY":180,"endX":100,"endY":180}|',
            '{"type":"LINE","ticket":11,"id":"lov2"}||{"lineGroup":"w_ov","startX":100,"startY":180,"endX":100,"endY":200}|',
            # 场景 B：rot=180 倒置 GND，但下方有横向导线阻挡镜像 -> 不可盲修(auto_fixable=False)
            '{"type":"COMPONENT","ticket":12,"id":"gnd_blocked"}||{"partId":"p","x":200,"y":200,"rotation":180,"isMirror":false}|',
            '{"type":"ATTR","ticket":12,"id":"gb1"}||{"parentId":"gnd_blocked","key":"Symbol","value":"sym_gnd"}|',
            '{"type":"ATTR","ticket":12,"id":"gb2"}||{"parentId":"gnd_blocked","key":"Global Net Name","value":"GND"}|',
            '{"type":"WIRE","ticket":13,"id":"w_blk"}||{"groupId":""}|',
            '{"type":"LINE","ticket":13,"id":"lb1"}||{"lineGroup":"w_blk","startX":180,"startY":180,"endX":200,"endY":180}|',
            '{"type":"LINE","ticket":13,"id":"lb2"}||{"lineGroup":"w_blk","startX":200,"startY":180,"endX":200,"endY":200}|',
            '{"type":"WIRE","ticket":14,"id":"w_obs"}||{"groupId":""}|',
            '{"type":"LINE","ticket":14,"id":"lo1"}||{"lineGroup":"w_obs","startX":180,"startY":165,"endX":220,"endY":165}|',
        ]) + "\n"

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "P1.esch2"
            p.write_text(esch2, encoding="utf-8", newline="\n")
            issues = audit_esch2_static(p)
            by_target = {i["target_id"]: i for i in issues}
            self.assertEqual(by_target["gnd_overlap"]["code"], "FLAG_WIRE_OVERLAP")
            self.assertTrue(by_target["gnd_overlap"]["auto_fixable"])
            self.assertEqual(by_target["gnd_blocked"]["code"], "INVERTED_NET_FLAG")
            self.assertFalse(by_target["gnd_blocked"]["auto_fixable"])


if __name__ == "__main__":
    unittest.main()
