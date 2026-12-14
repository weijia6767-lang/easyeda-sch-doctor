"""测试 .esch2 无损解析器与 JLCEDA CLI 桥接。"""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


SAMPLE_ESCH2 = "\n".join([
    '{"type":"DOCHEAD","ticket":1}||{"docType":"SYMBOL","uuid":"sym_pwr"}|',
    '{"type":"META","ticket":1,"id":"META"}||{"title":"Power-5V","docType":18}|',
    '{"type":"DOCHEAD","ticket":2}||{"docType":"SYMBOL","uuid":"sym_gnd"}|',
    '{"type":"META","ticket":2,"id":"META"}||{"title":"Ground-GND","docType":18}|',
    '{"type":"DOCHEAD","ticket":3}||{"docType":"SYMBOL","uuid":"sym_res"}|',
    '{"type":"META","ticket":3,"id":"META"}||{"title":"R0805","docType":2}|',
    '{"type":"DOCHEAD","ticket":4}||{"docType":"SCH_PAGE","uuid":"page_1"}|',
    '{"type":"META","ticket":4,"id":"META"}||{"title":"P1"}|',
    '{"type":"COMPONENT","ticket":10,"id":"comp_r1"}||{"partId":"R1.1","x":200,"y":300,"rotation":0,"isMirror":false}|',
    '{"type":"ATTR","ticket":10,"id":"a1"}||{"parentId":"comp_r1","key":"Symbol","value":"sym_res"}|',
    '{"type":"ATTR","ticket":10,"id":"a2"}||{"parentId":"comp_r1","key":"Device","value":"dev_r1"}|',
    '{"type":"ATTR","ticket":10,"id":"a3"}||{"parentId":"comp_r1","key":"Footprint","value":"fp_0805"}|',
    '{"type":"ATTR","ticket":10,"id":"a4"}||{"parentId":"comp_r1","key":"Designator","value":"R1"}|',
    '{"type":"COMPONENT","ticket":11,"id":"flag_gnd"}||{"partId":"pid1","x":200,"y":250,"rotation":180,"isMirror":false}|',
    '{"type":"ATTR","ticket":11,"id":"ag1"}||{"parentId":"flag_gnd","key":"Symbol","value":"sym_gnd"}|',
    '{"type":"ATTR","ticket":11,"id":"ag2"}||{"parentId":"flag_gnd","key":"Global Net Name","value":"GND"}|',
    '{"type":"WIRE","ticket":12,"id":"w1"}||{"groupId":"","locked":false,"zIndex":10}|',
    '{"type":"LINE","ticket":12,"id":"l1"}||{"lineGroup":"w1","startX":200,"startY":280,"endX":200,"endY":250}|',
    '{"type":"ATTR","ticket":12,"id":"wn1"}||{"parentId":"w1","key":"NET","value":"GND","x":200,"y":265}|',
    '{"type":"ATTR","ticket":13,"id":"empty_attr"}|||',
]) + "\n"


class TestEsch2Parser(unittest.TestCase):
    def test_lossless_roundtrip(self) -> None:
        from sch_doctor.esch2_parser import Esch2Document

        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "test.esch2"
            dst = Path(td) / "out.esch2"
            src.write_bytes(SAMPLE_ESCH2.encode("utf-8"))

            doc = Esch2Document.load(src)
            doc.dump(dst)

            self.assertEqual(src.read_bytes(), dst.read_bytes())

    def test_parse_components_and_wires(self) -> None:
        from sch_doctor.esch2_parser import Esch2Document

        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "test.esch2"
            src.write_text(SAMPLE_ESCH2, encoding="utf-8", newline="\n")
            doc = Esch2Document.load(src)

            comps = {c["id"]: c for c in doc.get_components()}
            self.assertIn("comp_r1", comps)
            self.assertFalse(comps["comp_r1"]["is_net_flag"])
            self.assertEqual(comps["comp_r1"]["designator"], "R1")

            self.assertIn("flag_gnd", comps)
            self.assertTrue(comps["flag_gnd"]["is_net_flag"])
            self.assertEqual(comps["flag_gnd"]["net_flag_kind"], "ground")
            self.assertEqual(comps["flag_gnd"]["global_net_name"], "GND")
            self.assertEqual(comps["flag_gnd"]["rotation"], 180)

            wires = doc.get_wires()
            self.assertEqual(len(wires), 1)
            self.assertEqual(wires[0]["id"], "w1")
            self.assertEqual(len(wires[0]["lines"]), 1)
            self.assertEqual(len(wires[0]["net_attrs"]), 1)
            self.assertEqual(wires[0]["net_attrs"][0]["value"], "GND")

    def test_remove_and_update_preserves_format(self) -> None:
        from sch_doctor.esch2_parser import Esch2Document

        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "test.esch2"
            src.write_text(SAMPLE_ESCH2, encoding="utf-8", newline="\n")
            doc = Esch2Document.load(src)

            removed = doc.remove_records_by_ids({"wn1"})
            self.assertEqual(removed, 1)
            updated = doc.update_record_payload("flag_gnd", lambda p: {**p, "rotation": 0})
            self.assertTrue(updated)

            out_path = Path(td) / "fixed.esch2"
            doc.dump(out_path)
            lines = out_path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), len(SAMPLE_ESCH2.splitlines()) - 1)
            for line in lines:
                self.assertIn("||", line)
                self.assertTrue(line.endswith("|"))

            reloaded = Esch2Document.load(out_path)
            wires = reloaded.get_wires()
            self.assertEqual(len(wires[0]["net_attrs"]), 0)
            comps = {c["id"]: c for c in reloaded.get_components()}
            self.assertEqual(comps["flag_gnd"]["rotation"], 0)


if __name__ == "__main__":
    unittest.main()
