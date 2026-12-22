"""Protel2 网表解析与电气等价门禁模块。"""

from __future__ import annotations

from collections import Counter
from typing import Any


def _parse(text: str) -> tuple[dict[str, set[str]], dict[str, list[str]]]:
    """拒绝残缺记录，防止两个失败的导出被当作相等。"""
    nets: dict[str, set[str]] = {}
    parts: dict[str, list[str]] = {}
    seen_pins: set[str] = set()
    if not isinstance(text, str) or not text.strip():
        raise ValueError("空网表")
    lines = [line.strip() for line in text.splitlines()]
    i = 1 if lines[0] == "PROTEL NETLIST 2.0" else 0
    while i < len(lines):
        token = lines[i]
        i += 1
        if not token:
            continue
        if token not in ("[", "("):
            raise ValueError("未知网表记录")
        end = "]" if token == "[" else ")"
        try:
            j = lines.index(end, i)
        except ValueError:
            raise ValueError("未闭合的网表记录") from None
        body = lines[i:j]
        i = j + 1
        if len(body) < 2 or not body[0] or any(v in {"[", "]", "(", ")"} for v in body):
            raise ValueError("空记录或嵌套记录")
        if token == "[":
            if (len(body) < 3 or body[0] != "DESIGNATOR" or not body[1]
                    or body[1] in parts or body[-1] != "*"):
                raise ValueError("器件记录不完整或位号重复")
            parts[body[1]] = body
            continue
        name = body[0]
        if name in nets:
            raise ValueError("重复网络")
        nets[name] = set()
        for line in body[1:]:
            pin = line.split()[0] if line else ""
            if "-" not in pin or not all(pin.rsplit("-", 1)) or pin in seen_pins:
                raise ValueError("无效或重复引脚")
            seen_pins.add(pin)
            nets[name].add(pin)
    if not nets:
        raise ValueError("未导出有效网络")
    return nets, parts


def parse_protel2_netlist(text: str) -> dict[str, set[str]]:
    return _parse(text)[0]


def compare_netlists(before_text: str, after_text: str) -> dict[str, Any]:
    """对比修复前后的 Protel2 网表是否电气等价（允许匿名 `$` 网络重新编号）。"""
    try:
        before, old_parts = _parse(before_text)
        after, new_parts = _parse(after_text)
    except ValueError as exc:
        return {"equivalent": False, "errors": [str(exc)], "named_diffs": [],
                "anon_removed": [], "anon_added": [], "net_count_before": None, "net_count_after": None}
    errors = [] if old_parts == new_parts else ["器件清单或属性发生变化"]

    before_named = {k: v for k, v in before.items() if not k.startswith("$")}
    after_named = {k: v for k, v in after.items() if not k.startswith("$")}

    named_diffs: list[dict[str, Any]] = []
    for net in sorted(set(before_named) | set(after_named)):
        b_pins = before_named.get(net, set())
        a_pins = after_named.get(net, set())
        if b_pins != a_pins:
            named_diffs.append({
                "net": net,
                "missing_in_after": sorted(b_pins - a_pins),
                "added_in_after": sorted(a_pins - b_pins),
            })

    before_anon_sigs = Counter(tuple(sorted(v)) for k, v in before.items() if k.startswith("$") and v)
    after_anon_sigs = Counter(tuple(sorted(v)) for k, v in after.items() if k.startswith("$") and v)

    anon_removed: list[list[str]] = []
    anon_added: list[list[str]] = []
    for sig, cnt in (before_anon_sigs - after_anon_sigs).items():
        for _ in range(cnt):
            anon_removed.append(list(sig))
    for sig, cnt in (after_anon_sigs - before_anon_sigs).items():
        for _ in range(cnt):
            anon_added.append(list(sig))

    equivalent = not errors and (not named_diffs) and (not anon_removed) and (not anon_added)
    return {
        "equivalent": equivalent,
        "errors": errors,
        "named_diffs": named_diffs,
        "anon_removed": anon_removed,
        "anon_added": anon_added,
        "net_count_before": len(before),
        "net_count_after": len(after),
    }
