"""`easyeda-sch-doctor` 统一命令行入口。"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from sch_doctor.run_agent import run_agent_workflow
from sch_doctor.sch_auditor import audit_project, render_markdown_report, resolve_project_eprj3
from sch_doctor.sch_fixer import fix_project_with_gate


def _write_optional(path_str: str | None, content: str) -> None:
    if not path_str:
        return
    p = Path(path_str)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")


def _cmd_audit(args: argparse.Namespace) -> int:
    report = audit_project(Path(args.eprj3_path), static_only=args.static_only)
    md = render_markdown_report(report)
    _write_optional(args.out_json, json.dumps(report, ensure_ascii=False, indent=2))
    _write_optional(args.out_md, md)
    print(md)
    return 0


def _cmd_fix(args: argparse.Namespace) -> int:
    res = fix_project_with_gate(
        Path(args.eprj3_path),
        static_only=args.static_only,
        dry_run=args.dry_run,
    )
    out = json.dumps(res, ensure_ascii=False, indent=2)
    _write_optional(args.out_json, out)
    print(out)
    return 0 if res.get("status") != "rolled_back" else 2


def _cmd_agent(args: argparse.Namespace) -> int:
    res = run_agent_workflow(
        Path(args.eprj3_path),
        mode=args.mode,
        provider_name=args.provider_name,
        model=args.model,
        base_url=args.base_url or "",
        api_key_env=args.api_key_env,
        apply=args.apply,
        static_only=args.static_only,
    )
    out = json.dumps(res, ensure_ascii=False, indent=2)
    _write_optional(args.out_json, out)
    print(out)
    return 0


def _cmd_verify_cases(args: argparse.Namespace) -> int:
    cases_dir = Path(args.cases_dir).resolve()
    work_dir = Path(args.work_dir).resolve()
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    case_dirs = sorted(d for d in cases_dir.iterdir() if d.is_dir())
    if not case_dirs:
        print(f"未在 {cases_dir} 下找到测试案例目录。", file=sys.stderr)
        return 1

    results: list[dict[str, Any]] = []
    for cdir in case_dirs:
        dst_dir = work_dir / cdir.name
        shutil.copytree(cdir, dst_dir)
        eprj3 = resolve_project_eprj3(dst_dir)
        agent_res = run_agent_workflow(
            eprj3,
            mode="host",
            provider_name="google-antigravity",
            model="host-agent",
            apply=True,
            static_only=args.static_only,
        )
        after_audit = audit_project(eprj3, static_only=args.static_only)
        fix_res = agent_res.get("fix_result") or {}
        gate = fix_res.get("netlist_gate")
        results.append({
            "case": cdir.name,
            "before_issues": agent_res["audit_before"]["total_issues"],
            "before_auto": agent_res["audit_before"]["auto_fixable_count"],
            "before_manual": agent_res["audit_before"]["manual_only_count"],
            "before_drc": agent_res["audit_before"]["drc_total"],
            "fix_status": fix_res.get("status"),
            "approved_rules": agent_res["decision"]["approved_rules"],
            "after_auto": after_audit["summary"]["auto_fixable_count"],
            "after_manual": after_audit["summary"]["manual_only_count"],
            "after_drc": after_audit["summary"]["drc_total"],
            "after_drc_errors": after_audit["summary"]["drc_errors"],
            "netlist_equivalent": None if gate is None else gate.get("equivalent"),
            "format_ok": all(fc.get("ok") is True for fc in (fix_res.get("format_checks") or []))
            if fix_res.get("format_checks")
            else None,
        })

    report = {"static_only": args.static_only, "cases": results}
    json_str = json.dumps(report, ensure_ascii=False, indent=2)
    _write_optional(args.out_json, json_str)
    print(json_str)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sch_doctor",
        description="嘉立创 EDA 原理图规范体检与安全自愈 Agent CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_audit = sub.add_parser("audit", help="对 .eprj3 工程执行原理图规范体检")
    p_audit.add_argument("eprj3_path", help="工程目录或 .eprj3 文件路径")
    p_audit.add_argument("--static-only", action="store_true", help="仅运行静态 .esch2 检查（不调用 EDA 客户端）")
    p_audit.add_argument("--out-json", help="输出结构化 JSON 报告路径")
    p_audit.add_argument("--out-md", help="输出 Markdown 报告路径")
    p_audit.set_defaults(func=_cmd_audit)

    p_fix = sub.add_parser("fix", help="在网表等价门禁保护下自动修复可安全处理的问题")
    p_fix.add_argument("eprj3_path", help="工程目录或 .eprj3 文件路径")
    p_fix.add_argument("--static-only", action="store_true", help="仅静态修复（跳过 CLI 网表门禁）")
    p_fix.add_argument("--dry-run", action="store_true", help="试运行，不修改磁盘文件")
    p_fix.add_argument("--out-json", help="输出修复结果 JSON 路径")
    p_fix.set_defaults(func=_cmd_fix)

    p_agent = sub.add_parser("agent", help="以 AI Agent 模式执行体检、决策与安全修复")
    p_agent.add_argument("eprj3_path", help="工程目录或 .eprj3 文件路径")
    p_agent.add_argument("--mode", choices=["host", "api"], default="host", help="host=宿主编排, api=OpenAI兼容接口")
    p_agent.add_argument("--provider-name", default="google-antigravity", help="模型厂商标识")
    p_agent.add_argument("--model", default="host-agent", help="模型名称")
    p_agent.add_argument("--base-url", help="OpenAI 兼容 API Base URL")
    p_agent.add_argument("--api-key-env", default="OPENAI_API_KEY", help="读取 API Key 的环境变量名")
    p_agent.add_argument("--apply", action="store_true", help="按 Agent 决策执行安全自动修复")
    p_agent.add_argument("--static-only", action="store_true", help="仅静态模式")
    p_agent.add_argument("--out-json", help="输出运行日志 JSON 路径")
    p_agent.set_defaults(func=_cmd_agent)

    p_ver = sub.add_parser("verify-cases", help="在临时工作目录复现并验收全部内置测试案例")
    p_ver.add_argument("--cases-dir", default="examples", help="案例目录（默认 examples）")
    p_ver.add_argument("--work-dir", default="work/verify", help="临时验证目录（默认 work/verify）")
    p_ver.add_argument("--static-only", action="store_true", help="仅静态验证")
    p_ver.add_argument("--out-json", help="输出汇总 JSON 路径")
    p_ver.set_defaults(func=_cmd_verify_cases)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
