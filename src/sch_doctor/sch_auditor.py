"""嘉立创 EDA 原理图规范体检器（静态 `.esch2` 审计 + CLI DRC/网表融合分析）。"""

from __future__ import annotations

import json
import math
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

from sch_doctor.cli_bridge import EdaCliBridge, staged_project_context
from sch_doctor.esch2_parser import Esch2Document
from sch_doctor.netlist_gate import parse_protel2_netlist


def resolve_project_eprj3(path_like: Path) -> Path:
    """将工程目录或 `.eprj3` 文件路径规范化为 `.eprj3` 入口路径。"""
    p = Path(path_like).resolve()
    if p.is_file() and p.suffix.lower() == ".eprj3":
        return p
    if p.is_dir():
        candidates = sorted(p.glob("*.eprj3"))
        if candidates:
            return candidates[0]
    raise FileNotFoundError(f"未找到 `.eprj3` 工程文件: {path_like}")


def find_esch2_files(eprj3_path: Path) -> list[Path]:
    """查找工程目录下全部 `.esch2` 原理图图页文件。"""
    root = eprj3_path.parent if eprj3_path.is_file() else eprj3_path
    return sorted((root / "sch").rglob("*.esch2"))


def _coord_key(x: Any, y: Any) -> tuple[float, float] | None:
    if x is None or y is None:
        return None
    return (round(float(x), 3), round(float(y), 3))


def _is_on_grid(val: Any, step: float = 5.0) -> bool:
    if val is None:
        return True
    v = float(val)
    return abs(v - round(v / step) * step) < 1e-4


def _wire_connected_flags(
    wires: list[dict[str, Any]], flags: list[dict[str, Any]]
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, int]]:
    """通过导线端点与网络符号锚点邻接关系，推断每组 `WIRE` 所连接的网络符号及其连通分量 ID。"""
    point_to_wires: dict[tuple[float, float], list[str]] = defaultdict(list)
    wire_points: dict[str, set[tuple[float, float]]] = defaultdict(set)

    for w in wires:
        wid = w["id"]
        for ln in w["lines"]:
            for px, py in ((ln["startX"], ln["startY"]), (ln["endX"], ln["endY"])):
                k = _coord_key(px, py)
                if k is not None:
                    point_to_wires[k].append(wid)
                    wire_points[wid].add(k)

    flag_at_point: dict[tuple[float, float], list[dict[str, Any]]] = defaultdict(list)
    for fl in flags:
        k = _coord_key(fl.get("x"), fl.get("y"))
        if k is not None:
            flag_at_point[k].append(fl)

    # 在同一物理连通分量内传播已触达的网络符号及分量编号
    wire_to_flags: dict[str, list[dict[str, Any]]] = {}
    wire_to_comp: dict[str, int] = {}
    visited: set[str] = set()
    comp_idx = 0
    for w in wires:
        start_id = w["id"]
        if start_id in visited:
            continue
        comp_wires: list[str] = []
        queue = deque([start_id])
        visited.add(start_id)
        found_flags: list[dict[str, Any]] = []
        while queue:
            cur = queue.popleft()
            comp_wires.append(cur)
            for pt in wire_points.get(cur, ()):
                found_flags.extend(flag_at_point.get(pt, ()))
                for nxt in point_to_wires.get(pt, ()):
                    if nxt not in visited:
                        visited.add(nxt)
                        queue.append(nxt)
        for wid in comp_wires:
            wire_to_flags[wid] = found_flags
            wire_to_comp[wid] = comp_idx
        comp_idx += 1

    return wire_to_flags, wire_to_comp


