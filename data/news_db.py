"""新闻库(SQLite)与品种关联工具。

表 news:
  id           TEXT PK  (source+dt+title 的哈希)
  source       TEXT     来源
  dt           TEXT     ISO 时间
  title        TEXT
  content      TEXT
  url          TEXT
  symbols      TEXT     逗号分隔的相关品种代码(可空)
  sentiment    REAL     自建embedding情感分[-1,1](可空)
  collected_at TEXT

表 sentiment_daily (处理后缓存):
  date   TEXT
  symbol TEXT
  n      INTEGER  当日该品种相关新闻数
  sent   REAL     当日该品种平均情感
  PRIMARY KEY(date, symbol)
"""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
NEWS_DIR = PROJ / "data" / "news"
NEWS_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = NEWS_DIR / "news.db"

# 品种 -> 关联关键词(命中即关联)。keys 必须与 data/symbols.json 完全一致(见 validate_keywords)。
# 同类品种刻意区分, 避免新闻被单一品种独占:
#   CU0(沪铜) / BC0(国际铜) ; SC0(原油) / LU0(低硫燃油) ; RB0(螺纹) / HC0(热卷)
SYMBOL_KEYWORDS: dict[str, list[str]] = {
    # ---- 上海期货交易所 ----
    "CU0": ["铜", "沪铜", "铜价", "电解铜", "铜矿", "精炼铜", "铜精矿", "伦铜", "铜材", "铜库存", "有色金属"],
    "AL0": ["沪铝", "铝价", "电解铝", "氧化铝", "铝锭", "铝土矿", "铝材", "铝库存"],
    "ZN0": ["沪锌", "锌价", "锌锭", "锌矿", "镀锌", "锌库存"],
    "NI0": ["沪镍", "镍价", "镍矿", "电解镍", "镍铁", "镍库存"],
    "SN0": ["沪锡", "锡价", "锡锭", "锡矿", "焊锡"],
    "AU0": ["黄金", "金价", "沪金", "贵金属", "美联储", "加息", "降息", "美元指数", "避险",
            "实际利率", "非农", "通胀", "央行购金"],
    "AG0": ["白银", "银价", "沪银", "金银比", "光伏银浆"],
    "RB0": ["螺纹钢", "钢材", "钢价", "钢铁", "钢厂", "高炉", "粗钢", "限产", "钢厂利润",
            "地产", "房地产", "基建", "建筑钢材"],
    "HC0": ["热卷", "热轧", "热轧卷板", "卷板", "冷轧", "板材"],
    "SS0": ["不锈钢", "304不锈钢", "铬铁", "不锈钢价格"],
    "BU0": ["沥青", "石油沥青", "道路沥青", "沥青价格"],
    "RU0": ["天然橡胶", "沪胶", "橡胶", "轮胎", "胶价", "泰国胶"],
    # ---- 上海国际能源交易中心 ----
    "SC0": ["原油", "油价", "OPEC", "欧佩克", "减产", "增产", "石油", "汽油", "柴油", "炼油",
            "页岩油", "布伦特", "WTI", "能源"],
    "LU0": ["低硫燃料油", "低硫燃油", "船用燃料油", "高硫燃料油", "保税船燃"],
    "NR0": ["20号胶", "20号标胶", "TSR20", "标胶"],
    "BC0": ["国际铜", "保税铜", "INE铜", "国际铜价"],
    # ---- 大连商品交易所 ----
    "I0": ["铁矿石", "铁矿", "普氏指数", "铁水", "疏港", "澳矿", "巴西矿", "铁矿石港口库存"],
    "J0": ["焦炭", "冶金焦", "焦化", "焦企"],
    "JM0": ["焦煤", "炼焦煤", "主焦煤"],
    "M0": ["豆粕", "大豆压榨", "压榨利润", "豆粕库存", "饲料"],
    "Y0": ["豆油", "大豆油", "豆棕价差", "油脂"],
    "P0": ["棕榈油", "马棕", "棕油", "MPOB"],
    "C0": ["玉米", "玉米淀粉", "深加工", "饲用玉米"],
    "L0": ["LLDPE", "线性低密度聚乙烯", "聚乙烯", "塑料"],
    "PP0": ["聚丙烯", "拉丝", "丙烯", "粒料"],
    "V0": ["PVC", "聚氯乙烯", "电石", "型材", "管材"],
    "EG0": ["乙二醇", "MEG", "煤制乙二醇"],
    "PG0": ["液化石油气", "LPG", "液化气", "丙烷", "丁烷", "民用气"],
    # ---- 郑州商品交易所 ----
    "TA0": ["PTA", "精对苯二甲酸", "聚酯", "涤纶"],
    "MA0": ["甲醇", "煤制甲醇", "甲醇制烯烃", "甲醇价格"],
    "FG0": ["浮法玻璃", "玻璃价格", "玻璃库存", "地产竣工", "玻璃"],
    "SA0": ["纯碱", "重碱", "轻碱", "纯碱价格", "光伏玻璃"],
    "SR0": ["白糖", "食糖", "糖价", "甘蔗", "甜菜", "原糖", "巴西糖"],
    "CF0": ["棉花", "棉价", "郑棉", "皮棉", "籽棉", "新疆棉"],
    "RM0": ["菜粕", "菜籽粕", "菜籽", "水产饲料"],
    "OI0": ["菜油", "菜籽油", "四级菜油", "菜籽压榨"],
    "UR0": ["尿素", "尿素价格", "复合肥", "氮肥"],
    # ---- 中国金融期货交易所 ----
    "IF0": ["沪深300", "股指", "股市", "A股", "大盘", "上证指数", "股票", "权益市场", "北向资金"],
    "IH0": ["上证50", "大盘蓝筹", "银行股", "保险股", "权重股"],
    "IC0": ["中证500", "中小盘"],
    "IM0": ["中证1000", "小盘股"],
    "T0": ["10年国债", "十年期国债", "国债期货", "国债收益率", "长端利率", "债券", "收益率",
           "利率", "央行", "降准", "降息", "MLF", "LPR", "公开市场操作", "货币政策", "资金面", "流动性"],
    "TF0": ["5年国债", "五年期国债", "中期国债", "中端利率", "国债招标", "国债期货"],
    "TS0": ["2年国债", "两年期国债", "短端利率", "资金利率", "存单利率", "国债期货"],
    # ---- 广州期货交易所 ----
    "SI0": ["工业硅", "硅价", "多晶硅", "硅料", "有机硅"],
    "LC0": ["碳酸锂", "锂价", "锂矿", "锂盐", "盐湖提锂", "正极材料"],
}


