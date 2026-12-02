# futures-news-lab — 中国商品/金融期货数据与新闻情绪分析

一套适合量化演示/教学的期货数据采集与示例。

## 数据概要(akshare / 新浪源, 免费)

**品种清单以 `data/symbols.json` 为唯一来源**，当前纳入 **46 个活跃品种**（已剔除纤维板、胶合板、粳稻、强麦、晚籼稻、菜籽、早籼稻、粳米、线材等零成交/低流动性品种；停用某品种只需把「是否纳入」置 false）：

| 交易所 | 数量 | 品种(代码) |
|---|---|---|
| 上海期货交易所 | 12 | 沪铜CU0 沪铝AL0 沪锌ZN0 沪镍NI0 沪锡SN0 沪金AU0 沪银AG0 螺纹钢RB0 热卷HC0 不锈钢SS0 沥青BU0 橡胶RU0 |
| 上海国际能源交易中心 | 4 | 原油SC0 低硫燃油LU0 20号胶NR0 国际铜BC0 |
| 大连商品交易所 | 12 | 铁矿石I0 焦炭J0 焦煤JM0 豆粕M0 豆油Y0 棕榈油P0 玉米C0 塑料L0 聚丙烯PP0 PVC(V0) 乙二醇EG0 液化气PG0 |
| 郑州商品交易所 | 9 | PTA(TA0) 甲醇MA0 玻璃FG0 纯碱SA0 白糖SR0 棉花CF0 菜粕RM0 菜油OI0 尿素UR0 |
| 中国金融期货交易所 | 7 | 沪深300(IF0) 上证50(IH0) 中证500(IC0) 中证1000(IM0) 10年国债T0 5年国债TF0 2年国债TS0 |
| 广州期货交易所 | 2 | 工业硅SI0 碳酸锂LC0 |

- **日线** `data/raw/daily/{symbol}.csv`：`date,open,high,low,close,volume,hold,settle`
- **分钟** `data/raw/{min5,min15,min30,hourly}/{symbol}.csv`：`date,open,high,low,close,volume,hold`（无 `settle`）
  - 5分钟≈3周、15分钟≈2.5个月、30分钟≈4个月、60分钟≈8.5个月（免费源每档固定 1023 根上限）
- `data/metadata.json`：每品种 **日线 / 60分钟 / 30分钟 / 15分钟 / 5分钟** 五段元数据（精度 / 时间跨度 / 样本量 / **数据质量**）
- **周/月/年线**不单独落盘，由 `make_web.py` 从日线重采样生成（见下文「交互式网页」）
- 日线默认取**全部可用历史**（各品种回溯至上市日/最早可得日），可用 `--start YYYY-MM-DD`、`--years N`；分钟粒度用 `--periods`（默认 `5,15,30,60`）；试跑用 `--symbols`

## 真实性说明(重要)

- 日线使用**主力连续合约**(后缀`0`)，可覆盖多年；交割对象主体=品种本身。
- **数据质量**：采集时按数值化后剔除 空值/非正收盘/最高<最低/重复日期/零成交 等异常行，并在 `metadata.json` 记录剔除量，保证精度。
- **免费开源渠道的分钟级历史上限**(新浪`futures_zh_minute_sina`每档固定返回 1023 根)：5分钟≈3周、15分钟≈2.5个月、30分钟≈4个月、60分钟≈8.5个月。因此：
  - 跨期>1年 由**日线**承载；
  - 分钟级仅覆盖**近期窗口**，用于细粒度演示/特征工程。
- 若需更长的连续分钟数据，需付费源(如 tushare 积分接口)或交易所付费数据。

## 运行

```bash
uv sync
uv run python data/fetch.py                                    # 46 品种 × 日线 + 4 档分钟 -> data/raw/** 与 metadata.json
uv run python data/fetch.py --symbols I0,MA0 --periods 5,15    # 小范围试跑
uv run python data/demo.py                                     # 生成图表 data/demo/*.png + 收益率统计
uv run python data/make_web.py                                 # 生成 web/index.html + data.json + series/*.json
```

## 交互式网页

生成 `web/index.html`（内嵌 ECharts 与汇总指标；K线/收益序列按「品种 × 粒度」分片到 `web/series/`，前端按需加载，避免 HTML 体积随品种数线性膨胀）。打开方式：

```bash
python -m http.server 8000 -d web   # 或直接双击 index.html
# 浏览器访问 http://localhost:8000
```

**公网访问（已部署）**：<https://futures.bxsr.dpdns.org>

页面功能：
- 顶部切换 **品种**（46 个）与 **粒度**（日线 / 周线 / 月线 / 年线 / 60分钟 / 30分钟 / 15分钟 / 5分钟）。
  - 周/月/年线在 `make_web.py` 中由**日线重采样**得到（开盘=期内首价、最高、最低、收盘=期内末价、成交量=累计，日期标签取期内最后一个真实交易日），历史长度与日线一致，无需额外采集。
