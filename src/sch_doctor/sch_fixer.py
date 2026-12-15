"""带网表等价门禁与自动回滚机制的嘉立创 EDA 原理图安全修复引擎。"""

from __future__ import annotations

import math
import shutil
from pathlib import Path
from typing import Any

from sch_doctor.cli_bridge import EdaCliBridge, staged_project_context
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
}


def _snap_to_grid(val: Any, step: float = 5.0) -> int | float:
    num = float(val)
    snapped = round(num / step) * step
    if abs(snapped - round(snapped)) < 1e-6:
        return int(round(snapped))
    return snapped


def _best_label_position(wire: dict[str, Any], cur_x: Any, cur_y: Any) -> tuple[int | float, int | float]:
    """为导线 `NET` 标签计算对齐网格且尽量避开端点的安全位置。"""
    lines = wire.get("lines") or []
    if not lines:
        return (_snap_to_grid(cur_x), _snap_to_grid(cur_y))

    # 优先选择最长线段的中点（并向 5 网格对齐）
    longest = max(
        lines,
        key=lambda ln: math.hypot(
            float(ln["endX"]) - float(ln["startX"]),
            float(ln["endY"]) - float(ln["startY"]),
        ),
    )
    sx, sy = float(longest["startX"]), float(longest["startY"])
    ex, ey = float(longest["endX"]), float(longest["endY"])
    seg_len = math.hypot(ex - sx, ey - sy)
    if seg_len >= 20.0:
        return (_snap_to_grid((sx + ex) / 2.0), _snap_to_grid((sy + ey) / 2.0))
    return (_snap_to_grid(cur_x), _snap_to_grid(cur_y))


