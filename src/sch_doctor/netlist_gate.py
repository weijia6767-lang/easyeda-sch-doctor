"""Protel2 网表解析与电气等价门禁模块。"""

from __future__ import annotations

from collections import Counter
from typing import Any


def parse_protel2_netlist(text: str) -> dict[str, set[str]]:
    """将 Protel2 文本网表解析为 `{网络名: {引脚标识集合}}`。"""
    nets: dict[str, set[str]] = {}
    lines = (text or "").splitlines()
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i].strip()
        if line == "(":
            i += 1
            if i >= n:
                break
            net_name = lines[i].strip()
            pins: set[str] = set()
            i += 1
            while i < n and lines[i].strip() != ")":
                pin_line = lines[i].strip()
                if pin_line:
                    pin_token = pin_line.split()[0]
                    pins.add(pin_token)
                i += 1
            if net_name:
                nets.setdefault(net_name, set()).update(pins)
        i += 1
    return nets


def compare_netlists(before_text: str, after_text: str) -> dict[str, Any]:
    """对比修复前后的 Protel2 网表是否电气等价（允许匿名 `$` 网络重新编号）。"""
    before = parse_protel2_netlist(before_text)
    after = parse_protel2_netlist(after_text)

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

    equivalent = (not named_diffs) and (not anon_removed) and (not anon_added)
    return {
        "equivalent": equivalent,
        "named_diffs": named_diffs,
        "anon_removed": anon_removed,
        "anon_added": anon_added,
        "net_count_before": len(before),
        "net_count_after": len(after),
    }