def audit_esch2_static(esch2_path: Path) -> list[dict[str, Any]]:
    """对单个 `.esch2` 文件执行静态规范审计，返回结构化问题列表。"""
    doc = Esch2Document.load(esch2_path)
    comps = doc.get_components()
    wires = doc.get_wires()

    flags = [c for c in comps if c["is_net_flag"]]
    regulars = [c for c in comps if not c["is_net_flag"] and not c["is_drawing"]]

    issues: list[dict[str, Any]] = []

    # 1. 缺失 Device / Footprint 检查（不可盲修，兼容从内嵌 DEVICE 文档继承 Footprint）
    for comp in regulars:
        if str(comp.get("convert_to_pcb") or "yes").lower() == "no":
            continue
        if not comp.get("device") or not comp.get("effective_footprint"):
            issues.append({
                "code": "MISSING_FOOTPRINT_OR_DEVICE",
                "severity": "error",
                "auto_fixable": False,
                "target_id": comp["id"],
                "designator_or_net": comp.get("designator") or comp["id"],
                "file": esch2_path.as_posix(),
                "message": f"器件 {comp.get('designator') or comp['id']} 缺少 Device 或 Footprint 属性，无法同步 PCB。",
                "suggestion": "请在原理图中重新绑定官方符号与封装（勿直接调用 update 清空属性）。",
                "location": {"x": comp.get("x"), "y": comp.get("y")},
            })

    # 2. 电源/地符号倒置检查
    for fl in flags:
        rot = int(round(float(fl.get("rotation") or 0))) % 360
        kind = fl.get("net_flag_kind")
        net_name = str(fl.get("global_net_name") or "")
        if kind == "ground" and rot == 180:
            issues.append({
                "code": "INVERTED_NET_FLAG",
                "severity": "warning",
                "auto_fixable": True,
                "target_id": fl["id"],
                "designator_or_net": net_name,
                "file": esch2_path.as_posix(),
                "message": f"接地符号 {net_name} 当前为 180° 倒置朝上，不符合常见绘制规范。",
                "suggestion": "可将 GND 符号扶正为 0° 朝下并检查引线避让。",
                "location": {"x": fl.get("x"), "y": fl.get("y")},
                "meta": {"kind": kind, "rotation": rot},
            })
        elif kind == "power" and rot == 180:
            issues.append({
                "code": "INVERTED_NET_FLAG",
                "severity": "warning",
                "auto_fixable": True,
                "target_id": fl["id"],
                "designator_or_net": net_name,
                "file": esch2_path.as_posix(),
                "message": f"电源符号 {net_name} 当前为 180° 倒置朝下。",
                "suggestion": "建议确认是否需要扶正为 0° 朝上。",
                "location": {"x": fl.get("x"), "y": fl.get("y")},
                "meta": {"kind": kind, "rotation": rot},
            })

    # 3. 导线冗余 NET 属性 + 网格偏移 + 紧贴端点遮挡检查
    wire_to_flags, wire_to_comp = _wire_connected_flags(wires, flags)
    seen_nets_by_comp: dict[int, set[str]] = defaultdict(set)
    for w in wires:
        wid = w["id"]
        comp_id = wire_to_comp.get(wid, -1)
        connected_flag_names = {
            str(fl.get("global_net_name") or "").upper() for fl in wire_to_flags.get(wid, [])
        }
        seen_nets = seen_nets_by_comp[comp_id]
        for nattr in w["net_attrs"]:
            net_val = str(nattr.get("value") or "")
            net_upper = net_val.upper()
            nx, ny = nattr.get("x"), nattr.get("y")

            is_redundant = (net_upper in connected_flag_names) or (net_upper in seen_nets)
            seen_nets.add(net_upper)
            if is_redundant:
                issues.append({
                    "code": "REDUNDANT_WIRE_NET",
                    "severity": "warning",
                    "auto_fixable": True,
                    "target_id": nattr["id"],
                    "designator_or_net": net_val,
                    "file": esch2_path.as_posix(),
                    "message": f"导线组 {wid} 已连接网络符号/已有同名标签，仍附带冗余 NET=\"{net_val}\"（易触发 ONENETNAME 与叠字）。",
                    "suggestion": "安全移除该导线的冗余 NET 属性（保留网络符号维持电气连接）。",
                    "location": {"x": nx, "y": ny},
                    "meta": {"wire_id": wid},
                })
                continue

            if not _is_on_grid(nx, 5.0) or not _is_on_grid(ny, 5.0):
                issues.append({
                    "code": "NET_LABEL_OFF_GRID",
                    "severity": "warning",
                    "auto_fixable": True,
                    "target_id": nattr["id"],
                    "designator_or_net": net_val,
                    "file": esch2_path.as_posix(),
                    "message": f"网络标签 {net_val} 坐标 ({nx}, {ny}) 未对齐 5mil 网格，易触发 NETOBJECTONGRID。",
                    "suggestion": "将网络标签坐标对齐至 5 整数倍网格点。",
                    "location": {"x": nx, "y": ny},
                    "meta": {"wire_id": wid},
                })

            # 检查标签是否紧贴较长导线的端点/器件引脚（仅对长度 >= 24 的线段检测，避免短引线误报）
            if nx is not None and ny is not None and w["lines"]:
                max_seg_len = max(
                    math.hypot(float(ln["endX"]) - float(ln["startX"]), float(ln["endY"]) - float(ln["startY"]))
                    for ln in w["lines"]
                )
                min_dist = min(
                    min(
                        math.hypot(float(nx) - float(ln["startX"]), float(ny) - float(ln["startY"])),
                        math.hypot(float(nx) - float(ln["endX"]), float(ny) - float(ln["endY"])),
                    )
                    for ln in w["lines"]
                )
                if max_seg_len >= 24.0 and min_dist < 10.0:
                    issues.append({
                        "code": "LABEL_PIN_OVERLAP",
                        "severity": "info",
                        "auto_fixable": True,
                        "target_id": nattr["id"],
                        "designator_or_net": net_val,
                        "file": esch2_path.as_posix(),
                        "message": f"网络标签 {net_val} 距离导线端点过近 ({min_dist:.1f})，可能遮挡引脚编号。",
                        "suggestion": "沿导线中段适当外移标签位置。",
                        "location": {"x": nx, "y": ny},
                        "meta": {"wire_id": wid},
                    })

    return issues


