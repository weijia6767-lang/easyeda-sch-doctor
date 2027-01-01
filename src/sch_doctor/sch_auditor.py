"""嘉立创 EDA 原理图规范体检器（静态 `.esch2` 审计 + CLI DRC/网表融合分析）。"""

from __future__ import annotations

import json
import math
from collections import Counter, defaultdict, deque
from pathlib import Path
from typing import Any

from sch_doctor.cli_bridge import EdaCliBridge, staged_project_context
from sch_doctor.esch2_parser import Esch2Document
from sch_doctor.netlist_gate import parse_protel2_netlist
from sch_doctor.text_layout import plan_labels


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


def _flag_body_direction(kind: str | None, rot: int) -> tuple[int, int]:
    """返回电源/地符号主体相对连接锚点的延伸单位向量。"""
    norm_rot = rot % 360
    if kind == "ground":
        return {
            0: (0, -1),
            90: (1, 0),
            180: (0, 1),
            270: (-1, 0),
        }.get(norm_rot, (0, 0))
    if kind == "power":
        return {
            0: (0, 1),
            90: (-1, 0),
            180: (0, -1),
            270: (1, 0),
        }.get(norm_rot, (0, 0))
    return (0, 0)


def _line_dir_from_anchor(fx: float, fy: float, ox: float, oy: float) -> tuple[int, int]:
    dx = ox - fx
    dy = oy - fy
    if abs(dx) < 1e-3 and abs(dy) > 1e-3:
        return (0, 1 if dy > 0 else -1)
    if abs(dy) < 1e-3 and abs(dx) > 1e-3:
        return (1 if dx > 0 else -1, 0)
    return (0, 0)


def _attached_flag_lines(
    fl: dict[str, Any], wires: list[dict[str, Any]]
) -> list[tuple[str, dict[str, Any], float, float]]:
    """找出所有端点与网络符号锚点重合的导线线段 `(wire_id, line_dict, other_x, other_y)`。"""
    fx, fy = fl.get("x"), fl.get("y")
    if fx is None or fy is None:
        return []
    fx_f, fy_f = float(fx), float(fy)
    attached: list[tuple[str, dict[str, Any], float, float]] = []
    for w in wires:
        wid = w["id"]
        for ln in w.get("lines") or []:
            sx, sy = float(ln["startX"]), float(ln["startY"])
            ex, ey = float(ln["endX"]), float(ln["endY"])
            if abs(sx - fx_f) < 1e-3 and abs(sy - fy_f) < 1e-3:
                attached.append((wid, ln, ex, ey))
            elif abs(ex - fx_f) < 1e-3 and abs(ey - fy_f) < 1e-3:
                attached.append((wid, ln, sx, sy))
    return attached


def _seg_intersects_box(
    x1: float, y1: float, x2: float, y2: float, bx1: float, by1: float, bx2: float, by2: float
) -> bool:
    sx1, sx2 = min(x1, x2), max(x1, x2)
    sy1, sy2 = min(y1, y2), max(y1, y2)
    return not (sx2 < bx1 or sx1 > bx2 or sy2 < by1 or sy1 > by2)


