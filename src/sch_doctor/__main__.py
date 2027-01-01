"""`easyeda-sch-doctor` 统一命令行入口。"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

from sch_doctor.page_guard import require_single_page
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
        host_rules=args.approve_rule,
        static_only=args.static_only,
    )
    out = json.dumps(res, ensure_ascii=False, indent=2)
    _write_optional(args.out_json, out)
    print(out)
    return 2 if (res.get("fix_result") or {}).get("status") == "rolled_back" else 0


CASES = ("case1_555_breathing_led", "case2_lint_defects_board", "case3_boundary_fault_board")


def _repair_copy(src: Path, out: Path, rules: list[str] | None, route_flags: bool = False,
                 dense_labels: bool = False) -> int:
    from sch_doctor.visual_report import save_report
    entry = resolve_project_eprj3(src)
    require_single_page(entry)
    root = entry.parent
    out = out.resolve()
    if out.is_relative_to(root):
        raise ValueError("请指定工程外的新目录")
    out.mkdir(parents=True, exist_ok=False)
    project = out / "repaired" / entry.stem
    shutil.copytree(root, project, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    before = {}
    agent = run_agent_workflow(project, apply=True, host_rules=rules, capture_before=before,
                               route_flags=route_flags, dense_labels=dense_labels)
    fix = agent["fix_result"]
    if fix["status"] != "applied":
        raise ValueError(fix.get("reason", "无已批准的可修项"))
    after = audit_project(project, export_svg=True)
    report = save_report(out, root, before, after, agent, rules)
    print(report)
    return 0


def _verify_one(dst: Path, static: bool, rules_allowed: list[str] | None,
                source: Path | None = None, route_flags: bool = False,
                dense_labels: bool = False) -> dict[str, Any]:
    entry = resolve_project_eprj3(dst)
    capture = {} if source is not None else None
    agent = run_agent_workflow(entry, mode="host", apply=True, static_only=static,
                               host_rules=rules_allowed, capture_before=capture, route_flags=route_flags,
                               dense_labels=dense_labels)
    before = agent["audit_before"]
    fix = agent["fix_result"]
    if fix["status"] != ("dry_run" if static else "applied"):
        return {"case": dst.name, "passed": False, "fix_status": fix["status"],
                "reason": fix.get("reason", "未执行修复"), "netlist_gate": fix.get("netlist_gate")}
    if static:
        summary, issues = fix["after_static_summary"], fix["after_static_issues"]
        fmt = net = None
        drc_rules = []
    else:
        after = audit_project(entry, export_svg=True) if source else audit_project(entry)
        summary, issues = after["summary"], after["issues"]
        checks = fix["format_checks"]
        fmt = ([c["phase"] for c in checks] == ["before", "after"]
               and all(c["ok"] is True and c["summary"]["error"] == 0
                       for c in checks + after["format_validate"]))
        net = fix["netlist_gate"]["equivalent"]
        drc_rules = sorted(d["rule"] for d in after["dynamic_drc"])
    manual = sorted(i["code"] for i in issues if not i["auto_fixable"])
    rules = agent["decision"]["approved_rules"]
    routes = {a["target_id"] for fr in fix["file_results"] for a in fr["applied_actions"]
              if a["rule"] == "ROUTE_FLAG"}
    pending = {i["target_id"] for i in issues if i["code"] == "INVERTED_NET_FLAG"}
    passed = (before["auto_fixable_count"] > 0 and summary["auto_fixable_count"] == 0
              and "REDUNDANT_WIRE_NET" in rules and len(routes | pending) == 8
              and not routes.intersection(pending) and bool(routes) == route_flags)
    if dense_labels:
        reflowed = {a["target_id"] for fr in fix["file_results"] for a in fr["applied_actions"]
                    if a["rule"] == "DENSE_LABELS"}
        passed &= len(reflowed) >= 2 and not any(i["target_id"] in reflowed for i in issues)
        if route_flags:
            passed &= not pending and "FLAG_WIRE_OVERLAP" not in manual
    if dst.name == CASES[1]:
        passed &= {"NET_LABEL_OFF_GRID", "LABEL_PIN_OVERLAP"}.issubset(rules)
    boundary = dst.name == CASES[2]
    passed &= ("MISSING_FOOTPRINT_OR_DEVICE" in manual) == boundary
    if not static:
        passed &= fmt and net is True and summary["drc_errors"] == (2 if boundary else 0)
        if boundary:
            passed &= {"CHECKFLOATPIN", "MISSDEVICE", "MISSFOOTPRINT"}.issubset(drc_rules)
    extra = {}
    if source:
        from sch_doctor.visual_report import save_report
        report = save_report(dst.parent / "reports" / dst.name, source, capture, after, agent, rules_allowed)
        extra["report"] = report.as_posix()
    return {
        **extra,
        "net_count_before": None if static else fix["netlist_gate"]["net_count_before"],
        "net_count_after": None if static else fix["netlist_gate"]["net_count_after"],
        "format_checks": [{k: fc[k] for k in ("phase", "ok", "summary")} for fc in fix["format_checks"]],
        "actions": [a for fr in fix["file_results"] for a in fr["applied_actions"]],
        "review": [{k: i[k] for k in ("code", "designator_or_net", "location", "suggestion")}
                   for i in issues if not i["auto_fixable"]],
        "case": dst.name, "passed": passed, "fix_status": fix["status"], "approved_rules": rules,
        "before_issues": before["total_issues"], "before_auto": before["auto_fixable_count"],
        "before_manual": before["manual_only_count"], "before_drc": None if static else before["drc_total"],
        "after_auto": summary["auto_fixable_count"], "after_manual": summary["manual_only_count"],
        "after_drc": None if static else summary["drc_total"],
        "after_drc_errors": None if static else summary["drc_errors"],
        "manual_codes": manual, "after_drc_rules": drc_rules if not static else None,
        "netlist_equivalent": net, "format_ok": fmt,
    }


def _cmd_verify_cases(args: argparse.Namespace) -> int:
    if args.html and args.static_only:
        raise ValueError("--html 需要连接 EDA，请移除 --static-only")
    root = Path(args.cases_dir).resolve()
    work = Path(args.work_dir).resolve()
    if work.is_relative_to(root):
        raise ValueError("工作目录必须位于样例目录之外")
    work.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run-", dir=work))
    results = []
    for name in CASES:
        try:
            dst = run / name
            shutil.copytree(root / name, dst)
            results.append(_verify_one(dst, args.static_only, args.approve_rule,
                                       root / name if args.html else None, args.route_flags, args.dense_labels))
        except Exception as exc:
            results.append({"case": name, "passed": False, "reason": f"{type(exc).__name__}: {exc}"})
    report = {"static_only": args.static_only, "run_dir": run.as_posix(),
              "requested_rules": args.approve_rule, "route_flags": args.route_flags, "dense_labels": args.dense_labels,
              "passed": all(r["passed"] for r in results), "cases": results}
    json_str = json.dumps(report, ensure_ascii=False, indent=2)
    _write_optional(args.out_json, json_str)
    print(json_str)
    return 0 if report["passed"] else 2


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
    p_fix.add_argument("--static-only", action="store_true", help="离线预览，绝不提交修改")
    p_fix.add_argument("--dry-run", action="store_true", help="试运行，不修改磁盘文件")
    p_fix.add_argument("--out-json", help="输出修复结果 JSON 路径")
    p_fix.set_defaults(func=_cmd_fix)

    p_agent = sub.add_parser("agent", help="以 AI Agent 模式执行体检、决策与安全修复")
    p_agent.add_argument("eprj3_path", help="工程目录或 .eprj3 文件路径")
    p_agent.add_argument("--mode", choices=["host", "api"], default="host", help="host=宿主编排, api=OpenAI兼容接口")
    p_agent.add_argument("--provider-name", default="local-host", help="模型厂商标识")
    p_agent.add_argument("--model", default="host-agent", help="模型名称")
    p_agent.add_argument("--base-url", help="OpenAI 兼容 API Base URL")
    p_agent.add_argument("--api-key-env", default="OPENAI_API_KEY", help="读取 API Key 的环境变量名")
    p_agent.add_argument("--apply", action="store_true", help="按 Agent 决策执行安全自动修复")
    p_agent.add_argument("--static-only", action="store_true", help="离线预览，即使 --apply 也不提交")
    p_agent.add_argument("--out-json", help="输出运行日志 JSON 路径")
    p_agent.set_defaults(func=_cmd_agent)

    repair = sub.add_parser("repair", help="在新目录修复工程副本，并生成独立 HTML 对照报告")
    repair.add_argument("eprj3_path")
    repair.add_argument("--out", required=True, help="工程外尚不存在的输出目录")
    repair.set_defaults(func=lambda args: _repair_copy(Path(args.eprj3_path), Path(args.out),
                                                      args.approve_rule, args.route_flags, args.dense_labels))

    p_ver = sub.add_parser("verify-cases", help="在临时工作目录复现并验收全部内置测试案例")
    p_ver.add_argument("--cases-dir", default="examples", help="案例目录（默认 examples）")
    p_ver.add_argument("--work-dir", default="work/verify", help="临时验证目录（默认 work/verify）")
    p_ver.add_argument("--static-only", action="store_true", help="仅静态验证")
    p_ver.add_argument("--out-json", help="输出汇总 JSON 路径")
    p_ver.add_argument("--html", action="store_true", help="同步导出三份实机 HTML 报告")
    p_ver.set_defaults(func=_cmd_verify_cases)

    for command in (repair, p_ver):
        command.add_argument("--dense-labels", action="store_true", help="尝试将密集区域的长型号移至邻近空位并竖排")
        command.add_argument("--route-flags", action="store_true", help="仅在副本中尝试绕行倒置符号的末段引线")
    for command in (p_agent, p_ver, repair):
        command.add_argument("--approve-rule", action="append", help="宿主批准的规则，可重复指定")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        for key, suffix in (("out_json", ".json"), ("out_md", ".md")):
            name = getattr(args, key, None)
            if name:
                path = Path(name)
                if (path.suffix.lower() != suffix or path.is_symlink()
                        or (path.exists() and path.stat().st_nlink > 1)):
                    raise ValueError(f"报告必须使用独立的 {suffix} 文件")
        if getattr(args, "mode", None) == "api" and args.approve_rule is not None:
            raise ValueError("--approve-rule 仅供宿主模式使用")
        return int(args.func(args))
    except (ValueError, RuntimeError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
