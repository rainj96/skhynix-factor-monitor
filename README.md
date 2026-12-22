# SK海力士 (KRX: 000660 / Nasdaq: SKHY) 实证因子复盘与云端每日监控系统

面向 SK海力士近半年股价走势的**数据实锤驱动、保守估计**多因子分析与云端自动化每日复盘系统。

## 1. GitHub 开源技术栈选型与 2026 实测避坑

经过 2026 年底实测与交叉核验，本系统采用以下**零付费 API、轻量（云端运行 <60秒）**开源组合：

| 模块 | 采用方案 / GitHub 仓库 | 选用原因与 2026 避坑说明 |
|---|---|---|
| KRX 日线行情 | `FinanceData/FinanceDataReader` + Naver fchart XML | 免登录；规避 `sharebook-kr/pykrx` 在 2025–2026 年因 KRX 强制登录导致未鉴权接口大面积报错的问题 |
| 外资/机构筹码流向 | Naver Finance `frgn.naver` + `m.stock.naver.com` JSON | 免费获取每日外资/机构净买入股数、外资持股比例；并按零和恒等式推导散户+其他法人（含公司回购主体）流向 |
| 跨市场联动与 ADR 溢价 | `ranaroussi/yfinance`（单次批量拉取） | 同步拉取 `000660.KS`（双源交叉校验）、`SKHY`（纳斯达克 ADR）、`^KS11`、`^SOX`、`NVDA`、`MU`、`005930.KS`、`KRW=X` |
| 每日新闻与政策流 | `kurtmckee/feedparser`（Google News KR/EN RSS）+ Naver Stock News | 全球 IP 稳定可达、零 API Key，按确定性关键词规则透明分类（政策/地缘、HBM/AI、财报、资本开支、筹码、竞争对手） |
| 因子计算与实证 | `pandas` + `numpy` + `scipy` | 计算动量、放量倍数、外资连卖天数、SKHY ADR 溢价率、回购护盘期归因、Spearman Rank IC 与保守波动区间 |
| 易读交互图表 | `plotly/plotly.py` → 单文件 `docs/index.html` | 直接部署至 GitHub Pages，手机/电脑浏览器打开即看交互式 K 线、筹码图、事件复盘表和最新新闻 |

## 2. 项目目录结构

```text
.
├── .github/workflows/daily-skhynix-review.yml  # GitHub Actions 每日定时任务 + GitHub Pages 自动发布
├── Dockerfile                                  # 可选 Google Cloud Run Job (首尔 asia-northeast3) 容器
├── deploy/cloud_run_deploy.sh                  # 一键部署至 GCP Cloud Run + Cloud Scheduler 脚本
├── data/
│   ├── events_ledger.json                      # 经多源交叉验证的近半年重大财报/回购/政策事件账本
│   ├── raw/                                    # 每日自动抓取的原始行情、筹码、新闻与双源校验日志
│   └── processed/                              # 因子表、Rank IC、保守评分摘要与历史运行日志
├── docs/index.html                             # 交互式中文复盘看板（GitHub Pages 入口）
├── reports/daily_review_latest.md              # 最新每日复盘 Markdown 报告（可同步至 Google Docs）
└── src/
    ├── collectors/market_data.py               # 行情/筹码/ADR/新闻采集器
    ├── factors/factor_engine.py                # 量化因子、实证事件研究与保守情景模型
    ├── reports/build_report.py                 # Plotly 交互看板 + Markdown 报告生成器
    └── run_daily_pipeline.py                   # 单命令总入口
```

## 3. 本地一键运行

```bash
uv sync --python 3.11
uv run python -m src.run_daily_pipeline
```

## 4. 云端自动化部署（彻底摆脱本地开机限制）

### 方案 A：GitHub Actions + GitHub Pages（强烈推荐，免费、零运维）
1. 推送本仓库至你的 GitHub 账号；
2. 在仓库 Settings → Pages 中将 Source 设为 **GitHub Actions**；
3. `.github/workflows/daily-skhynix-review.yml` 将在**每个交易日北京时间 15:35（韩国收盘后 1 小时）**自动运行：抓取当日数据与新闻 → 计算因子复盘 → 提交归档 → 更新在线交互图表页面。

### 方案 B：Google Cloud Run Jobs（首尔节点 `asia-northeast3`）
若希望使用韩国本土 IP 彻底规避海外 IP 访问 Naver/DART 偶发限流，可直接运行 `deploy/cloud_run_deploy.sh`（每月免费额度充裕）。
