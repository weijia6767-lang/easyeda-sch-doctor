"""测试 CLI 桥接层的 JSON 解析、参数构造与异常处理（使用 mock 隔离外部进程）。"""

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sch_doctor.cli_bridge import EdaCliBridge, EdaCliError


class TestCliBridge(unittest.TestCase):
    def test_doctor_and_format_validate(self) -> None:
        bridge = EdaCliBridge(executable=Path("D:/lceda-pro/lceda-pro.exe"))
        fake_proc = MagicMock()
        fake_proc.returncode = 0
        fake_proc.stdout = json.dumps({"ok": True, "value": {"connected": True}})
        fake_proc.stderr = ""

        with patch("subprocess.run", return_value=fake_proc) as mock_run:
            res = bridge.doctor()
            self.assertTrue(res["ok"])
            self.assertTrue(res["value"]["connected"])
            called_cmd = mock_run.call_args[0][0]
            self.assertEqual(called_cmd[1], "doctor")

    def test_invoke_js_cleans_temp_file_on_error(self) -> None:
        bridge = EdaCliBridge(executable=Path("D:/lceda-pro/lceda-pro.exe"))
        fake_proc = MagicMock()
        fake_proc.returncode = 1
        fake_proc.stdout = json.dumps({"ok": False, "error": {"code": "EXECUTION_ERROR", "message": "boom"}})
        fake_proc.stderr = ""

        created_files: list[Path] = []

        def side_effect(cmd, **kwargs):
            idx = cmd.index("--code-file") + 1
            p = Path(cmd[idx])
            created_files.append(p)
            self.assertTrue(p.exists())
            return fake_proc

        with patch("subprocess.run", side_effect=side_effect):
            with self.assertRaises(EdaCliError):
                bridge.invoke_js("sid-1", "return 1;")

        self.assertEqual(len(created_files), 1)
        self.assertFalse(created_files[0].exists())


if __name__ == "__main__":
    unittest.main()