def validate_keywords() -> None:
    """校验关键词表与 data/symbols.json 完全一致(避免新增品种漏配关键词)。"""
    from load_symbols import assert_codes

    assert_codes(set(SYMBOL_KEYWORDS), "news_db.SYMBOL_KEYWORDS")
    empty = [k for k, v in SYMBOL_KEYWORDS.items() if not v]
    if empty:
        raise ValueError(f"以下品种关键词为空: {empty}")


validate_keywords()

# 来源元数据: kind=article 为可读文章/快讯, structured 为结构化文本, video 为视频/回放(采集时丢弃)
SOURCE_META: dict[str, dict[str, str]] = {
    "财联社": {"home": "https://www.cls.cn/telegraph", "kind": "article"},
    "东方财富": {"home": "https://kuaixun.eastmoney.com/", "kind": "article"},
    "同花顺": {"home": "https://news.10jqka.com.cn/realtimenews.html", "kind": "article"},
    "新浪财经": {"home": "https://finance.sina.com.cn/7x24/", "kind": "article"},
    "上海金属网": {"home": "https://www.shmet.com/", "kind": "article"},
    "财经早餐": {"home": "https://finance.eastmoney.com/", "kind": "article"},
    "富途牛牛": {"home": "https://news.futunn.com/main", "kind": "article"},
    "财新网": {"home": "https://www.caixin.com/", "kind": "article"},
    "华尔街见闻": {"home": "https://wallstreetcn.com/live/global", "kind": "article"},
    "金十数据": {"home": "https://www.jin10.com/", "kind": "article"},
    "经济日历": {"home": "https://data.eastmoney.com/cjsj/", "kind": "structured"},
    "华尔街见闻日历": {"home": "https://wallstreetcn.com/calendar", "kind": "structured"},
    "新闻联播文字稿": {"home": "https://tv.cctv.com/lm/xwlb/", "kind": "article"},
    "新闻联播": {"home": "https://tv.cctv.com/lm/xwlb/", "kind": "video"},
}

