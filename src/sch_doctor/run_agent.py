"""AI Agent 决策编排器（支持宿主 Agent 模式与 OpenAI 兼容多模型 API 模式）。"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from sch_doctor.cli_bridge import EdaCliBridge
from sch_doctor.page_guard import require_single_page
from sch_doctor.sch_auditor import audit_project, render_markdown_report, resolve_project_eprj3
from sch_doctor.sch_fixer import DEFAULT_AUTO_RULES, fix_project_with_gate

SYSTEM_PROMPT = """你是嘉立创 EDA 原理图规范体检与安全修复专家 Agent。
你将收到一份结构化的原理图体检 JSON 摘要，包含可自动修复项(auto_fixable=true)和不可盲修的人工项(auto_fixable=false)。
请你严格返回如下 JSON 格式的决策方案（不要输出 Markdown 代码块之外的多余文字）：
{
  "approved_rules": ["REDUNDANT_WIRE_NET", "INVERTED_NET_FLAG", "FLAG_WIRE_OVERLAP", "NET_LABEL_OFF_GRID", "LABEL_PIN_OVERLAP", "COMPONENT_TEXT_OVERLAP"],
  "reject_manual_notes": [
    {"code": "...", "target": "...", "advice": "给工程师的具体排查建议"}
  ],
  "summary": "一句话总结本次诊断结论"
}
规则约束：
1. 只能从 ["REDUNDANT_WIRE_NET", "INVERTED_NET_FLAG", "FLAG_WIRE_OVERLAP", "NET_LABEL_OFF_GRID", "LABEL_PIN_OVERLAP", "COMPONENT_TEXT_OVERLAP"] 中选择本次体检确实存在且可安全自动修复的规则放入 approved_rules。
2. 所有 auto_fixable=false 的问题（如 MISSING_FOOTPRINT_OR_DEVICE、SINGLE_PIN_NET_OR_DANGLING）严禁盲修，必须在 reject_manual_notes 中给出清晰的人工处理建议。
"""


def _extract_json_from_llm(content: str) -> dict[str, Any]:
    text = (content or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        text = text[start : end + 1]
    return json.loads(text)


def call_openai_compatible(
    audit_report: dict[str, Any],
    base_url: str,
    model: str,
    api_key: str,
    timeout: int = 60,
) -> dict[str, Any]:
    """使用标准库 urllib 调用 OpenAI Chat Completions 兼容接口获取修复决策。"""
    endpoint = base_url.rstrip("/") + "/chat/completions"
    compact_payload = {
        "project": Path(audit_report["project"]).name,
        "summary": audit_report["summary"],
        "issues": [
            {
                "code": i["code"],
                "severity": i["severity"],
                "auto_fixable": i["auto_fixable"],
                "target": i["designator_or_net"],
                "message": i["message"],
            }
            for i in audit_report["issues"]
        ],
    }
    body = json.dumps({
        "model": model,
        "temperature": 0.1,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(compact_payload, ensure_ascii=False, indent=2)},
        ],
    }, ensure_ascii=False).encode("utf-8")

    req = urllib.request.Request(
        endpoint,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = resp.status
            resp_data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # A gateway may echo the request or credentials in its error body.
        exc.close()
        raise RuntimeError(f"模型 API 请求失败 (HTTP {exc.code})") from exc

    try:
        choice = resp_data["choices"][0]
        content = choice["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("兼容 API 未返回有效的消息") from exc
    if not isinstance(content, str) or choice.get("finish_reason") not in (None, "stop"):
        raise ValueError("兼容 API 未正常完成文本回答，不执行修改")
    decision = _extract_json_from_llm(content)
    return {
        "transport": {"http_status": status, "response_id": resp_data.get("id"),
                      "response_model": resp_data.get("model"), "finish_reason": choice.get("finish_reason")},
        "raw_response": content,
        "decision": decision,
        "usage": resp_data.get("usage"),
    }


def _host_agent_decision(audit_report: dict[str, Any]) -> dict[str, Any]:
    """宿主 Agent 模式下的确定性策略规划，保持与外部大模型相同的决策结构。"""
    present_auto = sorted({
        i["code"]
        for i in audit_report["issues"]
        if i.get("auto_fixable") and i["code"] in DEFAULT_AUTO_RULES
    })
    manual_notes = [
        {
            "code": i["code"],
            "target": i["designator_or_net"],
            "advice": i["suggestion"],
        }
        for i in audit_report["issues"]
        if not i.get("auto_fixable")
    ]
    return {
        "approved_rules": present_auto,
        "reject_manual_notes": manual_notes,
        "summary": (
            f"检出 {audit_report['summary']['total_issues']} 项问题："
            f"批准 {len(present_auto)} 类安全自动修复，拒绝盲修 {len(manual_notes)} 项需人工确认。"
        ),
    }


def run_agent_workflow(
    eprj3_path: Path,
    mode: str = "host",
    provider_name: str = "local-host",
    model: str = "host-agent",
    base_url: str = "",
    api_key_env: str = "OPENAI_API_KEY",
    apply: bool = False,
    static_only: bool = False,
    bridge: EdaCliBridge | None = None,
    host_rules: list[str] | None = None,
    capture_before: dict[str, Any] | None = None,
    route_flags: bool = False,
    dense_labels: bool = False,
) -> dict[str, Any]:
    """执行完整 AI Agent 体检、决策与（可选）网表门禁安全修复工作流。"""
    if apply:
        require_single_page(resolve_project_eprj3(eprj3_path))
    if capture_before is not None:
        if static_only:
            raise ValueError("真实图纸对比需要连接 EDA")
        audit_report = audit_project(eprj3_path, bridge=bridge, export_svg=True)
        capture_before.update(audit_report)
    else:
        audit_report = audit_project(eprj3_path, bridge=bridge, static_only=static_only)

    llm_meta: dict[str, Any] = {}
    if mode == "api":
        api_key = os.environ.get(api_key_env, "").strip()
        if not api_key:
            raise RuntimeError(f"环境变量 {api_key_env} 未设置，无法调用模型 API。")
        if not base_url or not model:
            raise RuntimeError("mode=api 时必须提供 --base-url 和 --model。")
        llm_call = call_openai_compatible(audit_report, base_url=base_url, model=model, api_key=api_key)
        decision = llm_call["decision"]
        llm_meta = {k: llm_call.get(k) for k in ("transport", "usage", "raw_response")}
    elif mode == "host":
        decision = _host_agent_decision(audit_report)
        if host_rules is not None:
            decision["approved_rules"] = host_rules
    else:
        raise ValueError(f"不支持的运行模式: {mode}")

    local = _host_agent_decision(audit_report)
    requested = decision.get("approved_rules") if isinstance(decision, dict) else None
    if not isinstance(requested, list) or not all(isinstance(r, str) for r in requested):
        raise ValueError("Agent 必须返回 approved_rules 字符串列表")
    approved_rules = sorted(set(requested).intersection(local["approved_rules"]))

    if (dense_labels and mode == "host"
            and (host_rules is None or "COMPONENT_TEXT_OVERLAP" in host_rules)
            and any(i["code"] == "COMPONENT_TEXT_OVERLAP" and not i["auto_fixable"]
                    for i in audit_report["issues"])):
        approved_rules = sorted(set(approved_rules) | {"COMPONENT_TEXT_OVERLAP", "DENSE_LABELS"})

    if route_flags and mode == "host" and any(
        i["code"] == "INVERTED_NET_FLAG" and not i["auto_fixable"] for i in audit_report["issues"]
    ):
        approved_rules.append("ROUTE_FLAG")
    if mode == "host":
        decision["summary"] = (f"批准 {len(approved_rules)} 类规则，"
                               f"初检有 {len(local['reject_manual_notes'])} 项需复核。")
    fix_result: dict[str, Any] | None = None
    if apply:
        if approved_rules:
            fix_result = fix_project_with_gate(
                eprj3_path,
                bridge=bridge,
                rules=approved_rules,
                static_only=static_only,
                dry_run=False,
            )
        else:
            fix_result = {
                "status": "skipped_no_safe_actions",
                "project": audit_report["project"],
                "before_drc_count": audit_report["summary"]["drc_total"],
                "after_drc_count": audit_report["summary"]["drc_total"],
                "netlist_gate": None,
                "remaining_manual_issues": [
                    i for i in audit_report["issues"] if not i.get("auto_fixable")
                ],
            }

    summary = decision.get("summary", "")
    if mode == "api":
        # The model has no access to the execution outcome.
        status = fix_result["status"] if fix_result else "只读"
        outcome = "已通过修复门禁" if status == "applied" else "未写入"
        summary = (f"本地筛选后保留 {len(approved_rules)} 类规则，初检有 "
                   f"{len(local['reject_manual_notes'])} 项需复核。{status}，{outcome}。")
    return {
        "mode": mode,
        "provider_name": provider_name,
        "model": model,
        "project": audit_report["project"],
        "audit_before": audit_report["summary"],
        "audit_markdown": render_markdown_report(audit_report),
        "decision": {
            "approved_rules": approved_rules,
            "reject_manual_notes": local["reject_manual_notes"],
            "model_notes": decision.get("reject_manual_notes") if mode == "api" else [],
            "summary": summary,
            **({"model_summary": decision.get("summary", "")} if mode == "api" else {}),
        },
        "fix_result": fix_result,
        "llm_meta": llm_meta,
    }
