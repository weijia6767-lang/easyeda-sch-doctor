"""嘉立创 EDA `.esch2` 原理图源码无损解析与序列化模块。"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable


@dataclass
class Esch2Record:
    """表示 `.esch2` 文件中的单行记录（`<meta>||<payload>|`）。"""

    line_no: int
    raw_line: str
    meta: dict[str, Any] | None
    payload: dict[str, Any] | None
    doc_type: str = ""
    doc_uuid: str = ""
    modified: bool = False
    deleted: bool = False
    ending: str = "\n"

    @property
    def record_type(self) -> str:
        return str((self.meta or {}).get("type", ""))

    @property
    def record_id(self) -> str:
        return str((self.meta or {}).get("id", ""))

    def serialize(self) -> str:
        """未修改行保持原样写回，已修改行按标准分隔格式序列化。"""
        if not self.modified:
            return self.raw_line
        meta_str = json.dumps(self.meta, ensure_ascii=False, separators=(",", ":"))
        payload_str = (
            ""
            if self.payload is None
            else json.dumps(self.payload, ensure_ascii=False, separators=(",", ":"))
        )
        return f"{meta_str}||{payload_str}" + ("|" if self.raw_line.endswith("|") else "")


def _parse_record_line(line_no: int, raw_line: str, doc_type: str, doc_uuid: str) -> Esch2Record:
    if not raw_line.strip():
        return Esch2Record(line_no=line_no, raw_line=raw_line, meta=None, payload=None, doc_type=doc_type, doc_uuid=doc_uuid)

    sep_idx = raw_line.find("||")
    if sep_idx < 0 or not raw_line.endswith("|"):
        return Esch2Record(line_no=line_no, raw_line=raw_line, meta=None, payload=None, doc_type=doc_type, doc_uuid=doc_uuid)

    meta_str = raw_line[:sep_idx]
    payload_str = raw_line[sep_idx + 2 : -1]
    meta = json.loads(meta_str)
    payload = json.loads(payload_str) if payload_str else None
    return Esch2Record(
        line_no=line_no,
        raw_line=raw_line,
        meta=meta,
        payload=payload,
        doc_type=doc_type,
        doc_uuid=doc_uuid,
    )


class Esch2Document:
    """面向 `.esch2` 多文档记录流的无损解析与编辑对象。"""

    def __init__(self, records: list[Esch2Record], ends_with_newline: bool = True) -> None:
        self.bom = b""
        self.records = records
        self.ends_with_newline = ends_with_newline
        self.symbols_meta: dict[str, dict[str, Any]] = {}
        self.devices_meta: dict[str, dict[str, Any]] = {}
        self._index_symbols()
        self._index_devices()

    @classmethod
    def load(cls, path: Path) -> Esch2Document:
        """从磁盘加载 `.esch2` 文件，保留原始行信息以便无损写回。"""
        raw = path.read_bytes()
        text = raw.decode("utf-8-sig")
        ends_with_newline = text.endswith("\n")
        raw_lines = text.splitlines(keepends=True)
        last = max((i for i, row in enumerate(raw_lines, 1) if row.strip()), default=0)

        records: list[Esch2Record] = []
        current_doc_type = ""
        current_doc_uuid = ""

        for idx, row in enumerate(raw_lines, start=1):
            raw_line = row.rstrip("\r\n")
            candidate = raw_line
            if idx == last and raw_line.rstrip().endswith("}"):
                candidate += "|"
            rec = _parse_record_line(idx, candidate, current_doc_type, current_doc_uuid)
            rec.raw_line = raw_line
            rec.ending = row[len(raw_line):]
            if raw_line.strip() and not rec.record_type:
                raise ValueError(f"无法解析第 {idx} 行")
            if rec.record_type == "DOCHEAD" and isinstance(rec.payload, dict):
                current_doc_type = str(rec.payload.get("docType", ""))
                current_doc_uuid = str(rec.payload.get("uuid", ""))
                rec.doc_type = current_doc_type
                rec.doc_uuid = current_doc_uuid
            records.append(rec)

        doc = cls(records=records, ends_with_newline=ends_with_newline)
        if raw.startswith(b"\xef\xbb\xbf"):
            doc.bom = raw[:3]
        return doc

    def _index_symbols(self) -> None:
        """索引内嵌 `SYMBOL` 文档的元数据及其局部几何包围盒（含引脚端点）。"""
        self.symbols_meta.clear()
        boxes: dict[str, list[float]] = {}
        for rec in self.records:
            if rec.deleted or rec.doc_type != "SYMBOL" or not isinstance(rec.payload, dict):
                continue
            uid = rec.doc_uuid
            if rec.record_type == "META":
                self.symbols_meta.setdefault(uid, {})
                self.symbols_meta[uid]["title"] = str(rec.payload.get("title", ""))
                self.symbols_meta[uid]["docType"] = rec.payload.get("docType")
            elif rec.record_type == "PART" and isinstance(rec.payload.get("BBOX"), list) and len(rec.payload["BBOX"]) == 4:
                x1, y1, x2, y2 = (float(v) for v in rec.payload["BBOX"])
                b = boxes.setdefault(uid, [1e9, 1e9, -1e9, -1e9])
                b[0] = min(b[0], x1, x2)
                b[1] = min(b[1], y1, y2)
                b[2] = max(b[2], x1, x2)
                b[3] = max(b[3], y1, y2)
            elif rec.record_type == "RECT":
                p = rec.payload
                if all(p.get(k) is not None for k in ("dotX1", "dotY1", "dotX2", "dotY2")):
                    x1, y1, x2, y2 = float(p["dotX1"]), float(p["dotY1"]), float(p["dotX2"]), float(p["dotY2"])
                    b = boxes.setdefault(uid, [1e9, 1e9, -1e9, -1e9])
                    b[0] = min(b[0], x1, x2)
                    b[1] = min(b[1], y1, y2)
                    b[2] = max(b[2], x1, x2)
                    b[3] = max(b[3], y1, y2)
            elif rec.record_type == "PIN":
                p = rec.payload
                if p.get("x") is not None and p.get("y") is not None:
                    px, py = float(p["x"]), float(p["y"])
                    b = boxes.setdefault(uid, [1e9, 1e9, -1e9, -1e9])
                    b[0] = min(b[0], px)
                    b[1] = min(b[1], py)
                    b[2] = max(b[2], px)
                    b[3] = max(b[3], py)
        for uid, b in boxes.items():
            if b[0] <= b[2] and b[1] <= b[3]:
                self.symbols_meta.setdefault(uid, {})["local_bbox"] = (b[0], b[1], b[2], b[3])

    def _index_devices(self) -> None:
        """索引内嵌 `DEVICE` 文档的标题与默认封装 UUID。"""
        self.devices_meta.clear()
        for rec in self.records:
            if rec.deleted or rec.doc_type != "DEVICE":
                continue
            if rec.record_type == "META" and isinstance(rec.payload, dict):
                attrs = rec.payload.get("attributes") or {}
                self.devices_meta[rec.doc_uuid] = {
                    "title": str(rec.payload.get("title", "")),
                    "footprint": attrs.get("Footprint"),
                    "symbol": attrs.get("Symbol"),
                    "display": attrs.get("Value") or (attrs.get("Manufacturer Part") if attrs.get("Name")=="={Manufacturer Part}" else attrs.get("Name")),
                }

    def dump(self, path: Path) -> None:
        """逐行保留原始换行、BOM 和末条记录的分隔习惯。"""
        rows = [rec for rec in self.records if not rec.deleted]
        chunks = [rec.serialize() + rec.ending for rec in rows]
        # 删除末记录时，新末记录继承原文档的结束格式。
        if rows and rows[-1] is not self.records[-1]:
            last = next((r for r in reversed(self.records) if r.raw_line.strip()), None)
            if last and last.deleted and not last.raw_line.endswith("|"):
                for i in reversed(range(len(rows))):
                    if rows[i].raw_line.strip():
                        chunks[i] = rows[i].serialize().removesuffix("|") + last.ending
                        break
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self.bom + "".join(chunks).encode("utf-8"))

    def _sch_page_records(self) -> list[Esch2Record]:
        return [r for r in self.records if not r.deleted and r.doc_type == "SCH_PAGE"]

    def get_components(self) -> list[dict[str, Any]]:
        """解析图页内的全部器件与网络符号，并关联其子 `ATTR` 属性。"""
        page_recs = self._sch_page_records()
        attrs_by_parent: dict[str, dict[str, dict[str, Any]]] = {}
        for rec in page_recs:
            if rec.record_type == "ATTR" and isinstance(rec.payload, dict):
                pid = str(rec.payload.get("parentId", ""))
                key = str(rec.payload.get("key", ""))
                if pid and key:
                    attrs_by_parent.setdefault(pid, {})[key] = {
                        "id": rec.record_id,
                        "value": rec.payload.get("value"),
                        "x": rec.payload.get("x"),
                        "y": rec.payload.get("y"),
                        "payload": rec.payload,
                    }

        components: list[dict[str, Any]] = []
        for rec in page_recs:
            if rec.record_type != "COMPONENT" or not isinstance(rec.payload, dict):
                continue
            cid = rec.record_id
            attr_map = attrs_by_parent.get(cid, {})
            sym_uuid = str((attr_map.get("Symbol") or {}).get("value") or "")
            sym_meta = self.symbols_meta.get(sym_uuid, {})
            sym_doc_type = sym_meta.get("docType")
            sym_title = str(sym_meta.get("title", ""))

            global_net = (attr_map.get("Global Net Name") or {}).get("value")
            is_net_flag = global_net is not None or sym_doc_type == 18
            is_drawing = sym_doc_type == 20 or sym_title.startswith("Drawing-")

            net_flag_kind = None
            if is_net_flag:
                lower_title = sym_title.lower()
                if "ground" in lower_title or str(global_net or "").upper() in {"GND", "AGND", "PGND", "DGND"}:
                    net_flag_kind = "ground"
                else:
                    net_flag_kind = "power"

            dev_uuid = (attr_map.get("Device") or {}).get("value")
            device_title = (
                self.devices_meta[str(dev_uuid)].get("title")
                if dev_uuid and str(dev_uuid) in self.devices_meta
                else None
            )
            own_fp = (attr_map.get("Footprint") or {}).get("value")
            if own_fp is not None:
                effective_fp = own_fp
            elif dev_uuid and str(dev_uuid) in self.devices_meta:
                effective_fp = self.devices_meta[str(dev_uuid)].get("footprint")
            else:
                effective_fp = None

            cx = rec.payload.get("x")
            cy = rec.payload.get("y")
            rot = rec.payload.get("rotation", 0)
            local_bbox = sym_meta.get("local_bbox")
            world_bbox = None
            if local_bbox is not None and cx is not None and cy is not None:
                rad = math.radians(float(rot or 0))
                cos_r, sin_r = math.cos(rad), math.sin(rad)
                lx1, ly1, lx2, ly2 = local_bbox
                corners = ((lx1, ly1), (lx1, ly2), (lx2, ly1), (lx2, ly2))
                wxs = [float(cx) + lx * cos_r - ly * sin_r for lx, ly in corners]
                wys = [float(cy) + lx * sin_r + ly * cos_r for lx, ly in corners]
                world_bbox = (
                    round(min(wxs), 3),
                    round(min(wys), 3),
                    round(max(wxs), 3),
                    round(max(wys), 3),
                )

            components.append({
                "id": cid,
                "line_no": rec.line_no,
                "x": cx,
                "y": cy,
                "rotation": rot,
                "is_mirror": bool(rec.payload.get("isMirror", False)),
                "part_id": rec.payload.get("partId"),
                "symbol_uuid": sym_uuid,
                "symbol_title": sym_title,
                "symbol_doc_type": sym_doc_type,
                "local_bbox": local_bbox,
                "world_bbox": world_bbox,
                "is_net_flag": is_net_flag,
                "net_flag_kind": net_flag_kind,
                "global_net_name": global_net,
                "is_drawing": is_drawing,
                "designator": (attr_map.get("Designator") or {}).get("value"),
                "device": dev_uuid,
                "device_title": device_title,
                "display": self.devices_meta.get(str(dev_uuid),{}).get("display"),
                "footprint": own_fp,
                "effective_footprint": effective_fp,
                "supplier_part": (attr_map.get("Supplier Part") or {}).get("value"),
                "convert_to_pcb": (attr_map.get("Convert to PCB") or {}).get("value"),
                "attrs": attr_map,
            })
        return components

    def get_wires(self) -> list[dict[str, Any]]:
        """解析图页内的全部 `WIRE` 组、所属 `LINE` 线段与 `NET` 属性。"""
        page_recs = self._sch_page_records()
        lines_by_group: dict[str, list[dict[str, Any]]] = {}
        net_attrs_by_parent: dict[str, list[dict[str, Any]]] = {}

        for rec in page_recs:
            if rec.record_type == "LINE" and isinstance(rec.payload, dict):
                grp = str(rec.payload.get("lineGroup", ""))
                if grp:
                    lines_by_group.setdefault(grp, []).append({
                        "id": rec.record_id,
                        "line_no": rec.line_no,
                        "startX": rec.payload.get("startX"),
                        "startY": rec.payload.get("startY"),
                        "endX": rec.payload.get("endX"),
                        "endY": rec.payload.get("endY"),
                    })
            elif rec.record_type == "ATTR" and isinstance(rec.payload, dict):
                if rec.payload.get("key") == "NET":
                    pid = str(rec.payload.get("parentId", ""))
                    if pid:
                        net_attrs_by_parent.setdefault(pid, []).append({
                            "id": rec.record_id,
                            "line_no": rec.line_no,
                            "value": rec.payload.get("value"),
                            "x": rec.payload.get("x"),
                            "y": rec.payload.get("y"),
                            "rotation": rec.payload.get("rotation"),
                            "payload": rec.payload,
                        })

        wires: list[dict[str, Any]] = []
        for rec in page_recs:
            if rec.record_type != "WIRE":
                continue
            wid = rec.record_id
            wires.append({
                "id": wid,
                "line_no": rec.line_no,
                "lines": lines_by_group.get(wid, []),
                "net_attrs": net_attrs_by_parent.get(wid, []),
            })
        return wires

    def remove_records_by_ids(self, ids: set[str]) -> int:
        """按图元 ID 标记删除记录，返回实际删除数量。"""
        count = 0
        for rec in self.records:
            if rec.doc_type == "SCH_PAGE" and not rec.deleted and rec.record_id in ids:
                rec.deleted = True
                count += 1
        return count

    def update_record_payload(
        self,
        record_id: str,
        updater: Callable[[dict[str, Any]], dict[str, Any]],
        doc_type: str = "SCH_PAGE",
    ) -> bool:
        """按图元 ID 更新对应记录的 payload 并标记为已修改。"""
        for rec in self.records:
            if rec.deleted or rec.record_id != record_id:
                continue
            if doc_type and rec.doc_type != doc_type:
                continue
            base = dict(rec.payload or {})
            rec.payload = updater(base)
            rec.modified = True
            return True
        return False