# 标题命中即视为视频/直播/回放类(无法快速看出主体内容), 采集时丢弃
VIDEO_MARKERS = ("新闻联播", "联播", "视频", "直播", "回放", "完整版", "纪录片", "微视频",
                 "长视频", "实况", "录像", "发布会回放", "全程回顾")


def is_readable(title: str, content: str = "") -> bool:
    """可读性过滤: 丢弃视频/直播/回放标题, 以及正文过短(无法快速看出主体)的条目。"""
    t = (title or "").strip()
    c = (content or "").strip()
    if any(m in t for m in VIDEO_MARKERS):
        return False
    if len(t) < 6 and len(c) < 20:
        return False
    return True


SCHEMA = """
CREATE TABLE IF NOT EXISTS news (
    id           TEXT PRIMARY KEY,
    source       TEXT,
    dt           TEXT,
    title        TEXT,
    content      TEXT,
    url          TEXT,
    symbols      TEXT,
    sentiment    REAL,
    collected_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_news_dt ON news(dt);
CREATE INDEX IF NOT EXISTS idx_news_symbols ON news(symbols);
CREATE TABLE IF NOT EXISTS sentiment_daily (
    date   TEXT,
    symbol TEXT,
    n      INTEGER,
    sent   REAL,
    PRIMARY KEY (date, symbol)
);
CREATE INDEX IF NOT EXISTS idx_sent_daily_symbol ON sentiment_daily(symbol);
"""


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)
    return conn


def make_id(source: str, dt: str, title: str) -> str:
    return hashlib.md5(f"{source}|{dt}|{title}".encode("utf-8")).hexdigest()


def tag_symbols(text: str) -> str:
    hits = [sym for sym, kws in SYMBOL_KEYWORDS.items() if any(k in text for k in kws)]
    return ",".join(hits)


def upsert(conn: sqlite3.Connection, rows: list[dict | None]) -> int:
    """插入去重(自动丢弃可读性过滤后的 None), 返回新增条数。"""
    rows = [r for r in rows if r]
    if not rows:
        return 0
    before = conn.execute("SELECT COUNT(*) FROM news").fetchone()[0]
    conn.executemany(
        """INSERT OR IGNORE INTO news
           (id, source, dt, title, content, url, symbols, sentiment, collected_at)
           VALUES (:id, :source, :dt, :title, :content, :url, :symbols, NULL, :collected_at)""",
        rows,
    )
    conn.commit()
    after = conn.execute("SELECT COUNT(*) FROM news").fetchone()[0]
    return after - before


def build_row(source: str, dt: str, title: str, content: str, url: str = "") -> dict | None:
    """构造待入库行; 不可读(视频/回放/过短)返回 None。"""
    if not is_readable(title, content):
        return None
    text = f"{title} {content}"
    return {
        "id": make_id(source, dt, title),
        "source": source,
        "dt": dt,
        "title": title.strip(),
        "content": (content or "").strip(),
        "url": url or "",
        "symbols": tag_symbols(text),
        "collected_at": datetime.now().isoformat(timespec="seconds"),
    }


