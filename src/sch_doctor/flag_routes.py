"""Bounded routing of a single, unbranched vertical net-flag lead."""
from dataclasses import replace
import hashlib
import heapq
import math

from .text_layout import _box, _component_positions


def _ends(line):
    return tuple((line[key + "X"], line[key + "Y"]) for key in ("start", "end"))


def _rect(a, b, margin=0):
    return (min(a[0], b[0]) - margin, min(a[1], b[1]) - margin,
            max(a[0], b[0]) + margin, max(a[1], b[1]) + margin)


def _hits(a, b):
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def _body(flag, point, angle):
    x, y = point
    ground = flag["net_flag_kind"] == "ground"
    name = str(flag["global_net_name"])
    w = 11 if ground else max(8, _box(0, 0, name)[2] / 2 + 4)
    if angle in (90, 270):
        return _rect(point, point, max(23, w))
    direction = -1 if ground else 1
    if angle == 180:
        direction *= -1
    return _rect((x - w, y), (x + w, y + direction * 22), 1)


def _search(start, dy, obstacles, flag):
    """Dijkstra on 5-unit grid edges. Continue past landings that hit the path."""
    first = (start[0], start[1] + dy)
    obstacles = [*obstacles, _rect(start, start, 1)]
    if any(_hits(_rect(first, first, 1), b) for b in obstacles):
        return None
    # Equal headings with different straight runs can have different landing space.
    clearance = math.ceil(_body(flag, (0, 0), 0)[2] + 2)
    todo = [(5, first, (0, dy), 0, (start, first))]
    best = {(first, (0, dy), 0): 5}
    blocked = {}
    while todo:
        cost, p, heading, run, path = heapq.heappop(todo)
        if cost != best[p, heading, run]:
            continue
        # End from the side or the back. Keep the entire flag off its own lead.
        if len(path) > 2 and heading[1] != dy:
            body = _body(flag, p, 0)
            if (not any(_hits(body, b) for b in obstacles)
                    and not any(_hits(body, _rect(a, b, 1)) for a, b in zip(path, path[1:-1]))):
                return path
        for dx, step_y in ((5, 0), (-5, 0), (0, 5), (0, -5)):
            if (-dx, -step_y) == heading:
                continue
            q = (p[0] + dx, p[1] + step_y)
            if cost - 12 * (len(path) - 2) >= 180:
                continue
            turn = heading != (dx, step_y)
            new_cost = cost + 5 + 12 * turn
            straight = min(clearance, run + 5) if dx else 0
            key = q, (dx, step_y), straight
            if new_cost >= best.get(key, math.inf) or (turn and len(path) >= 7):
                continue
            edge = _rect(p, q, 1)
            if edge not in blocked:
                blocked[edge] = any(_hits(edge, b) for b in obstacles)
            if blocked[edge] or any(_hits(edge, _rect(a, b)) for a, b in zip(path, path[1:-1])):
                continue
            best[key] = new_cost
            next_path = (path if turn else path[:-1]) + (q,)
            heapq.heappush(todo, (new_cost, q, (dx, step_y), straight, next_path))
    return None


def _geometry(doc, comps, wires, flag, movable):
    """Return None for unsupported geometry instead of assuming empty space."""
    pins = []
    obstacles = []
    flexible = {}
    labels = [(a, a["value"]) for w in wires for a in w["net_attrs"]]
    for c in comps:
        point = c["x"], c["y"]
        angle = c["rotation"]
        if c["is_mirror"] or angle not in (0, 90, 180, 270) or not c["world_bbox"]:
            return None
        if c["is_drawing"]:
            if (c["symbol_title"], point, angle) != ("Drawing-Symbol_A4", (0, 0), 0):
                return None
            obstacles.extend([(-math.inf, -math.inf, 16, math.inf), (1155, -math.inf, math.inf, math.inf),
                              (-math.inf, -math.inf, math.inf, 16), (-math.inf, 805, math.inf, math.inf),
                              c["world_bbox"]])
            continue
        symbol_pins = [r.payload for r in doc.records if r.doc_type == "SYMBOL"
                       and r.doc_uuid == c["symbol_uuid"] and r.record_type == "PIN"]
        if c["is_net_flag"]:
            if (c["symbol_doc_type"] != 18 or len(symbol_pins) != 1
                    or (symbol_pins[0]["x"], symbol_pins[0]["y"]) != (0, 0)
                    or not c["global_net_name"]):
                return None
            if any(a["payload"].get("valueVisible") and (a["x"] is not None or a["y"] is not None)
                   for a in c["attrs"].values()):
                return None
            if flag is None or c["id"] != flag["id"]:
                obstacles.extend([c["world_bbox"], _body(c, point, angle)])
            continue
        obstacles.append(c["world_bbox"])
        cos, sin = round(math.cos(math.radians(angle))), round(math.sin(math.radians(angle)))
        for pin in symbol_pins:
            x, y = pin["x"], pin["y"]
            pins.append((point[0] + cos*x - sin*y, point[1] + sin*x + cos*y))
        for key, attr in c["attrs"].items():
            if attr["payload"].get("valueVisible"):
                # Even a missing device can have a symbol. Reserve its title width,
                # without filling in or moving the missing name.
                fallback = (c["display"] or c["symbol_title"]) if key == "Name" else None
                labels.append((attr, attr["value"] or fallback))
    for a, value in labels:
        p = a["payload"]
        if p.get("valueVisible") is False:
            continue
        rot = p.get("rotation") or 0
        if (a["x"] is None or a["y"] is None or rot % 90 or p.get("align") not in (None, "LEFT_BOTTOM")
                or (p.get("fontSize") or 0) > 7 or not value):
            return None
        box = _box(a["x"], a["y"], str(value), rot)
        reserved = _rect(box[:2], box[2:], 1)
        if a["id"] in movable:
            flexible[a["id"]] = (reserved, str(value))
        else:
            obstacles.append(reserved)
    return pins, obstacles, flexible