- KPI：样本量、年化波动率、最大回撤、偏度、峰度(超额)。
- 图表：K线 + 成交量、单期收益时序。
- **收益率分布图**：直方图叠加正态拟合，标注偏度/超额峰度（尖峰厚尾、尾部方向一目了然）。
- **数据统计表**：全部品种对比（样本、起始日、年化收益CAGR、年化波动、夏普、最大回撤、偏度、峰度、胜率、VaR95），点击行可切换品种。
- **数据下载**：纯前端生成 CSV，可下载当前品种 / 全部品种，或下载 `data.json`、`news_impact.json`、`news_wordcloud.json` 原始数据。

## 新闻情绪与影响分析

抓取期货相关新闻, 自建词向量模型量化情绪, 分析其对期货价格的影响。

```bash
# 采集
uv run python data/fetch_news.py live                                   # 实时快照
uv run python data/fetch_news.py backfill --start 2024-09-10 --end 2026-09-10 --workers 12
# 自建 embedding 情感(Word2Vec) -> 回写 news.db
uv run python data/news_embed.py            # 训练 + 全量打分
uv run python data/news_embed.py --score-only   # 仅给新条目打分(用已保存模型)
# 影响分析 -> web/news_impact.json
uv run python data/news_impact.py
```

- **新闻源**: 以**可读性高的文章/快讯**为准, 采集时自动过滤视频/直播/回放类(如新闻联播视频)。历史回填用 `news_economic_baidu`(经济日历)、`macro_info_ws`(华尔街见闻日历) + 文章源(财经早餐/财新网); 实时用财联社/东方财富/同花顺/新浪/上海金属网 + 文章源(东方财富财经早餐/富途牛牛/财新网/华尔街见闻/金十数据) + 新闻联播文字稿(`news_cctv`, 宏观/政策文本)。共 **14 个来源**(11 文章 + 2 结构化 + 1 已移除视频), 实际入库 13 个。
- **可读性过滤** (`news_db.is_readable`): 标题命中"视频/直播/回放/联播/完整版"等视频特征, 或正文过短的条目不入库; 已入库的视频类来源会被 `purge_non_readable` 清理。
- **存储**: `data/news/news.db`(SQLite), 字段含 source/dt/title/content/symbols(关联品种)/sentiment。
- **品种关联**: `news_db.SYMBOL_KEYWORDS` 覆盖全部 46 品种, 并与 `data/symbols.json` 在导入时严格校验一致; 关键词表扩容后执行一次 `uv run python data/news_db.py retag` 即可为历史新闻重打品种标签。
- **处理后缓存** (`news_db.sentiment_daily`): 按品种/日期聚合已打分情感; 影响分析与词云只读该缓存做聚合, 避免每次全量扫描。抓取侧对来源/日期做磁盘缓存(`data/news/cache/`), 大范围回填可断点续跑、重复运行秒回。
- **自建情感模型** (`data/news_embed.py`): 全语料训练 Word2Vec 词向量; 用金融多空种子词在向量空间构造"情感轴"; 每条新闻情感分 = cos(文档词向量均值, 情感轴) ∈ [-1,1]。
- **影响分析** (`data/news_impact.py`): **影响时效=2周**。解释变量为"近2周衰减加权情绪", 被解释变量为"未来2周(约10个交易日)累计收益"; 计算同期相关、次日相关、2周相关、宏观情绪相关、OLS(斜率/t/R²)与事件研究。相关/OLS 仅用**有新闻情绪**的交易日(避免被无新闻的历史日期稀释)。
- **显著相关日**: 定义 `|情绪|` 与 `|未来2周收益|` 同时处于该品种前 20% 的日期为"与收益率显著相关日"。
- **网页交互**: K线与单期收益图上以**橙色**标出显著相关日; 点击任一图的数据点, 会在"点击查看当日新闻"面板列出该日相关新闻(显著日显示全部新闻条目, 含摘要与来源链接)。
- **影响因素词云** (`data/news_wordcloud.py`): 按品种统计相关新闻关键词, 字号=出现频次、颜色=平均情绪(红偏多/蓝偏空)、悬停显示关联平均|未来2周收益|%; **点击某词弹出悬浮窗, 列出该关键词 Top 5 新闻链接**。输出 `web/news_wordcloud.json`。

### 定时任务 (systemd)
- `news-collect.timer` — 每 10 分钟: 抓实时新闻 → 增量打分 → 更新影响分析。
- `news-retrain.timer` — 每日 04:30: 重训 embedding 模型 → 全量打分 → 更新分析。
- 查看: `systemctl list-timers | grep news`; 日志: `journalctl -u news-collect.service -f`

> 说明: 免费实时新闻接口只返回当天快照, 历史由回填(经济日历/文章源)+ 定时累积构成。新闻影响时效设为 **2周**; 实证上新闻情绪对未来2周收益的线性相关仍接近 0(市场已部分定价), 属正常结果。

## 字段说明

- `volume` 成交量(手)；`hold` 持仓量(手)；`settle` 动态结算价(仅日线)。
- 分钟数据无 `settle` 列；各粒度历史窗口上限见上文"真实性说明"。
- 所有价格列已处理为数值；日期升序、无重复、无价格缺失(见 demo 校验输出)。