def fix_esch2_static(
    esch2_path: Path,
    rules: set[str] | list[str] | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """对单个 `.esch2` 文件执行电气等价的安全修复，并保留需人工处理的问题清单。"""
    enabled_rules = set(rules) if rules is not None else set(DEFAULT_AUTO_RULES)
    issues = audit_esch2_static(esch2_path)
    doc = Esch2Document.load(esch2_path)
    wires_by_id = {w["id"]: w for w in doc.get_wires()}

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
            if issue["code"] == "REDUNDANT_WIRE_NET":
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
            elif strategy == "rotate_away_from_wire":
                target_rot = int(meta.get("target_rotation", 180)) % 360
                if not dry_run:
                    doc.update_record_payload(fid, lambda p, r=target_rot: {**p, "rotation": r})
                fixed_inverted_flags += 1
                applied_actions.append({
                    "rule": issue["code"],
                    "target_id": fid,
                    "detail": f"将压线网络符号 {issue['designator_or_net']} 旋转至 {target_rot}° 以消除重叠",
                })

    # 3. 网格对齐与避让遮挡（跳过已被标记删除的冗余属性）
    label_targets: dict[str, dict[str, Any]] = {}
    for issue in issues:
        if issue["code"] in {"NET_LABEL_OFF_GRID", "LABEL_PIN_OVERLAP"} and issue["code"] in enabled_rules:
            aid = str(issue["target_id"])
            if aid not in remove_attr_ids:
                label_targets[aid] = issue

    for aid, issue in label_targets.items():
        wid = str((issue.get("meta") or {}).get("wire_id") or "")
        wire = wires_by_id.get(wid, {})
        loc = issue.get("location") or {}
        new_x, new_y = _best_label_position(wire, loc.get("x", 0), loc.get("y", 0))
        if new_x != loc.get("x") or new_y != loc.get("y"):
            if not dry_run:
                doc.update_record_payload(aid, lambda p, nx=new_x, ny=new_y: {**p, "x": nx, "y": ny})
            aligned_net_labels += 1
            applied_actions.append({
                "rule": issue["code"],
                "target_id": aid,
                "detail": f"将标签 {issue['designator_or_net']} 调整至 ({new_x}, {new_y})",
            })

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


def _apply_nc_pins_via_cli(
    bridge: EdaCliBridge,
    eprj3_path: Path,
    nc_targets: list[dict[str, str]],
) -> int:
    """在安全白名单确认后，通过官方 Source API 标记未连接引脚 NC。"""
    if not nc_targets:
        return 0
    with staged_project_context(eprj3_path, bridge=bridge) as target_eprj3:
        sid = bridge.open_project(target_eprj3, headless=False)
        try:
            targets_json = __import__("json").dumps(nc_targets, ensure_ascii=False)
            js = f"""
            for (let i = 0; i < 60; i++) {{
              const st = await eda.dmt_Project.getReadyState();
              if (st === 'ready') break;
              await new Promise(r => eda.sys_Timer.setTimeoutTimer('wait-' + i + '-' + Math.random(), 500, r));
            }}
            const ready = await eda.dmt_Project.waitForReady(undefined, 60000);
            if (!ready) throw new Error('waitForReady failed');
            const info = await eda.dmt_Project.getCurrentProjectInfo();
            const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
            const schematics = await eda.dmt_Schematic.getAllSchematicsInfo();
            const projectId = info.uuid;
            const schematicName = schematics[0].name;
            const pageName = pages[0].name;
            const targets = {targets_json};
            let doneCount = 0;
            for (const t of targets) {{
              const r = await eda.sch_SourcePin.setNoConnect({{
                projectId, schematicName, pageName,
                primitiveId: t.primitiveId,
                pinId: t.pinId,
                noConnect: true
              }});
              if (!r.ok) throw new Error('setNoConnect failed: ' + r.error.message);
              doneCount++;
            }}
            await eda.sch_SourceDocument.waitForPersistReady({{ projectId, timeoutMs: 30000 }});
            return {{ doneCount }};
            """
            res = bridge.invoke_js(sid, js, timeout_ms=60000)
            done_count = int((res.get("value") or {}).get("doneCount", 0))
        finally:
            bridge.close_session(sid, destroy=True)

        # 若为暂存目录，将修改后的 sch 目录同步回原工程目录
        if target_eprj3.resolve() != eprj3_path.resolve():
            src_sch = target_eprj3.parent / "sch"
            dst_sch = eprj3_path.parent / "sch"
            if src_sch.exists():
                shutil.copytree(src_sch, dst_sch, dirs_exist_ok=True)
        return done_count


def fix_project_with_gate(
    eprj3_path: Path,
    bridge: EdaCliBridge | None = None,
    rules: set[str] | list[str] | None = None,
    nc_targets: list[dict[str, str]] | None = None,
    static_only: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """在网表等价门禁与自动回滚保护下修复整个 `.eprj3` 工程。"""
    eprj3 = resolve_project_eprj3(eprj3_path)
    esch2_files = find_esch2_files(eprj3)
    backups = {f: f.read_bytes() for f in esch2_files}

    def _restore_backups() -> None:
        for path, raw in backups.items():
            path.write_bytes(raw)

    cli = None if static_only else (bridge or EdaCliBridge())
    before_diag: dict[str, Any] = {}
    before_netlist = ""
    before_drc_count = 0

    if cli is not None:
        before_diag = _cli_collect_sch_diagnostics(cli, eprj3)
        before_netlist = before_diag.get("netlistProtel", "") or ""
        before_drc_count = sum(len(pg.get("drc") or []) for pg in before_diag.get("pages", []))

    file_results: list[dict[str, Any]] = []
    for f in esch2_files:
        file_results.append(fix_esch2_static(f, rules=rules, dry_run=dry_run))

    nc_applied = 0
    if cli is not None and not dry_run and nc_targets:
        nc_applied = _apply_nc_pins_via_cli(cli, eprj3, nc_targets)

    # 格式与网表门禁
    format_checks: list[dict[str, Any]] = []
    netlist_gate: dict[str, Any] | None = None
    after_drc_count = before_drc_count
    after_drc_details: list[dict[str, Any]] = []

    if cli is not None and not dry_run:
        for f in esch2_files:
            fv = cli.format_validate(f)
            fval = fv.get("value") or {}
            summary = fval.get("summary") or {}
            format_checks.append({"file": f.as_posix(), "ok": fval.get("ok"), "summary": summary})
            if int(summary.get("error", 0)) > 0 or fval.get("ok") is False:
                _restore_backups()
                return {
                    "status": "rolled_back",
                    "reason": f"format_validate 失败: {f.name}",
                    "format_checks": format_checks,
                    "netlist_gate": None,
                    "file_results": file_results,
                }

        after_diag = _cli_collect_sch_diagnostics(cli, eprj3)
        after_netlist = after_diag.get("netlistProtel", "") or ""
        after_drc_count = sum(len(pg.get("drc") or []) for pg in after_diag.get("pages", []))
        after_drc_details = after_diag.get("pages", [])

        netlist_gate = compare_netlists(before_netlist, after_netlist)
        if not netlist_gate["equivalent"]:
            _restore_backups()
            return {
                "status": "rolled_back",
                "reason": "修复后网表与原网表不等价，已自动恢复备份文件。",
                "format_checks": format_checks,
                "netlist_gate": netlist_gate,
                "file_results": file_results,
            }

    after_audit = audit_project(eprj3, bridge=cli, static_only=True)
    return {
        "status": "dry_run" if dry_run else "applied",
        "project": eprj3.as_posix(),
        "before_drc_count": before_drc_count,
        "after_drc_count": after_drc_count,
        "after_drc_pages": after_drc_details,
        "nc_applied": nc_applied,
        "format_checks": format_checks,
        "netlist_gate": netlist_gate,
        "file_results": file_results,
        "after_static_summary": after_audit["summary"],
        "remaining_manual_issues": [
            issue for fr in file_results for issue in fr["skipped_manual_issues"]
        ],
    }
