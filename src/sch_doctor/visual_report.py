"""Offline review document backed by JLCEDA exports and a fresh reopen check."""
from __future__ import annotations

import base64
import json
import math
import re
from pathlib import Path
import xml.etree.ElementTree as ET

from .netlist_gate import compare_netlists, parse_protel2_netlist
from .esch2_parser import Esch2Document


def drawing(svg):
    # Keep the exported SVG in an isolated image, never parse it as HTML.
    if "<!ENTITY" in svg or "<!DOCTYPE" in svg:
        raise ValueError("不支持带外部文档声明的 SVG")
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as exc:
        raise ValueError("客户端 SVG 无法解析") from exc
    box = [float(v) for v in root.get("viewBox", "").replace(",", " ").split()]
    if (root.tag.split("}")[-1] != "svg" or len(box) != 4
            or not all(map(math.isfinite, box)) or min(box[2:]) <= 0):
        raise ValueError("SVG 缺少有效的 viewBox")
    anchors = {}
    for el in root.iter():
        if el.tag.split("}")[-1] == "text" and el.get("id") and el.get("x") and el.get("y"):
            anchors[el.get("id")] = [float(el.get("x")), float(el.get("y"))]
        elif el.get("c_partid") == "part_pin" and el.get("id"):
            path = el.find("{*}path")
            hit = re.match(r"M\s*([-\d.]+)[ ,]+([-\d.]+)", path.get("d", "")) if path is not None else None
            if hit:
                anchors[el.get("id")] = [float(v) for v in hit.groups()]
    return {"box": box, "image": base64.b64encode(svg.encode()).decode("ascii")}, anchors


def _point(obj):
    if obj and all(isinstance(obj.get(key), (int, float)) and math.isfinite(obj[key]) for key in ("x", "y")):
        return [obj["x"], -obj["y"]]
    return None


def _center(coords):
    if coords:
        return [sum(axis) / len(coords) for axis in zip(*coords)]
    return None


def _items(before, after, fix, points, positions):
    # Audit includes one manual entry for each floating-pin rule, in client order.
    pin_checks = iter(d["raw"].get("primitives", []) for d in after["dynamic_drc"]
                      if d["rule"] in {"CHECKFLOATPIN", "SHOWFLOATING", "SHOWDANDLING"})
    initial = {(i["code"], i["target_id"]): i for i in before["issues"]}
    items = []
    actions = [act for f in fix["file_results"] for act in f["applied_actions"]]
    for action in actions:
        code, uid = action["rule"], action["target_id"]
        origin = {"ROUTE_FLAG": "INVERTED_NET_FLAG", "DENSE_LABELS": "COMPONENT_TEXT_OVERLAP"}
        issue = initial.get((origin.get(code, code), uid), {})
        old = points[0].get(uid) or _point(issue.get("location"))
        new = points[1].get(uid) or positions.get(uid)
        removed = code == "REDUNDANT_WIRE_NET"
        detail = action["detail"]
        suggested = issue.get("meta", {}).get("suggested_pos", {})
        if old and old == new and "rotation" in suggested:
            detail = f"标签锚点保持在 ({old[0]:g}, {-old[1]:g})，将文字旋转至 {suggested['rotation']}°。"
        if not removed and not new and code in {"INVERTED_NET_FLAG", "FLAG_WIRE_OVERLAP"}:
            new = old
        items.append(dict(kind="fixed", code=code, target=uid, name=issue.get("designator_or_net") or uid,
                          detail=detail, message=issue.get("message", ""),
                          old=old, new=None if removed else new, removed=removed,
                          **({"path": action["path"]} if code == "ROUTE_FLAG" else {})))
    for issue in after["issues"]:
        uid = issue["target_id"]
        location = _point(issue.get("location"))
        name = issue["designator_or_net"]
        message = issue["message"]
        old = points[0].get(uid) or _point(initial.get((issue["code"], uid), {}).get("location"))
        new = points[1].get(uid) or location
        ends = []
        if issue["code"].startswith("DRC_"):
            pins = next(pin_checks, [])
            name = "、".join(f"{p.get('designator', '')}.{p.get('name', '')}" for p in pins) or name
            ids = [p.get("primitiveId") for p in pins]
            ends = [[anchors[k] for k in ids if k in anchors] for anchors in points]
            old, new = map(_center, ends)
            message = f"客户端检出悬空引脚 {name}，请结合设计意图确认。"
        kind = "pending" if issue["auto_fixable"] else "manual"
        if issue["severity"] == "error" or issue["code"].startswith("DRC_"):
            kind = "error"
        items.append(dict(kind=kind,
                          code=issue["code"], target=uid, name=name,
                          detail=issue["suggestion"], message=message, ends=ends, old=old, new=new, removed=False))
    return items