def _can_safely_flip_vertical_stub(
    fl: dict[str, Any],
    attached: list[tuple[str, dict[str, Any], float, float]],
    wires: list[dict[str, Any]],
    regulars: list[dict[str, Any]],
) -> tuple[bool, dict[str, Any] | None]:
    """检查能否将竖直引线以折弯点为轴镜像并把符号恢复为标准 0° 而无碰撞。"""
    if len(attached) != 1:
        return False, None
    fx, fy = fl.get("x"), fl.get("y")
    if fx is None or fy is None:
        return False, None
    fx_f, fy_f = float(fx), float(fy)
    wid, ln, ox, oy = attached[0]
    if abs(ox - fx_f) >= 1e-3 or abs(oy - fy_f) < 10.0:
        return False, None

    # 确认 (ox, oy) 在同组内还连接有其他线段（说明是折弯点而非器件直连引脚）
    has_bend = False
    for other_ln in next((w["lines"] for w in wires if w["id"] == wid), []):
        if other_ln["id"] == ln["id"]:
            continue
        osx, osy = float(other_ln["startX"]), float(other_ln["startY"])
        oex, oey = float(other_ln["endX"]), float(other_ln["endY"])
        if (abs(osx - ox) < 1e-3 and abs(osy - oy) < 1e-3) or (
            abs(oex - ox) < 1e-3 and abs(oey - oy) < 1e-3
        ):
            has_bend = True
            break
    if not has_bend:
        return False, None

    new_y_f = 2.0 * oy - fy_f
    new_y: int | float = int(round(new_y_f)) if abs(new_y_f - round(new_y_f)) < 1e-6 else new_y_f
    kind = fl.get("net_flag_kind")
    if kind == "ground":
        bx1, by1, bx2, by2 = fx_f - 10.0, min(oy, new_y_f - 20.0), fx_f + 10.0, max(oy, new_y_f)
    elif kind == "power":
        bx1, by1, bx2, by2 = fx_f - 10.0, min(oy, new_y_f), fx_f + 10.0, max(oy, new_y_f + 15.0)
    else:
        return False, None

    # 检查是否与其他导线碰撞
    for w in wires:
        if w["id"] == wid:
            continue
        for oln in w.get("lines") or []:
            if _seg_intersects_box(
                float(oln["startX"]),
                float(oln["startY"]),
                float(oln["endX"]),
                float(oln["endY"]),
                bx1,
                by1,
                bx2,
                by2,
            ):
                return False, None

    # 检查是否侵入常规器件安全框
    for comp in regulars:
        cx, cy = comp.get("x"), comp.get("y")
        if cx is None or cy is None:
            continue
        cx_f, cy_f = float(cx), float(cy)
        if not (cx_f + 25.0 < bx1 or cx_f - 25.0 > bx2 or cy_f + 25.0 < by1 or cy_f - 25.0 > by2):
            return False, None

    return True, {
        "wire_id": wid,
        "line_id": ln["id"],
        "bend_x": ox,
        "bend_y": oy,
        "old_x": fx,
        "old_y": fy,
        "new_y": new_y,
    }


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

    # 2. 电源/地符号压线重叠与倒置检查
    for fl in flags:
        rot = int(round(float(fl.get("rotation") or 0))) % 360
        kind = fl.get("net_flag_kind")
        net_name = str(fl.get("global_net_name") or "")
        fx, fy = fl.get("x"), fl.get("y")
        attached = _attached_flag_lines(fl, wires)

        # 2.1 检查符号主体是否直接压在自身相连引线上
        cur_dir = _flag_body_direction(kind, rot)
        self_overlapping = False
        if cur_dir != (0, 0) and fx is not None and fy is not None:
            fx_f, fy_f = float(fx), float(fy)
            for _wid, _ln, ox, oy in attached:
                if _line_dir_from_anchor(fx_f, fy_f, ox, oy) == cur_dir:
                    self_overlapping = True
                    break

        if self_overlapping:
            can_flip, flip_plan = _can_safely_flip_vertical_stub(fl, attached, wires, regulars)
            if can_flip and flip_plan is not None:
                strategy = "flip_stub_and_rotate"
                suggestion = f"镜像引线至 y={flip_plan['new_y']} 并将符号扶正为 0° 以消除压线重叠。"
                meta = {"kind": kind, "rotation": rot, "fix_strategy": strategy, "flip_plan": flip_plan}
            else:
                suggestion = "引线过短、缺少安全折弯点或周边受阻，请人工核对位置。"
                meta = {"kind": kind, "rotation": rot, "fix_strategy": "manual_reroute"}

            issues.append({
                "code": "FLAG_WIRE_OVERLAP",
                "severity": "warning",
                "auto_fixable": can_flip and flip_plan is not None,
                "target_id": fl["id"],
                "designator_or_net": net_name,
                "file": esch2_path.as_posix(),
                "message": f"网络符号 {net_name} ({rot}°) 主体压在自身相连引线上，存在视觉重叠。",
                "suggestion": suggestion,
                "location": {"x": fx, "y": fy},
                "meta": meta,
            })
            continue

        # 2.2 倒置检查（仅在不造成压线或可安全镜像引线时自动扶正）
        if kind in {"ground", "power"} and rot == 180:
            rot0_dir = _flag_body_direction(kind, 0)
            would_overlap = False
            if rot0_dir != (0, 0) and fx is not None and fy is not None:
                fx_f, fy_f = float(fx), float(fy)
                for _wid, _ln, ox, oy in attached:
                    if _line_dir_from_anchor(fx_f, fy_f, ox, oy) == rot0_dir:
                        would_overlap = True
                        break

            if not would_overlap:
                auto_fixable = True
                meta = {"kind": kind, "rotation": rot, "fix_strategy": "rotate_only"}
                suggestion = "可将符号安全扶正为 0°（不会与引线重叠）。"
            else:
                can_flip, flip_plan = _can_safely_flip_vertical_stub(fl, attached, wires, regulars)
                if can_flip and flip_plan is not None:
                    auto_fixable = True
                    meta = {
                        "kind": kind,
                        "rotation": rot,
                        "fix_strategy": "flip_stub_and_rotate",
                        "flip_plan": flip_plan,
                    }
                    suggestion = f"可同步镜像引线至 y={flip_plan['new_y']} 并扶正符号为 0°（无碰撞）。"
                else:
                    auto_fixable = False
                    meta = {"kind": kind, "rotation": rot, "fix_strategy": "manual_reroute"}
                    suggestion = "直接扶正会与自身引线重叠、反转引线会碰撞周边走线或器件，需结合走线空间调整。"

            msg = (
                f"接地符号 {net_name} 当前为 180° 倒置朝上，不符合常见绘制规范。"
                if kind == "ground"
                else f"电源符号 {net_name} 当前为 180° 倒置朝下。"
            )
            issues.append({
                "code": "INVERTED_NET_FLAG",
                "severity": "warning",
                "auto_fixable": auto_fixable,
                "target_id": fl["id"],
                "designator_or_net": net_name,
                "file": esch2_path.as_posix(),
                "message": msg,
                "suggestion": suggestion,
                "location": {"x": fx, "y": fy},
                "meta": meta,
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

    plan_labels(doc, comps, wires, issues, esch2_path)
    return issues


def _cli_collect_sch_diagnostics(bridge: EdaCliBridge, eprj3_path: Path, *, export_svg: bool = False) -> dict[str, Any]:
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
            const result = { pages: pageResults, netlistProtel };
            """
            if export_svg:
                js += """
                if (pages.length !== 1) throw new Error('需要单页原理图');
                const file = await eda.sch_ManufactureData.getSvgFile(pages[0].name);
                if (!file) throw new Error('SVG 导出失败');
                result.svg = await file.text();
                """
            js += "return result;"
            res = bridge.invoke_js(sid, js, timeout_ms=90000)
            return res["value"]
        finally:
            bridge.close_session(sid, destroy=True)


def _audit_index(entry: Path, files: list[Path], static_only: bool) -> dict[str, Path]:
    """Map actual SCH_PAGE identities, independent of file names or editor tab order."""
    if not files:
        raise ValueError("工程缺少原理图图页")
    index = {}
    for path in files:
        doc = Esch2Document.load(path)
        ids = [r.doc_uuid for r in doc.records if r.record_type == "DOCHEAD" and r.doc_type == "SCH_PAGE"]
        if len(ids) != 1 or ids[0] in index or (len(files) > 1 and not ids[0].strip()):
            raise ValueError("每份原理图文件应包含一个可区分的 SCH_PAGE")
        index[ids[0]] = path
    manifest = json.loads(entry.read_text(encoding="utf-8-sig"))
    if not isinstance(manifest, dict) or not isinstance(manifest.get("profile", {}), dict):
        raise ValueError("无效的工程图页清单")
    profile = manifest.get("profile", {})
    sheets = profile.get("sheets")
    if "sheets" in profile:
        if (not isinstance(sheets, dict) or set(sheets) != set(index)
                or any(not isinstance(s, dict) or s.get("uuid", k) != k for k, s in sheets.items())):
            raise ValueError("工程清单与磁盘图页 UUID 不一致")
        if not static_only and len(files) > 1:
            scopes = [s.get("schematic_uuid") for s in sheets.values()]
            if not all(isinstance(u, str) and u for u in scopes) or len(set(scopes)) != 1:
                raise ValueError("跨原理图或范围未知的网表未经验证，请先使用 --static-only")
    elif len(files) > 1 and not static_only:
        raise ValueError("多页动态检查需要工程图页清单")
    return index


def _check_pages(pages, index):
    if not isinstance(pages, list) or len(pages) != len(index):
        raise ValueError("客户端未返回完整图页")
    seen = set()
    for pg in pages:
        uid = pg.get("pageUuid", next(iter(index)) if len(index) == 1 else None)
        if uid not in index or uid in seen:
            raise ValueError("客户端图页 UUID 重复或未知")
        seen.add(uid)
        ov = pg.get("overlaps")
        if (not isinstance(pg.get("drc"), list) or not isinstance(ov, dict)
                or not isinstance(ov.get("overlaps"), list) or ov.get("pageUuid", uid) != uid):
            raise ValueError("客户端缺少有效的 DRC 或图页重叠检查")
        yield pg, index[uid]


def audit_project(
    eprj3_path: Path,
    bridge: EdaCliBridge | None = None,
    static_only: bool = False,
    *, export_svg: bool = False,
) -> dict[str, Any]:
    """对完整 `.eprj3` 工程执行静态与（可选）动态 CLI 体检，输出统一报告。"""
    eprj3 = resolve_project_eprj3(eprj3_path)
    esch2_files = find_esch2_files(eprj3)
    index = _audit_index(eprj3, esch2_files, static_only)
    multi = len(index) > 1
    project_scope = (eprj3 if multi else esch2_files[0]).as_posix()
    page_checks = []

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

        diag = (_cli_collect_sch_diagnostics(cli, eprj3, export_svg=True) if export_svg
                else _cli_collect_sch_diagnostics(cli, eprj3))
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
                    "file": project_scope,
                    "message": f"网络 {net_name} 仅连接了 1 个引脚（{next(iter(pins))}），疑似断线或孤立网络。",
                    "suggestion": "需人工核实该引脚是否漏连或应标为 No-Connect。",
                    "location": None,
                })

        # DRC can return the same schematic-wide list on every tab. Keep the
        # largest multiplicity observed on any one tab, not the sum across tabs.
        counted = Counter()
        for pg, path in _check_pages(diag.get("pages"), index):
            ov = pg.get("overlaps") or {}
            page_checks.append({"file": path.as_posix(), "uuid": pg.get("pageUuid"),
                                "drc_observations": len(pg["drc"]), "checked": ov.get("checkedCount"),
                                "overlaps": len(ov["overlaps"])})
            if ov.get("overlaps"):
                overlaps.extend(ov["overlaps"])
                for pair in ov["overlaps"]:
                    static_issues.append({
                        "code": "COMPONENT_OVERLAP", "severity": "warning", "auto_fixable": False,
                        "target_id": str(pair), "designator_or_net": str(pair),
                        "file": path.as_posix(), "location": None,
                        "message": "客户端检出物理符号外框重叠。",
                        "suggestion": "核对符号位置、引脚与引线，人工调整布局。",
                    })
            on_tab = Counter()
            for item in pg["drc"]:
                prims = item.get("primitives") or []
                ids = sorted({p["sheet"] for p in prims if p.get("sheet")})
                if multi and any(uid not in index for uid in ids):
                    raise ValueError("DRC 引用未知图页")
                key = json.dumps(item, sort_keys=True, ensure_ascii=False)
                on_tab[key] += 1
                if on_tab[key] <= counted[key]:
                    continue
                counted[key] = on_tab[key]
                owners = [index[uid] for uid in ids if uid in index]
                origin = owners[0].as_posix() if len(owners) == 1 else project_scope
                rule = str(item.get("rule", ""))
                dtype = str(item.get("type", ""))
                prim_names = ", ".join(str(p.get("name", p.get("primitiveId", ""))) for p in prims)
                dynamic_drc.append({
                    "page": (", ".join(p.relative_to(eprj3.parent).as_posix() for p in owners)
                             or "工程级") if multi else pg["pageName"],
                    "sheet_ids": ids,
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
                        "file": origin,
                        "sheet_ids": ids,
                        "message": f"官方 DRC 检出未连接/悬空风险 ({rule}): {prim_names}",
                        "suggestion": "请核实该引脚/线段是否遗漏连线，或确认后人工标记 No-Connect。",
                        "location": None,
                    })

    auto_fixable_issues = [i for i in static_issues if i.get("auto_fixable")]
    manual_issues = [i for i in static_issues if not i.get("auto_fixable")]

    return {
        "project": eprj3.as_posix(),
        "esch2_files": [f.as_posix() for f in esch2_files],
        "page_checks": page_checks,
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
        **({"svg": diag["svg"]} if export_svg and not static_only else {}),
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
    ]
    if report.get("static_only"):
        lines[5] = "- **官方 DRC、格式与网表** 未执行"
    multi = len(report.get("esch2_files", [])) > 1
    if multi:
        base = Path(report["project"]).parent
        lines[4] = (f"- **多页只读** · {len(report['esch2_files'])} 页，"
                    f"{s['auto_fixable_count']} 项仅为候选，{s['manual_only_count']} 项需人工复核。禁止自动写入。")
        if report["dynamic_drc"]:
            lines.extend(["", "## 客户端 DRC 归属", ""])
            for row in report["dynamic_drc"]:
                lines.append(f"- {row['page']} · {row['rule']} · {row['primitives']}")
    columns = (["图页"] if multi else []) + ["类别", "级别", "单页候选" if multi else "可自动修复", "对象", "说明"]
    lines.extend(["", "## 问题明细", "", "| " + " | ".join(columns) + " |", "| :--- " * len(columns) + "|"])
    for issue in report["issues"]:
        fix_flag = "是" if issue.get("auto_fixable") else "否（人工）"
        prefix = ""
        if multi:
            file = Path(issue["file"])
            page = "工程级" if file == Path(report["project"]) else file.relative_to(base).as_posix()
            prefix = f" {page} |"
        lines.append(
            f"|{prefix} `{issue['code']}` | {issue['severity']} | {fix_flag} | `{issue['designator_or_net']}` | {issue['message']} |"
        )
    if not report["issues"]:
        lines.append(("| - " if multi else "") + "| - | - | - | - | 未检出规范或结构缺陷 |")
    return "\n".join(lines) + "\n"