def purge_non_readable(conn: sqlite3.Connection) -> int:
    """删除已入库的视频/回放类来源(如新闻联播)条目。"""
    removed = 0
    for src, meta in SOURCE_META.items():
        if meta["kind"] == "video":
            removed += conn.execute("DELETE FROM news WHERE source=?", (src,)).rowcount
    conn.commit()
    return removed


def retag_all(conn: sqlite3.Connection) -> dict:
    """按当前 SYMBOL_KEYWORDS 为全部历史新闻重新打品种标签。

    关键词表扩容(如新增几十个品种)后必须执行一次, 否则历史新闻仍只带旧品种标签,
    新品种在 sentiment_daily 中无数据。本操作不改动 sentiment 字段。
    """
    rows = conn.execute("SELECT id, title, content FROM news").fetchall()
    changed = 0
    for nid, title, content in rows:
        new = tag_symbols(f"{title or ''} {content or ''}")
        cur = conn.execute(
            "UPDATE news SET symbols=? WHERE id=? AND COALESCE(symbols,'') != ?", (new, nid, new)
        )
        changed += max(cur.rowcount, 0)
    conn.commit()
    return {"total": len(rows), "changed": changed}


def rebuild_sentiment_cache(conn: sqlite3.Connection) -> int:
    """重建"处理后缓存" sentiment_daily: 按品种/日期聚合已打分新闻情感。

    影响分析与词云仅读取该缓存做聚合, 避免每次全量扫描 news 表。
    """
    conn.executescript("DELETE FROM sentiment_daily;")
    # 一条新闻可关联多个品种, 需按逗号拆分展开
    cur = conn.execute(
        "SELECT substr(dt,1,10) AS date, symbols, sentiment FROM news "
        "WHERE sentiment IS NOT NULL AND symbols != '' AND dt >= '2000-01-01'"
    )
    agg: dict[tuple[str, str], list[float]] = {}
    for date, symbols, sent in cur:
        for sym in str(symbols).split(","):
            sym = sym.strip()
            if not sym:
                continue
            agg.setdefault((date, sym), []).append(float(sent))
    conn.executemany(
        "INSERT OR REPLACE INTO sentiment_daily(date, symbol, n, sent) VALUES (?,?,?,?)",
        [(d, s, len(v), sum(v) / len(v)) for (d, s), v in agg.items()],
    )
    conn.commit()
    return len(agg)


def stats(conn: sqlite3.Connection) -> None:
    total = conn.execute("SELECT COUNT(*) FROM news").fetchone()[0]
    tagged = conn.execute("SELECT COUNT(*) FROM news WHERE symbols != ''").fetchone()[0]
    scored = conn.execute("SELECT COUNT(*) FROM news WHERE sentiment IS NOT NULL").fetchone()[0]
    print(f"[news.db] 总数={total} 已关联品种={tagged} 已情感打分={scored}")
    for src, n in conn.execute("SELECT source, COUNT(*) FROM news GROUP BY source ORDER BY 2 DESC"):
        print(f"    {src:<20} {n}")


if __name__ == "__main__":
    import sys

    conn = connect()
    if len(sys.argv) > 1 and sys.argv[1] == "retag":
        r = retag_all(conn)
        print(f"[retag] 重打品种标签: 变动 {r['changed']}/{r['total']} 条")
        n = rebuild_sentiment_cache(conn)
        print(f"[retag] sentiment_daily 重建 {n} 条(品种×日期)")
        stats(conn)
        from collections import Counter

        from load_symbols import load_symbols

        cnt: Counter = Counter()
        for (symbols,) in conn.execute(
            "SELECT symbols FROM news WHERE sentiment IS NOT NULL AND symbols != ''"
        ):
            for s in str(symbols).split(","):
                if s.strip():
                    cnt[s.strip()] += 1
        print("  各品种关联新闻数(已打分):")
        for item in load_symbols():
            sym, name = item["symbol"], item["品种名称"]
            print(f"    {name:<8}{sym:<5}{cnt.get(sym, 0):>6}")
    else:
        stats(conn)