def _cli_collect_sch_diagnostics(bridge: EdaCliBridge, eprj3_path: Path) -> dict[str, Any]:
    """通过嘉立创 EDA CLI 打开工程并采集 DRC、网表与重叠检查结果。"""
    with staged_project_context(eprj3_path, bridge=bridge) as target_eprj3:
        sid = bridge.open_project(target_eprj3, headless=False)
        try:
            js = """
            for (let i = 0; i < 60; i++) {
              const st = await eda.dmt_Project.getReadyState();
              if (st === 'ready') break;
              await new Promise(r => eda.sys_Timer.setTimeoutTimer('wait-' + i + '-' + Math.random(), 500, r));
            }
            const ready = await eda.dmt_Project.waitForReady(undefined, 60000);
            if (!ready) throw new Error('waitForReady failed');
            const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
            const pageResults = [];
            for (const p of pages) {
              const tabId = await eda.dmt_EditorControl.openDocument(p.uuid);
              if (!tabId) throw new Error('openDocument failed: ' + p.name);
              await eda.dmt_EditorControl.waitForDocumentReady(tabId, 30000);
              await eda.dmt_EditorControl.activateDocument(tabId);
              await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
              const drc = await eda.sch_Drc.check(true, false, true);
              const overlaps = await eda.sch_Document.checkComponentOverlaps();
              pageResults.push({ pageName: p.name, pageUuid: p.uuid, drc, overlaps });
            }
            const netlistProtel = await eda.sch_Netlist.getNetlist('Protel2');
            return { pages: pageResults, netlistProtel };
            """
            res = bridge.invoke_js(sid, js, timeout_ms=90000)
            return res["value"]
        finally:
            bridge.close_session(sid, destroy=True)


