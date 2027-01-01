"""Single-sheet preflight shared by all project repair entry points."""
from dataclasses import dataclass
import json
from pathlib import Path

from .esch2_parser import Esch2Document
from .sch_auditor import find_esch2_files


@dataclass(frozen=True)
class PageIdentity:
    path: Path
    uuid: str
    entry_bytes: bytes


def single_page_uuid(doc: Esch2Document) -> str:
    pages = [r for r in doc._sch_page_records() if r.record_type == "DOCHEAD"]
    if len(pages) != 1:
        raise ValueError("每个文件必须仅有一个 SCH_PAGE，缺页或多页请使用 audit")
    # Legacy, unindexed single sheets may have no UUID.
    uid = pages[0].payload.get("uuid", "")
    if not isinstance(uid, str):
        raise ValueError("图页 UUID 格式无效，请使用 audit")
    return uid


def require_single_page(entry: Path) -> PageIdentity:
    """Validate on-disk identity before external calls and again before replacing the page."""
    pages = find_esch2_files(entry)
    if len(pages) != 1 or list(entry.parent.glob("*.eprj3")) != [entry]:
        raise ValueError("自动修复仅支持一个工程入口、一个图页，多页请使用 audit")
    if any(p.is_symlink() or p.resolve() != p.absolute() for p in entry.parent.rglob("*")):
        raise ValueError("不自动修复包含目录链接或文件链接的工程")
    uid = single_page_uuid(Esch2Document.load(pages[0]))
    raw = entry.read_bytes()
    manifest = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(manifest, dict) or not isinstance(manifest.get("profile", {}), dict):
        raise ValueError("工程图页清单无效，请使用 audit")
    profile = manifest.get("profile", {})
    if "sheets" in profile:
        sheets = profile["sheets"]
        if (not uid.strip() or not isinstance(sheets, dict) or set(sheets) != {uid}
                or not isinstance(sheets[uid], dict) or sheets[uid].get("uuid", uid) != uid):
            raise ValueError("工程清单与单图页 UUID 不一致，缺页或多页请使用 audit")
    return PageIdentity(pages[0], uid, raw)
