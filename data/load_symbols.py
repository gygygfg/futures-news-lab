"""品种配置读取工具: 全项目唯一的品种清单来源。

配置中心为 ``data/symbols.json``。任何脚本都不应再硬编码品种代码/名称,
统一通过本模块获取, 新增或停用品种只需改 JSON 中「是否纳入」开关。

用法::

    from load_symbols import load_symbols, symbol_codes, name_map, meta_map

    load_symbols()          # [{"symbol": "CU0", "品种名称": "沪铜", ...}, ...] 有序
    symbol_codes()          # ["CU0", "AL0", ...]
    name_map()              # {"CU0": "沪铜", ...}
    meta_map()              # {"CU0": {品种名称/交易所/交割对象主体/是否纳入}, ...}
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parent / "symbols.json"

META_KEYS = ("品种名称", "交易所", "交割对象主体", "是否纳入")


class SymbolConfigError(RuntimeError):
    """品种配置缺失/非法。"""


@lru_cache(maxsize=1)
def _load_raw() -> tuple[dict, ...]:
    if not CONFIG_PATH.exists():
        raise SymbolConfigError(f"品种配置不存在: {CONFIG_PATH}")
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:  # noqa: PERF203
        raise SymbolConfigError(f"品种配置 JSON 解析失败: {CONFIG_PATH}: {exc}") from exc

    items = data.get("symbols") if isinstance(data, dict) else data
    if not isinstance(items, list) or not items:
        raise SymbolConfigError(f"品种配置缺少非空 symbols 数组: {CONFIG_PATH}")

    seen: set[str] = set()
    out: list[dict] = []
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            raise SymbolConfigError(f"symbols[{i}] 不是对象")
        sym = str(item.get("symbol", "")).strip()
        if not sym:
            raise SymbolConfigError(f"symbols[{i}] 缺少 symbol")
        if sym in seen:
            raise SymbolConfigError(f"symbol 重复: {sym}")
        seen.add(sym)
        for key in META_KEYS:
            if key not in item:
                raise SymbolConfigError(f"{sym} 缺少字段「{key}」")
        out.append(
            {
                "symbol": sym,
                "品种名称": str(item["品种名称"]).strip(),
                "交易所": str(item["交易所"]).strip(),
                "交割对象主体": str(item["交割对象主体"]).strip(),
                "是否纳入": bool(item["是否纳入"]),
            }
        )
    return tuple(out)


def load_symbols(include_disabled: bool = False) -> list[dict]:
    """返回有序品种列表(默认仅「是否纳入」为 true 的品种)。"""
    return [dict(x) for x in _load_raw() if include_disabled or x["是否纳入"]]


def symbol_codes(include_disabled: bool = False) -> list[str]:
    """有序品种代码列表。"""
    return [x["symbol"] for x in load_symbols(include_disabled)]


def name_map(include_disabled: bool = False) -> dict[str, str]:
    """品种代码 -> 品种名称。"""
    return {x["symbol"]: x["品种名称"] for x in load_symbols(include_disabled)}


def meta_map(include_disabled: bool = False) -> dict[str, dict]:
    """品种代码 -> 元数据(品种名称/交易所/交割对象主体/是否纳入)。"""
    return {x["symbol"]: x for x in load_symbols(include_disabled)}


def assert_codes(actual: set[str] | list[str], what: str = "对象") -> None:
    """校验代码集合与配置完全一致(用于 news_db 关键词等)。"""
    expect = set(symbol_codes(include_disabled=True))
    got = set(actual)
    missing, extra = sorted(expect - got), sorted(got - expect)
    if missing or extra:
        raise SymbolConfigError(f"{what} 与 symbols.json 不一致: 缺少={missing} 多余={extra}")


if __name__ == "__main__":
    for s in load_symbols(include_disabled=True):
        flag = "" if s["是否纳入"] else "  [未纳入]"
        print(f"{s['symbol']:<5}{s['品种名称']:<8}{s['交易所']:<12}{s['交割对象主体']}{flag}")
    print(f"合计 {len(load_symbols())} 个纳入品种 / 配置共 {len(_load_raw())} 个")
