"""测试 Agent 运行器（宿主模式与 OpenAI 兼容 API 模式）及 CLI 入口。"""

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tests.test_sch_auditor import DEFECTIVE_ESCH2


class TestAgentRunner(unittest.TestCase):
    def test_host_mode_approves_only_safe_rules(self) -> None:
        from sch_doctor.run_agent import run_agent_workflow

        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / "Demo"
            sch_dir = proj / "sch" / "Schematic1"
            sch_dir.mkdir(parents=True)
            eprj3 = proj / "Demo.eprj3"
            eprj3.write_text("{}", encoding="utf-8")
            (sch_dir / "P1.esch2").write_text(DEFECTIVE_ESCH2, encoding="utf-8", newline="\n")

            res = run_agent_workflow(eprj3, mode="host", apply=True, static_only=True)
            self.assertIn("REDUNDANT_WIRE_NET", res["decision"]["approved_rules"])
            self.assertEqual(res["fix_result"]["status"], "applied")
            self.assertEqual(res["fix_result"]["after_static_summary"]["auto_fixable_count"], 0)
            self.assertGreaterEqual(res["fix_result"]["after_static_summary"]["manual_only_count"], 1)

    def test_api_mode_parses_llm_decision_and_filters_whitelist(self) -> None:
        from sch_doctor.run_agent import run_agent_workflow

        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / "Demo"
            sch_dir = proj / "sch" / "Schematic1"
            sch_dir.mkdir(parents=True)
            eprj3 = proj / "Demo.eprj3"
            eprj3.write_text("{}", encoding="utf-8")
            (sch_dir / "P1.esch2").write_text(DEFECTIVE_ESCH2, encoding="utf-8", newline="\n")

            fake_llm_resp = json.dumps({
                "choices": [{
                    "message": {
                        "content": json.dumps({
                            "approved_rules": ["REDUNDANT_WIRE_NET", "UNSAFE_DELETE_COMPONENT"],
                            "reject_manual_notes": [{"code": "MISSING_FOOTPRINT_OR_DEVICE", "target": "C1", "advice": "补齐封装"}],
                            "summary": "只修冗余网络名",
                        }, ensure_ascii=False)
                    }
                }],
                "usage": {"total_tokens": 123},
            }).encode("utf-8")

            mock_cm = MagicMock()
            mock_cm.__enter__.return_value.read.return_value = fake_llm_resp
            mock_cm.__exit__.return_value = False

            with patch.dict("os.environ", {"TEST_LLM_KEY": "sk-dummy"}):
                with patch("urllib.request.urlopen", return_value=mock_cm):
                    res = run_agent_workflow(
                        eprj3,
                        mode="api",
                        provider_name="mock-provider",
                        model="mock-model",
                        base_url="https://example.com/v1",
                        api_key_env="TEST_LLM_KEY",
                        apply=True,
                        static_only=True,
                    )

            self.assertEqual(res["decision"]["approved_rules"], ["REDUNDANT_WIRE_NET"])
            self.assertEqual(res["fix_result"]["status"], "applied")


if __name__ == "__main__":
    unittest.main()
