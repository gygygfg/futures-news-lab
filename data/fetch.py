"""采集中国商品/金融期货主力连续合约数据(akshare/新浪源)。

品种清单来自 ``data/symbols.json``(单一来源), 新增/停用品种只改该文件。
- 日线: 默认取**全部可用历史**(RB/CU/AU 可回溯至 2005~2009, 其余至上市日), 可选 --start 截断
- 分钟: 5/15/30/60 四档; 免费源每档固定上限 1023 根 =>
  5分钟≈3周、15分钟≈2.5个月、30分钟≈4个月、60分钟≈8.5个月(属源端限制, 非数据缺失)
- 并发: ThreadPoolExecutor 按品种并发; 单品种失败重试后跳过, 不中断整体采集

数据质量: 数值化后剔除 空值/非正收盘/最高<最低/重复日期/零成交 等异常行。

输出:
- data/raw/daily/{symbol}.csv                   (date,open,high,low,close,volume,hold,settle)
- data/raw/{min5,min15,min30,hourly}/{symbol}.csv (date,open,high,low,close,volume,hold)
- data/metadata.json                            (每品种 日线/60分钟/30分钟/15分钟/5分钟 多粒度元数据)

用法:
  uv run python data/fetch.py                                  # 全部品种, 四档分钟
  uv run python data/fetch.py --periods 60                     # 只要日线 + 60分钟
  uv run python data/fetch.py --symbols I0,MA0 --periods 5,15   # 小范围试跑
  uv run python data/fetch.py --start 2020-01-01                # 日线自 2020 起
"""

from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path

import akshare as ak
import pandas as pd

from load_symbols import load_symbols

RAW = Path(__file__).resolve().parent / "raw"

# 分钟粒度 -> 输出子目录(60 分钟沿用既有 hourly 目录名以兼容旧代码)
PERIOD_DIRS: dict[int, str] = {5: "min5", 15: "min15", 30: "min30", 60: "hourly"}
PERIOD_LABEL: dict[int, str] = {5: "5分钟", 15: "15分钟", 30: "30分钟", 60: "60分钟"}
DEFAULT_PERIODS = "5,15,30,60"

DAILY_HISTORY_YEARS = 0  # 0 = 全部可用历史(可由 --start 覆盖)


# ---------------- 抓取 ----------------

def _df_daily(symbol: str) -> pd.DataFrame:
    df = ak.futures_main_sina(symbol=symbol)
    df = df.rename(columns={
        "日期": "date",
        "开盘价": "open",
        "最高价": "high",
        "最低价": "low",
        "收盘价": "close",
        "成交量": "volume",
        "持仓量": "hold",
        "动态结算价": "settle",
    })
    df["date"] = pd.to_datetime(df["date"])
    keep = ["date", "open", "high", "low", "close", "volume", "hold", "settle"]
    return df[keep].sort_values("date").reset_index(drop=True)


def _df_minute(symbol: str, period: int) -> pd.DataFrame:
    df = ak.futures_zh_minute_sina(symbol=symbol, period=str(period))
    df = df.rename(columns={"datetime": "date"})
    df["date"] = pd.to_datetime(df["date"])
    cols = ["date", "open", "high", "low", "close", "volume", "hold"]
    cols = [c for c in cols if c in df.columns]
    return df[cols].sort_values("date").reset_index(drop=True)


def _retry(fn, attempts: int = 3, base_sleep: float = 1.0):
    """网络请求重试: 指数退避, 全部失败后抛出最后一次异常。"""
    last: Exception | None = None
    for i in range(attempts):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001
            last = exc
            if i + 1 < attempts:
                time.sleep(base_sleep * (i + 1))
    assert last is not None
    raise last


# ---------------- 清洗 ----------------

