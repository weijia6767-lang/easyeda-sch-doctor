import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sch_doctor.run_agent import call_openai_compatible, run_agent_workflow


class ApiEvidence(unittest.TestCase):
    def test_model_cannot_claim_a_readonly_run_wrote_files(self):
        reply = {"decision": {"summary": "全部已修复", "approved_rules": []}}
        src = Path(__file__).resolve().parents[1] / "examples" / "case1_555_breathing_led"
        with patch.dict("os.environ", {"SCH_TEST": "dummy"}), patch(
                "sch_doctor.run_agent.call_openai_compatible", return_value=reply):
            report = run_agent_workflow(src, mode="api", api_key_env="SCH_TEST",
                                        base_url="http://localhost/v1", static_only=True)
        self.assertIn("未写入", report["decision"]["summary"])
        self.assertEqual(report["decision"]["model_summary"], "全部已修复")
        self.assertIsNone(report["fix_result"])

    def request(self, **response):
        report = {"project": "public.eprj3", "summary": {}, "issues": []}
        cm = MagicMock()
        cm.__enter__.return_value.status = 200
        cm.__enter__.return_value.read.return_value = json.dumps(response).encode()
        with patch("urllib.request.urlopen", return_value=cm):
            return call_openai_compatible(report, "http://127.0.0.1:18263/v1", "requested", "dummy")

    def test_provider_model_and_status_are_observed(self):
        row = {"message": {"content": '{"approved_rules":[]}'}, "finish_reason": "stop"}
        evidence = self.request(choices=[row], model="observed", id="completion-1")["transport"]
        self.assertEqual(evidence, {"http_status": 200, "response_id": "completion-1",
                                    "response_model": "observed", "finish_reason": "stop"})

    def test_malformed_and_truncated_responses_do_not_grant_actions(self):
        for choices in ([], [{}], [{"message": {"content": None}}],
                        [{"message": {"content": '{"approved_rules":[]}'}, "finish_reason": "length"}]):
            with self.subTest(choices=choices), self.assertRaises(ValueError):
                self.request(choices=choices)

    def test_http_error_does_not_echo_upstream_body(self):
        error = HTTPError("http://localhost", 401, "invalid", {}, io.BytesIO(b"private"))
        with patch("urllib.request.urlopen", side_effect=error), self.assertRaises(RuntimeError) as caught:
            call_openai_compatible({"project": "a", "summary": {}, "issues": []},
                                   "http://localhost", "model", "dummy")
        self.assertIn("401", str(caught.exception))
        self.assertNotIn("private", str(caught.exception))
