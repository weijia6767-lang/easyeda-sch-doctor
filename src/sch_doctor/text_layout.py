"""Conservative text placement in schematic coordinates. No font or GUI dependency."""
import math


def _box(x, y, text, rot=0):
    width = max(8, sum(9 if ord(ch) > 255 or ch in "MW@" else 5.4 for ch in text))
    return {0: (x, y + .5, x + width, y + 9),
            90: (x - 9, y, x - .5, y + width),
            180: (x - width, y - 9, x, y - .5),
            270: (x + .5, y - width, x + 9, y)}[rot % 360]


def _intersects(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _wire_positions(wire, x, y):
    candidates = []
    ends = [(line[key + "X"], line[key + "Y"]) for line in wire["lines"]
            for key in ("start", "end")]
    for a, b in zip(ends[::2], ends[1::2]):
        if a[0] != b[0] and a[1] != b[1]:
            continue
        a, b = sorted((a, b))
        for n in range(10, min(2000, int(math.dist(a, b)) - 9), 5):
            px = a[0] + (n if a[0] != b[0] else 0)
            py = a[1] + (n if a[1] != b[1] else 0)
            if px % 5 or py % 5 or any(math.dist((px, py), e) < 10 for e in ends):
                continue
            for r in (0, 90):
                candidates.append((math.hypot(px-x, py-y) + 5*(r != 0), px, py, r))
    return sorted(candidates)


def _component_positions(x, y):
    return sorted((math.hypot(i, j), round(x/5)*5+i, round(y/5)*5+j, 0)
                  for i in range(-40, 41, 5) for j in range(-40, 41, 5))


def plan_labels(doc, comps, wires, issues, path):
    """Reserve both old and new space so a subset of rules can be approved."""
    bodies = [c["world_bbox"] for c in comps if not c["is_drawing"] and c["world_bbox"]]
    lines = [(w["id"], (min(l["startX"], l["endX"]), min(l["startY"], l["endY"]),
                         max(l["startX"], l["endX"]), max(l["startY"], l["endY"])))
             for w in wires for l in w["lines"]]
    locked = {r.record_id for r in doc._sch_page_records() if (r.payload or {}).get("locked")}
    for issue in issues:
        meta = issue.get("meta", {})
        plan = meta.get("flip_plan", {})
        if locked.intersection({issue["target_id"], meta.get("wire_id"), plan.get("line_id"), plan.get("wire_id")}):
            issue.update(auto_fixable=False, suggestion="图元已锁定，请人工核对。")

    redundant = {i["target_id"] for i in issues if i["code"] == "REDUNDANT_WIRE_NET"}
    entries = []
    for wire in wires:
        for a in wire["net_attrs"]:
            if a["id"] not in redundant and a["payload"].get("valueVisible") is not False:
                entries.append((wire, a, str(a["value"]), str(a["value"]), True))
    for c in comps:
        if c["is_drawing"] or c["is_net_flag"]:
            continue
        for key in ("Designator", "Name"):
            a = c["attrs"].get(key)
            if a and a["payload"].get("valueVisible"):
                text = a["value"] or c["display"] or c["device_title"]
                if text:
                    entries.append((c, a, str(text), f"{c['designator']}.{key}", False))

    occupied = {}
    for owner, attr, text, label, wire in entries:
        x, y = attr["x"], attr["y"]
        rot = attr["payload"].get("rotation") or 0
        if x is not None and y is not None and rot % 90 == 0:
            occupied[attr["id"]] = _box(x, y, text, rot)

    reserved = []
    for owner, attr, text, label, wire in entries:
        aid = attr["id"]
        if aid not in occupied:
            continue
        x, y = attr["x"], attr["y"]
        boxes = bodies + [b for k, b in occupied.items() if k != aid] + reserved
        boxes.extend(b for key, b in lines if key != owner["id"])
        pending = [i for i in issues if i["target_id"] == aid]
        if not pending and not any(_intersects(occupied[aid], b) for b in boxes):
            continue
        if not pending:
            issue = {"code": "LABEL_PIN_OVERLAP" if wire else "COMPONENT_TEXT_OVERLAP",
                     "severity": "info", "target_id": aid, "designator_or_net": label,
                     "file": path.as_posix(), "location": {"x": x, "y": y},
                     "message": f"{label} 文字估算外框与符号、其他文字或导线相交。",
                     "meta": {"wire_id" if wire else "component_id": owner["id"]}}
            pending.append(issue)
            issues.append(issue)
        pos = None
        payload = attr["payload"]
        if (aid not in locked and owner["id"] not in locked and
                payload.get("align") in (None, "LEFT_BOTTOM") and not payload.get("fontSize")
                and (wire or not payload.get("rotation"))):
            candidates = _wire_positions(owner, x, y) if wire else _component_positions(x, y)
            for _, px, py, rot in candidates:
                box = _box(px, py, text, rot)
                if min(box) < 0 or any(_intersects(box, b) for b in boxes):
                    continue
                pos = {"x": px, "y": py}
                if wire:
                    pos["rotation"] = rot
                reserved.append(box)
                break
        for item in pending:
            item["auto_fixable"] = pos is not None
            if pos:
                item["meta"]["suggested_pos"] = pos
                item["suggestion"] = f"将 {label} 移至 ({pos['x']}, {pos['y']})，避开估算外框。"
            else:
                item["suggestion"] = "无可确认的安全位置，请检查引线长度、锁定状态与文字排版。"