def _clean(df: pd.DataFrame, drop_zero_volume: bool = False) -> tuple[pd.DataFrame, dict]:
    """清洗并校验: 返回(清洗后数据, 质量统计)。兼容日线(含 settle)与分钟(无 settle)。"""
    raw_n = len(df)
    cols = [c for c in ("open", "high", "low", "close", "volume", "hold", "settle") if c in df.columns]
    for col in cols:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    bad_ohlc = df[["open", "high", "low", "close"]].isna().any(axis=1)
    nonpos = (df["close"] <= 0) | (df["high"] < df["low"]) | (df["low"] <= 0)
    df = df[~bad_ohlc & ~nonpos]
    dup = df["date"].duplicated(keep="last")
    df = df[~dup]
    zero_vol = 0
    if drop_zero_volume and "volume" in df.columns:
        zv = df["volume"].fillna(0) <= 0
        zero_vol = int(zv.sum())
        df = df[~zv]

    df = df.sort_values("date").reset_index(drop=True)
    for col in ("volume", "hold"):
        if col in df.columns:
            df[col] = df[col].fillna(0).astype("int64")
    quality = {
        "原始行数": raw_n,
        "剔除_空值或异常价": int((bad_ohlc | nonpos).sum()),
        "剔除_重复日期": int(dup.sum()),
        "剔除_零成交": zero_vol,
        "有效行数": int(len(df)),
    }
    return df, quality


# ---------------- 落盘 ----------------

def _write_daily(symbol: str, daily_dir: Path, cutoff: date | None) -> dict:
    raw = _retry(lambda: _df_daily(symbol))
    d, quality = _clean(raw, drop_zero_volume=True)
    if cutoff is not None:
        d = d[d["date"].dt.date >= cutoff].reset_index(drop=True)
    if d.empty:
        raise ValueError("清洗后无有效日线数据")
    d.to_csv(daily_dir / f"{symbol}.csv", index=False)
    return {
        "精度": "1天",
        "时间跨度": f"{d['date'].iloc[0].date()} ~ {d['date'].iloc[-1].date()}",
        "样本量": int(len(d)),
        "数据质量": quality,
    }


def _write_minute(symbol: str, period: int, out_dir: Path) -> dict:
    raw = _retry(lambda: _df_minute(symbol, period))
    d, quality = _clean(raw)
    if d.empty:
        raise ValueError("清洗后无有效分钟数据")
    d.to_csv(out_dir / f"{symbol}.csv", index=False)
    return {
        "精度": PERIOD_LABEL[period],
        "时间跨度": f"{d['date'].iloc[0]} ~ {d['date'].iloc[-1]}",
        "样本量": int(len(d)),
        "数据质量": quality,
    }