def audit_project(
    eprj3_path: Path,
    bridge: EdaCliBridge | None = None,
    static_only: bool = False,
) -> dict[str, Any]:
    """对完整 `.eprj3` 工程执行静态与（可选）动态 CLI 体检，输出统一报告。"""
    eprj3 = resolve_project_eprj3(eprj3_path)
    esch2_files = find_esch2_files(eprj3)

    static_issues: list[dict[str, Any]] = []
    for f in esch2_files:
        static_issues.extend(audit_esch2_static(f))

    dynamic_drc: list[dict[str, Any]] = []
    format_results: list[dict[str, Any]] = []
    overlaps: list[dict[str, Any]] = []
    single_pin_nets: list[dict[str, Any]] = []
    netlist_protel = ""

    if not static_only:
        cli = bridge or EdaCliBridge()
        for f in esch2_files:
            fv = cli.format_validate(f)
            fval = fv.get("value") or {}
            format_results.append({
                "file": f.as_posix(),
                "ok": fval.get("ok"),
                "summary": fval.get("summary"),
            })

        diag = _cli_collect_sch_diagnostics(cli, eprj3)
        netlist_protel = diag.get("netlistProtel", "") or ""
        parsed_nets = parse_protel2_netlist(netlist_protel)
        for net_name, pins in sorted(parsed_nets.items()):
            if len(pins) == 1:
                single_pin_nets.append({"net": net_name, "pin": next(iter(pins))})
                static_issues.append({
                    "code": "SINGLE_PIN_NET_OR_DANGLING",
                    "severity": "error",
                    "auto_fixable": False,
                    "target_id": net_name,
                    "designator_or_net": net_name,
                    "file": esch2_files[0].as_posix() if esch2_files else "",
                    "message": f"网络 {net_name} 仅连接了 1 个引脚（{next(iter(pins))}），疑似断线或孤立网络。",
                    "suggestion": "需人工核实该引脚是否漏连或应标为 No-Connect。",
                    "location": None,
                })

        for pg in diag.get("pages", []):
            ov = pg.get("overlaps") or {}
            if ov.get("overlaps"):
                overlaps.extend(ov["overlaps"])
            for item in pg.get("drc") or []:
                rule = str(item.get("rule", ""))
                dtype = str(item.get("type", ""))
                prims = item.get("primitives") or []
                prim_names = ", ".join(str(p.get("name", p.get("primitiveId", ""))) for p in prims)
                dynamic_drc.append({
                    "page": pg["pageName"],
                    "type": dtype,
                    "rule": rule,
                    "primitives": prim_names,
                    "raw": item,
                })
                if rule in {"CHECKFLOATPIN", "SHOWFLOATING", "SHOWDANDLING"}:
                    static_issues.append({
                        "code": f"DRC_{rule}",
                        "severity": "warning" if dtype == "warn" else "error",
                        "auto_fixable": False,
                        "target_id": prim_names or rule,
                        "designator_or_net": prim_names or rule,
                        "file": esch2_files[0].as_posix() if esch2_files else "",
                        "message": f"官方 DRC 检出未连接/悬空风险 ({rule}): {prim_names}",
                        "suggestion": "请核实该引脚/线段是否遗漏连线，或确认后人工标记 No-Connect。",
                        "location": None,
                    })

    auto_fixable_issues = [i for i in static_issues if i.get("auto_fixable")]
    manual_issues = [i for i in static_issues if not i.get("auto_fixable")]

    return {
        "project": eprj3.as_posix(),
        "esch2_files": [f.as_posix() for f in esch2_files],
        "static_only": static_only,
        "summary": {
            "total_issues": len(static_issues),
            "auto_fixable_count": len(auto_fixable_issues),
            "manual_only_count": len(manual_issues),
            "drc_total": len(dynamic_drc),
            "drc_errors": sum(1 for d in dynamic_drc if d["type"] in {"error", "fatalError"}),
            "drc_warnings": sum(1 for d in dynamic_drc if d["type"] == "warn"),
            "single_pin_nets": len(single_pin_nets),
            "overlaps": len(overlaps),
        },
        "issues": static_issues,
        "dynamic_drc": dynamic_drc,
        "format_validate": format_results,
        "single_pin_nets": single_pin_nets,
        "overlaps": overlaps,
        "netlist_protel": netlist_protel,
    }


def render_markdown_report(report: dict[str, Any]) -> str:
    """将体检报告渲染为简明易读的中文 Markdown 摘要。"""
    s = report["summary"]
    lines = [
        "# 嘉立创 EDA 原理图体检报告",
        "",
        f"- **工程文件**：`{report['project']}`",
        f"- **检测模式**：{'仅静态分析' if report.get('static_only') else '静态分析 + JLCEDA CLI 动态 DRC/网表'}",
        f"- **检出问题总数**：{s['total_issues']}（可自动安全修复：{s['auto_fixable_count']}，需人工处理：{s['manual_only_count']}）",
        f"- **官方 SCH_Drc**：共 {s['drc_total']} 条（错误/致命：{s['drc_errors']}，警告：{s['drc_warnings']}）",
        "",
        "## 问题明细",
        "",
        "| 类别 | 级别 | 可自动修复 | 对象 | 说明 |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]
    for issue in report["issues"]:
        fix_flag = "是" if issue.get("auto_fixable") else "否（人工）"
        lines.append(
            f"| `{issue['code']}` | {issue['severity']} | {fix_flag} | `{issue['designator_or_net']}` | {issue['message']} |"
        )
    if not report["issues"]:
        lines.append("| - | - | - | - | 未检出规范或结构缺陷 |")
    return "\n".join(lines) + "\n"