def _fit_labels(path, flag, obstacles, flexible, movable):
    """Only reconsider already-approved text moves. Commit them all or none."""
    reserved = [_body(flag, path[-1], 0)]
    reserved.extend(_rect(a, b, 1) for a, b in zip(path, path[1:]))
    changes = {}
    for uid, (box, value) in flexible.items():
        if not any(_hits(box, b) for b in reserved):
            continue
        others = [b for key, (b, _) in flexible.items() if key != uid]
        for _, x, y, _ in _component_positions(*movable[uid]):
            bounds = _box(x, y, value)
            candidate = _rect(bounds[:2], bounds[2:], 1)
            if min(candidate) >= 0 and not any(_hits(candidate, b) for b in obstacles + others + reserved):
                reserved.append(candidate)
                changes[uid] = (x, y)
                break
        else:
            return None
    return changes


def _plan(doc, fid, movable):
    comps = doc.get_components()
    wires = doc.get_wires()
    flag = next((c for c in comps if c["id"] == fid and c["is_net_flag"]), None)
    if not flag or flag["rotation"] != 180:
        return None
    ground = flag["net_flag_kind"] == "ground"
    bounds = flag["local_bbox"]
    if (not bounds or not flag["symbol_title"].startswith("Ground-" if ground else "Power-")
            or bounds[0] < -11 or bounds[2] > 11
            or not (-22 <= bounds[1] < bounds[3] == 0 if ground else 0 == bounds[1] < bounds[3] <= 22)):
        return None
    tip = flag["x"], flag["y"]
    lines = [(w, l) for w in wires for l in w["lines"]]
    attached = [(w, l) for w, l in lines if tip in _ends(l)]
    if len(attached) != 1:
        return None
    wire, leaf = attached[0]
    page = doc._sch_page_records()
    locked = {r.record_id for r in page if (r.payload or {}).get("locked")}
    if (wire["net_attrs"] or len(wire["lines"]) > 2 or fid in locked or wire["id"] in locked
            or any(l["id"] in locked for l in wire["lines"])
            or any(a["id"] in locked for a in flag["attrs"].values())):
        return None
    start = next((pt for pt in _ends(leaf) if pt != tip), None)
    if (not start or start[0] != tip[0] or any(v % 5 for v in start + tip)
            or not 10 <= (tip[1] - start[1]) * (1 if ground else -1) <= 65):
        return None
    geometry = _geometry(doc, comps, wires, flag, movable)
    if geometry is None:
        return None
    pins, obstacles, flexible = geometry
    old = _rect(start, tip)
    if (any(p != start and _hits(_rect(p, p), old) for p in pins)
            or any(c["is_net_flag"] and c != flag and _hits(c["world_bbox"], old) for c in comps)):
        return None
    anchors = pins.count(start)
    for group, line in lines:
        if line == leaf:
            continue
        a, b = _ends(line)
        if _hits(old, _rect(a, b)):
            if group != wire or start not in (a, b) or a[1] != b[1] or a == b:
                return None
            if pins.count(b if a == start else a) != 1:
                return None
            anchors += 1
        obstacles.append(_rect(a, b, 1))
    if anchors != 1 or (len(wire["lines"]) == 2 and start in pins):
        return None
    dy = 5 if ground else -5
    path = _search(start, dy, obstacles + [b for b, _ in flexible.values()], flag)
    if path:
        return flag, leaf, path, {}
    if flexible:
        path = _search(start, dy, obstacles, flag)
        if path:
            changes = _fit_labels(path, flag, obstacles, flexible, movable)
            if changes is not None:
                return flag, leaf, path, changes
    return None


