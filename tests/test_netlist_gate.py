"""测试 Protel2 网表解析与等价门禁逻辑。"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


NETLIST_A = """[
DESIGNATOR
R1
*
]
(
GND
J1-1 Passive
R1-1 Passive
)
(
VBUS
J1-2 Passive
C1-2 Passive
)
(
$1N1
R1-2 Passive
LED1-1 Input
)
"""

NETLIST_B_RENAMED_ANON = """[
DESIGNATOR
R1
*
]
(
GND
R1-1 Passive
J1-1 Passive
)
(
VBUS
C1-2 Passive
J1-2 Passive
)
(
$1N99
LED1-1 Input
R1-2 Passive
)
"""

NETLIST_C_BROKEN = """[
DESIGNATOR
R1
*
]
(
GND
J1-1 Passive
)
(
VBUS
J1-2 Passive
C1-2 Passive
)
(
$1N1
R1-2 Passive
LED1-1 Input
)
"""


class TestNetlistGate(unittest.TestCase):
    def test_identical_and_anon_renamed_are_equivalent(self) -> None:
        from sch_doctor.netlist_gate import compare_netlists

        res = compare_netlists(NETLIST_A, NETLIST_B_RENAMED_ANON)
        self.assertTrue(res["equivalent"])
        self.assertEqual(res["named_diffs"], [])
        self.assertEqual(res["anon_added"], [])
        self.assertEqual(res["anon_removed"], [])

    def test_missing_pin_fails_equivalence_gate(self) -> None:
        from sch_doctor.netlist_gate import compare_netlists

        res = compare_netlists(NETLIST_A, NETLIST_C_BROKEN)
        self.assertFalse(res["equivalent"])
        self.assertEqual(len(res["named_diffs"]), 1)
        self.assertEqual(res["named_diffs"][0]["net"], "GND")
        self.assertIn("R1-1", res["named_diffs"][0]["missing_in_after"])


if __name__ == "__main__":
    unittest.main()
