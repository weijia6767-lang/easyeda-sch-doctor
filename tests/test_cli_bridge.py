"""测试 CLI 桥接层的 JSON 解析、参数构造与异常处理（使用 mock 隔离外部进程）。"""

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sch_doctor.cli_bridge import EdaCliBridge, EdaCliError, staged_project_context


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

    def test_staged_context_stages_when_already_open_in_gui(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj_dir = root / "MyBoard"
            proj_dir.mkdir(parents=True)
            eprj3 = proj_dir / "MyBoard.eprj3"
            eprj3.write_text("{}", encoding="utf-8")

            fake_bridge = MagicMock()
            fake_bridge.list_sessions.return_value = [
                {"sessionId": "s1", "status": "alive", "origin": "user", "path": None, "title": "MyBoard | 嘉立创EDA(专业版)"}
            ]

            with patch("sch_doctor.cli_bridge.get_app_project_dirs", return_value=[root]):
                with staged_project_context(eprj3, bridge=fake_bridge) as target:
                    self.assertNotEqual(target.resolve(), eprj3.resolve())
                    self.assertTrue(target.is_file())
                    self.assertEqual(target.name, "MyBoard.eprj3")
                    self.assertIn("_sch_doctor_stage_", target.as_posix())


if __name__ == "__main__":
    unittest.main()