def _supported_page(page, wires):
    return (sum(r.record_type == "DOCHEAD" for r in page) == 1
            and all(r.record_type in {"DOCHEAD", "META", "COMPONENT", "ATTR", "WIRE", "LINE", ""}
                    and (r.payload or {}).get("yAxisDirection", "up") == "up" for r in page)
            and sum(r.record_type == "LINE" for r in page) == sum(len(w["lines"]) for w in wires))


def reflow_names(doc, targets):
    """Find nearby vertical slots for visible, otherwise unresolved long names."""
    page = doc._sch_page_records()
    wires = doc.get_wires()
    if not targets or not _supported_page(page, wires):
        return []
    comps = doc.get_components()
    geometry = _geometry(doc, comps, wires, None, targets)
    if geometry is None:
        return []
    _, obstacles, labels = geometry
    obstacles.extend(_rect(*_ends(line), 1) for w in wires for line in w["lines"])
    locked = {r.record_id for r in page if (r.payload or {}).get("locked")}
    actions = []
    for c in comps:
        name = c["attrs"].get("Name")
        if (not name or name["id"] not in labels or name["id"] in locked or c["id"] in locked
                or not c["device"] or not c["effective_footprint"] or c["is_net_flag"] or c["is_drawing"]):
            continue
        uid, style = name["id"], name["payload"]
        old_box, value = labels[uid]
        if (style.get("rotation") or style.get("fontSize") or style.get("fontFamily")
                or style.get("fontWeight") or style.get("italic") or style.get("keyVisible")
                or not (name["value"] or c["display"]) or not 40 <= old_box[2] - old_box[0] <= 160):
            continue
        occupied = obstacles + [box for key, (box, _) in labels.items() if key != uid]
        # Text anchors can use a half-grid. The wire and component grid stays unchanged.
        cx, cy = c["x"], c["y"]
        slots = ((round(cx / 2.5) * 2.5 + dx / 2, round(cy / 5) * 5 + dy)
                 for dx in range(-70, 71, 5) for dy in range(-35, 36, 5))
        for x, y in sorted(slots, key=lambda p: math.dist(p, (cx, cy))):
            if math.dist((x, y), (cx, cy)) > 35:
                break
            bounds = _box(x, y, value, 90)
            candidate = _rect(bounds[:2], bounds[2:], 1)
            if min(candidate) < 0 or any(_hits(candidate, b) for b in occupied):
                continue
            doc.update_record_payload(uid, lambda p: dict(p, x=x, y=y, rotation=90))
            labels[uid] = candidate, value
            actions.append(dict(rule="DENSE_LABELS", target_id=uid,
                                detail=f"将 {c['designator']}.Name 移至 ({x:g}, {y:g}) 并旋转至 90°，避开相邻文字和引线。"))
            break
    return actions


def route_flags(doc, targets, movable, actions):
    page = doc._sch_page_records()
    if not _supported_page(page, doc.get_wires()):
        return []
    ids = {r.record_id for r in doc.records}
    routes = []
    for fid in targets:
        plan = _plan(doc, fid, movable)
        if not plan:
            continue
        flag, leaf, path, changes = plan
        old = next(r for r in page if r.record_id == leaf["id"])
        if not old.ending or not old.raw_line.endswith("|"):
            continue
        index = doc.records.index(old)
        for i, (a, b) in enumerate(zip(path, path[1:])):
            payload = dict(old.payload, startX=a[0], startY=a[1], endX=b[0], endY=b[1])
            if not i:
                old.payload, old.modified = payload, True
                continue
            uid = hashlib.sha256(repr((old.record_id, a, b, i)).encode()).hexdigest()[:16]
            if uid in ids:
                raise ValueError("新增线段 ID 重复")
            ids.add(uid)
            doc.records.insert(index+i, replace(old, meta=dict(old.meta, id=uid), payload=payload))
        x, y = path[-1]
        doc.update_record_payload(fid, lambda p: dict(p, x=x, y=y, rotation=0))
        for uid, (px, py) in changes.items():
            doc.update_record_payload(uid, lambda p: dict(p, x=px, y=py))
            actions[uid]["detail"] = f"将文字移至 ({px}, {py})，避开新引线与周边图元。"
        routes.append(dict(rule="ROUTE_FLAG", target_id=fid, path=path,
                            detail=f"{flag['global_net_name']} 沿原线组绕行 {len(path)-1} 段，在 ({x}, {y}) 扶正至 0°。"))
    return routes