def _check_format(audit):
    records = audit["format_validate"]
    if len(records) != 1 or records[0].get("ok") is not True or records[0]["summary"]["error"] != 0:
        raise ValueError("图页复验缺少通过的格式记录")
    return records[0]["summary"]


def save_report(out: Path, source: Path, before, after, agent, requested):
    fix = agent["fix_result"]
    checks = fix["format_checks"]
    if (fix["status"] != "applied" or fix["netlist_gate"]["equivalent"] is not True
            or [f["phase"] for f in checks] != ["before", "after"]
            or not all(f["ok"] is True and f["summary"]["error"] == 0 for f in checks)):
        raise ValueError("候选修改未通过修复门禁")
    exports = [before["netlist_protel"], after["netlist_protel"]]
    gate = compare_netlists(*exports)
    if not gate["equivalent"]:
        raise ValueError("重新打开后网表复核失败")
    pictures, points = zip(*(drawing(a["svg"]) for a in (before, after)))
    if (len(before["esch2_files"]) != 1 or before["esch2_files"] != after["esch2_files"]
            or before["project"] != after["project"] or fix["project"] != after["project"]):
        raise ValueError("修复与复验必须使用同一单页工作副本")
    for audit in (before, after):
        if len(audit["dynamic_drc"]) != audit["summary"]["drc_total"]:
            raise ValueError("DRC 记录不完整")
    page = Path(after["esch2_files"][0])
    doc = Esch2Document.load(page)
    positions = {r.record_id: _point(r.payload) for r in doc._sch_page_records()
                 if r.record_type in {"ATTR", "COMPONENT"}}
    items = _items(before, after, fix, points, positions)
    if any(i["code"] in {"ROUTE_FLAG", "DENSE_LABELS"} for i in items) and after["summary"]["overlaps"]:
        raise ValueError("复开后检出器件重叠，取消排版报告")
    for item in items:
        if item["kind"] == "fixed" and item["removed"] and item["target"] in points[1]:
            raise ValueError("复开图中仍有已删除的 NET 标签，请检查导出内容")
    evidence = {
        "name": source.name, "page": page.name, "project": Path(after["project"]).stem,
        "before": before["summary"], "after": after["summary"],
        "mode": ("宿主指定规则" if requested is not None else "本地确定性策略")
                + ("（已开启引线绕行）" if "ROUTE_FLAG" in agent["decision"]["approved_rules"] else "")
                + ("（长型号竖排）" if "DENSE_LABELS" in agent["decision"]["approved_rules"] else ""),
        "requested": requested,
        "approved": agent["decision"]["approved_rules"], "items": items,
        "formats": [_check_format(a) for a in (before, after)],
        "gate": gate, "format_gate": [f["summary"] for f in checks],
        "nets": [{k: sorted(v) for k, v in parse_protel2_netlist(t).items()} for t in exports],
        "drc": [[{k: d[k] for k in ("type", "rule", "primitives")} for d in a["dynamic_drc"]]
                for a in (before, after)],
    }
    out.mkdir(parents=True, exist_ok=True)
    if any((out / name).exists() or (out / name).is_symlink()
           for name in ("report.json", "report.html", "before.svg", "after.svg")):
        raise ValueError("输出目录已有报告文件，请更换新目录")
    template = Path(__file__).with_name("report.html").read_text(encoding="utf-8")
    payload = json.dumps(dict(evidence, pictures=pictures), ensure_ascii=False, allow_nan=False)
    html = template.replace("__REPORT_DATA__", payload.replace("<", r"\u003c"))
    with (out / "report.json").open("x", encoding="utf-8") as stream:
        json.dump(evidence, stream, ensure_ascii=False, indent=2)
    report = out / "report.html"
    for phase, record in zip(("before", "after"), (before, after)):
        with (out / (phase + ".svg")).open("xb") as stream:
            stream.write(record["svg"].encode())
    with report.open("x", encoding="utf-8") as stream:
        stream.write(html)
    return report
