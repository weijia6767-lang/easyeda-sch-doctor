"""带网表等价门禁与自动回滚机制的嘉立创 EDA 原理图安全修复引擎。"""

from __future__ import annotations

from collections import Counter
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from sch_doctor.cli_bridge import EdaCliBridge
from sch_doctor.esch2_parser import Esch2Document
from sch_doctor.netlist_gate import compare_netlists
from sch_doctor.sch_auditor import (
    _cli_collect_sch_diagnostics,
    audit_esch2_static,
    audit_project,
    find_esch2_files,
    resolve_project_eprj3,
)

DEFAULT_AUTO_RULES = {
    "REDUNDANT_WIRE_NET",
    "INVERTED_NET_FLAG",
    "FLAG_WIRE_OVERLAP",
    "NET_LABEL_OFF_GRID",
    "LABEL_PIN_OVERLAP",
    "COMPONENT_TEXT_OVERLAP",
}


def fix_esch2_static(
    esch2_path: Path,
    rules: set[str] | list[str] | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """对单个 `.esch2` 文件执行电气等价的安全修复，并保留需人工处理的问题清单。"""
    enabled_rules = set(rules) if rules is not None else set(DEFAULT_AUTO_RULES)
    issues = audit_esch2_static(esch2_path)
    doc = Esch2Document.load(esch2_path)

    ids = [r.record_id for r in doc._sch_page_records() if r.record_id]
    if not ids or len(ids) != len(set(ids)):
        raise ValueError("缺少图页记录或图页 ID 重复")
    remove_attr_ids: set[str] = set()
    applied_actions: list[dict[str, Any]] = []
    skipped_manual_issues: list[dict[str, Any]] = []

    removed_redundant_nets = 0
    fixed_inverted_flags = 0
    aligned_net_labels = 0

    # 先归类不可自动修复项，绝不盲修
    for issue in issues:
        if not issue.get("auto_fixable"):
            skipped_manual_issues.append(issue)

    # 1. 移除冗余导线 NET 属性
    if "REDUNDANT_WIRE_NET" in enabled_rules:
        for issue in issues:
            if issue["code"] == "REDUNDANT_WIRE_NET" and issue["auto_fixable"]:
                attr_id = str(issue["target_id"])
                if attr_id not in remove_attr_ids:
                    remove_attr_ids.add(attr_id)
                    removed_redundant_nets += 1
                    applied_actions.append({
                        "rule": "REDUNDANT_WIRE_NET",
                        "target_id": attr_id,
                        "detail": f"删除冗余导线网络属性 NET={issue['designator_or_net']}",
                    })

    if remove_attr_ids and not dry_run:
        doc.remove_records_by_ids(remove_attr_ids)

    # 2. 安全处理倒置与压线网络符号（避免盲目旋转造成符号压线重叠）
    flag_rules = {"INVERTED_NET_FLAG", "FLAG_WIRE_OVERLAP"} & enabled_rules
    if flag_rules:
        seen_flags: set[str] = set()
        for issue in issues:
            if issue["code"] not in flag_rules or not issue.get("auto_fixable"):
                continue
            fid = str(issue["target_id"])
            if fid in seen_flags:
                continue
            seen_flags.add(fid)

            meta = issue.get("meta") or {}
            strategy = meta.get("fix_strategy") or "rotate_only"

            if strategy == "rotate_only":
                if not dry_run:
                    doc.update_record_payload(fid, lambda p: {**p, "rotation": 0})
                fixed_inverted_flags += 1
                applied_actions.append({
                    "rule": issue["code"],
                    "target_id": fid,
                    "detail": f"将网络符号 {issue['designator_or_net']} 旋转扶正为 0°（无压线碰撞）",
                })
            elif strategy == "flip_stub_and_rotate":
                fp = meta.get("flip_plan") or {}
                line_id = str(fp.get("line_id") or "")
                old_x = float(fp.get("old_x", 0))
                old_y = float(fp.get("old_y", 0))
                new_y = fp.get("new_y")
                if line_id and new_y is not None:
                    if not dry_run:
                        def _update_line_end(
                            lp: dict[str, Any], ox: float = old_x, oy: float = old_y, ny: Any = new_y
                        ) -> dict[str, Any]:
                            np = dict(lp)
                            if abs(float(np.get("startX", 0)) - ox) < 1e-3 and abs(float(np.get("startY", 0)) - oy) < 1e-3:
                                np["startY"] = ny
                            elif abs(float(np.get("endX", 0)) - ox) < 1e-3 and abs(float(np.get("endY", 0)) - oy) < 1e-3:
                                np["endY"] = ny
                            return np

                        doc.update_record_payload(line_id, _update_line_end)
                        doc.update_record_payload(fid, lambda p, ny=new_y: {**p, "y": ny, "rotation": 0})
                    fixed_inverted_flags += 1
                    applied_actions.append({
                        "rule": issue["code"],
                        "target_id": fid,
                        "detail": f"镜像引线至 y={new_y} 并将 {issue['designator_or_net']} 扶正为 0°",
                    })
    # 只使用审计中已通过几何检查的候选，不对受阻标签兜底取中点。
    moved = set()
    for issue in issues:
        aid = issue["target_id"]
        pos = issue.get("meta", {}).get("suggested_pos")
        if (not pos or not issue["auto_fixable"] or issue["code"] not in enabled_rules
                or aid in moved or aid in remove_attr_ids):
            continue
        if not dry_run:
            doc.update_record_payload(aid, lambda payload: {**payload, **pos})
        moved.add(aid)
        if issue["code"] != "COMPONENT_TEXT_OVERLAP":
            aligned_net_labels += 1
        applied_actions.append({"rule": issue["code"], "target_id": aid,
                                "detail": issue["suggestion"]})

    if not dry_run and applied_actions:
        doc.dump(esch2_path)

    return {
        "file": esch2_path.as_posix(),
        "dry_run": dry_run,
        "removed_redundant_nets": removed_redundant_nets,
        "fixed_inverted_flags": fixed_inverted_flags,
        "aligned_net_labels": aligned_net_labels,
        "applied_actions": applied_actions,
        "skipped_manual_issues": skipped_manual_issues,
    }


def _replace_page(path: Path, original: bytes, candidate: bytes) -> None:
    """同目录原子替换。遇到其他编辑者的修改时保留磁盘版本。"""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        tmp_path.write_bytes(candidate)
        shutil.copymode(path, tmp_path)
        if path.read_bytes() != original:
            raise ValueError("验收期间原图发生变化，已取消写入")
        os.replace(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)


def fix_project_with_gate(
    eprj3_path: Path,
    bridge: EdaCliBridge | None = None,
    rules: set[str] | list[str] | None = None,
    nc_targets: list[dict[str, str]] | None = None,
    static_only: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """在隔离副本上生成候选。只提交通过双重检查的单页修改。"""
    eprj3 = resolve_project_eprj3(eprj3_path)
    preview = dry_run or static_only
    checks = []
    result = {"status": "rolled_back", "project": eprj3.as_posix(), "format_checks": checks,
              "file_results": [], "netlist_gate": None, "nc_applied": 0}
    try:
        pages = find_esch2_files(eprj3)
        if len(pages) != 1 or len(list(eprj3.parent.glob("*.eprj3"))) != 1:
            raise ValueError("自动修复仅支持一个工程入口、一个图页，多页请使用 audit")
        if nc_targets:
            raise ValueError("禁止自动添加 NC，请人工确认断线")
        page = pages[0]
        original = page.read_bytes()
        if any(p.is_symlink() or p.resolve() != p.absolute() for p in eprj3.parent.rglob("*")):
            raise ValueError("不自动修复包含目录链接或文件链接的工程")
        with tempfile.TemporaryDirectory(prefix="sch_doctor_") as temp:
            dest = Path(temp) / eprj3.stem
            if dest.is_relative_to(eprj3.parent):
                raise ValueError("临时目录不能在工程内")
            shutil.copytree(eprj3.parent, dest, ignore=shutil.ignore_patterns(".git", "__pycache__"))
            project = dest / eprj3.name
            candidate = dest / page.relative_to(eprj3.parent)
            if candidate.read_bytes() != original:
                raise ValueError("原图在复制期间发生变化")

            def diagnose(phase: str) -> str:
                response = cli.format_validate(candidate)
                value = response.get("value") or {}
                summary = value.get("summary") or {}
                ok = (response.get("ok") is True and value.get("ok") is True
                      and type(summary.get("error")) is int and summary["error"] == 0)
                checks.append({"file": page.as_posix(), "phase": phase, "ok": ok, "summary": summary})
                if not ok:
                    raise ValueError(f"{phase} format validate 失败或缺少有效结果")
                diag = _cli_collect_sch_diagnostics(cli, project)
                diagnostics = diag.get("pages") or []
                result[phase + "_drc_count"] = sum(len(pg.get("drc") or []) for pg in diagnostics)
                result[phase + "_drc_pages"] = diagnostics
                return diag.get("netlistProtel", "")

            if not static_only:
                cli = bridge or EdaCliBridge()
                before = diagnose("before")
                baseline = compare_netlists(before, before)
                if not baseline["equivalent"]:
                    result["netlist_gate"] = baseline
                    raise ValueError("修复前未取得有效网表")
            file_result = fix_esch2_static(candidate, rules=rules)
            file_result.update(file=page.as_posix(), dry_run=preview)
            for issue in file_result["skipped_manual_issues"]:
                issue["file"] = page.as_posix()
            result["file_results"].append(file_result)
            data = candidate.read_bytes()
            if not preview:
                after = diagnose("after")
                gate = compare_netlists(before, after)
                result["netlist_gate"] = gate
                if not gate["equivalent"]:
                    raise ValueError("Protel2 网表无效、器件属性变化或电气不等价")
                for phase in ("before", "after"):
                    diagnostics = result[phase + "_drc_pages"]
                    if len(diagnostics) != 1 or not isinstance(diagnostics[0].get("drc"), list):
                        raise ValueError("图页诊断数据不完整")
                def errors(phase):
                    return Counter((d["rule"], d["type"]) for d in result[phase + "_drc_pages"][0]["drc"]
                                   if d["type"] in {"error", "fatalError"})

                if errors("after") - errors("before"):
                    raise ValueError("修复后新增 DRC 错误")
                if candidate.read_bytes() != data:
                    raise ValueError("验证期间候选图页发生变化")
            audit = audit_project(project, static_only=True)
            for issue in audit["issues"]:
                issue["file"] = page.as_posix()
            result["after_static_summary"] = audit["summary"]
            result["after_static_issues"] = audit["issues"]
            result["remaining_manual_issues"] = [i for i in audit["issues"] if not i["auto_fixable"]]
        if not preview and data != original:
            _replace_page(page, original, data)
        result["status"] = "dry_run" if preview else "applied"
    except Exception as exc:
        result["reason"] = f"{type(exc).__name__}: {exc}"
    return result