def collect_symbol(symbol: str, meta: dict, periods: list[int],
                   daily_dir: Path, minute_dirs: dict[int, Path],
                   cutoff: date | None) -> dict:
    """采集单个品种的日线与各档分钟数据; 任一粒度失败仅记录错误, 不影响其它粒度。"""
    result: dict = {
        "品种名称": meta["品种名称"],
        "交易所": meta["交易所"],
        "交割对象主体": meta["交割对象主体"],
        "是否纳入": meta["是否纳入"],
        "主力连续合约": symbol,
    }

    try:
        dm = _write_daily(symbol, daily_dir, cutoff)
        q = dm["数据质量"]
        print(f"[{symbol}] 日线 {dm['样本量']} ({dm['时间跨度']}) "
              f"清洗: -{q['剔除_空值或异常价']}/-{q['剔除_重复日期']}/-{q['剔除_零成交']}", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[{symbol}] ! 日线失败: {type(exc).__name__}: {exc}", flush=True)
        dm = {"精度": "1天", "时间跨度": "N/A", "样本量": 0, "错误": f"{type(exc).__name__}: {exc}"}
    result["日线"] = dm

    # 分钟粒度按 60/30/15/5 的直观顺序输出元数据
    got: dict[int, dict] = {}
    for period in periods:
        try:
            mm = _write_minute(symbol, period, minute_dirs[period])
            print(f"[{symbol}] {PERIOD_LABEL[period]} {mm['样本量']} ({mm['时间跨度']})", flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f"[{symbol}] ! {PERIOD_LABEL[period]}失败: {type(exc).__name__}: {exc}", flush=True)
            mm = {"精度": PERIOD_LABEL[period], "时间跨度": "N/A", "样本量": 0,
                  "错误": f"{type(exc).__name__}: {exc}"}
        got[period] = mm
    for period in sorted(got, reverse=True):
        result[PERIOD_LABEL[period]] = got[period]
    return result


def main() -> None:
    p = argparse.ArgumentParser(description="采集期货主力连续数据(品种来自 data/symbols.json)")
    p.add_argument("--start", default=None, help="日线起始日期 YYYY-MM-DD(默认全部可用历史)")
    p.add_argument("--years", type=int, default=DAILY_HISTORY_YEARS,
                   help="日线保留年数(0=全部; 与 --start 同时给出时以 --start 为准)")
    p.add_argument("--periods", default=DEFAULT_PERIODS,
                   help=f"分钟粒度, 逗号分隔, 可选 5/15/30/60 (默认 {DEFAULT_PERIODS})")
    p.add_argument("--symbols", default=None,
                   help="只采集指定品种(逗号分隔, 如 I0,MA0); 默认采集 symbols.json 全部纳入品种")
    p.add_argument("--workers", type=int, default=6, help="并发品种数(默认 6)")
    args = p.parse_args()

    cutoff = date.fromisoformat(args.start) if args.start else (
        date(date.today().year - args.years, 1, 1) if args.years > 0 else None
    )

    periods = sorted({int(x) for x in args.periods.split(",") if x.strip()}, reverse=False)
    bad = [x for x in periods if x not in PERIOD_DIRS]
    if bad:
        p.error(f"不支持的分钟粒度 {bad}; 可选 {sorted(PERIOD_DIRS)}")

    symbols = load_symbols()
    if args.symbols:
        want = [s.strip() for s in args.symbols.split(",") if s.strip()]
        by_code = {s["symbol"]: s for s in load_symbols(include_disabled=True)}
        unknown = [w for w in want if w not in by_code]
        if unknown:
            p.error(f"未知品种 {unknown}; 见 data/symbols.json")
        symbols = [by_code[w] for w in want]

    daily_dir = RAW / "daily"
    daily_dir.mkdir(parents=True, exist_ok=True)
    minute_dirs = {period: RAW / PERIOD_DIRS[period] for period in periods}
    for d in minute_dirs.values():
        d.mkdir(parents=True, exist_ok=True)

    print(f"[fetch] 品种 {len(symbols)} 个 | 分钟粒度 {periods} | 并发 {args.workers} | 日线截止 {cutoff or '全历史'}")

    results: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
        futures = {
            ex.submit(collect_symbol, s["symbol"], s, periods, daily_dir, minute_dirs, cutoff): s["symbol"]
            for s in symbols
        }
        for fut in as_completed(futures):
            symbol = futures[fut]
            try:
                results[symbol] = fut.result()
            except Exception as exc:  # noqa: BLE001  (collect_symbol 内部已捕获, 此处兜底)
                print(f"[{symbol}] ! 采集异常: {type(exc).__name__}: {exc}", flush=True)

    # 按配置顺序组装 metadata, 保证产物稳定可 diff
    metadata = {s["symbol"]: results[s["symbol"]] for s in symbols if s["symbol"] in results}
    meta_path = RAW.parent / "metadata.json"
    meta_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"[done] metadata -> {meta_path}")
    labels = ["日线", *[PERIOD_LABEL[p] for p in sorted(periods, reverse=True)]]
    print("  " + f"{'品种':<6}" + "".join(f"{lb:>22}" for lb in labels))
    for symbol, m in metadata.items():
        cells = []
        for lb in labels:
            seg = m.get(lb, {})
            cells.append(f"{seg.get('样本量', 0)}({seg.get('时间跨度', 'N/A')})")
        print("  " + f"{symbol:<6}" + "".join(f"{c:>22}" for c in cells))

    empty = [s for s, m in metadata.items() if m.get("日线", {}).get("样本量", 0) == 0]
    if empty:
        print(f"[warn] 日线为空的品种: {empty}")
    print(f"[done] 成功 {len(metadata)}/{len(symbols)} 个品种")


if __name__ == "__main__":
    main()
