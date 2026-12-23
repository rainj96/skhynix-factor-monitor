# 项目进展同步日志 (PROGRESS.md)

> 用于本地持久化与云端同步，防止电脑休眠或随时关闭导致上下文丢失。

## 当前状态（2026-12-22 21:42 CST）

- [x] **阶段 1：4 路 Sub-Agent 并行交叉验证完成**
  - GitHub 开源工具栈核查：实测确认 `pykrx` 在 2025–2026 年因 KRX 强制登录出现未鉴权断点、Yahoo Finance 多标并发触发 429 限流；最终落地**100% 零付费 API、免鉴权、零 429 限流**的 Naver Finance（fchart + Mobile JSON + World Stock/Index + FX）+ Google News RSS 稳定架构。
  - SK 海力士近半年真实股价与四方资金核查：2026-06-22 至 2026-12-22（126 交易日），最高 **₩2,987,000**（2026-06-25），最低 **₩1,003,000**（2026-11-25），最新收盘 **₩1,170,000**（回撤 -60.83%）。精确反推出近半年四方累计筹码：**外资 -57.59 万亿韩元**、**其他法人(公司回购) +59.76 万亿韩元**（与公告 40万亿+20万亿=60万亿误差仅 0.4%）、**机构 -8.47 万亿韩元**、**散户 +6.30 万亿韩元**。
  - 财报、HBM4 与资本开支实锤核查：2026 Q2 营收 79.32万亿 / OP 60.54万亿 (OPM 76%)；Q3 营收 104.62万亿 / OP 83.33万亿 (OPM 80%) / 净现金 98.7万亿；2026 年股东回报超 100万亿；剔除高盛 2025 年旧闻与 Q2 铠侠 40万亿一次性收益口径陷阱。
  - 政府政策严格分级核查：区分已生效（韩国《半导体特别法》8/11、韩国版 AMPC 税改 12/2、BOK 三次加息至 3.25%、美国 BIS 12/18 47家实体清单）、已过会待签（S.6088 出口管制现代化法案 12/21、H.R.6207 12/16）、待续期（12/31 无锡/大连 2027 年度许可）及拟议调查（USTR 301 条款 11/25，拟征 15%-25%，2027/1/25 听证）。
- [x] **阶段 2：完整自动化管道、交互图表与云端部署配置完成**
  - 代码与配置均已写入本地仓库并完成首次 Git 提交。
  - `.github/workflows/daily-skhynix-review.yml`（每日收盘后自动运行并发布 GitHub Pages）与 `Dockerfile` + `deploy/cloud_run_deploy.sh`（可选 GCP 首尔节点 Cloud Run Job）就绪。
- [x] **阶段 3：真实数据全流程实跑验证通过**
  - 采集：240 天 OHLCV + 180 天四方筹码（双接口收盘偏差 `0.0000%`）+ 7 个全球联动标的（含纳斯达克 `SKHY` ADR 溢价 `+50.3%`）+ 125 条实时中英韩新闻，总耗时 37 秒。
  - 产出：`docs/index.html`（174KB 交互式中文复盘看板）、`reports/daily_review_latest.md`、`data/processed/factor_summary.json`。
  - 保守综合战术评分：**`-42.4 / 100`（防御偏空 / 左侧筑底观察）**。
- [x] **阶段 4：同步报告至 Google Drive，并部署至 GitHub Actions + GitHub Pages 完成线上定时任务实跑验证**
  - GitHub 仓库：`https://github.com/rainj96/skhynix-factor-monitor`
  - 在线交互式复盘网页（每日自动更新）：`https://rainj96.github.io/skhynix-factor-monitor/`
  - 首次云端实跑验收：`Run #51074572765`（耗时 36s，240天OHLCV + 180天四方筹码 + 7联动标的 + 125条实时新闻全部 `ok: true`，双接口偏差 `0.0%`）
  - 定时规则：每个交易日（周一至周五）北京时间 **15:35（韩国收盘后 1 小时）**自动运行，无需本地电脑开机。
- [x] **阶段 5：升级为多市场自进化金融 AI 框架（FinResearch OS）**
  - 项目级总规则：`AGENTS.md`（自动加载，强制实锤双源校验、反过拟合、跨任务复利记忆闭环）
  - 4 套模块化技能：`.agents/skills/`（`cn-ashare-research`、`cn-financial-report-audit`、`quant-validation-and-risk`、`knowledge-postmortem`）
  - 复利知识库：`knowledge/`（已预填 SK 海力士 6 条真实踩坑、8 个跨市场工具、3 条可评分预测账本与跨市场规律手册）
  - 样本外风控引擎：`src/framework/risk_engine.py`（强制 T+1、A股/韩股/美股真实税费滑点、波动率目标仓位与最大回撤熔断）
  - 本地 Stdio MCP Server：`mcp_server/fin_memory_mcp.py`（6 个结构化工具，已通过 `tests/test_framework.py` 全链路实测）

## 最新进展（2026-12-23 16:18 CST）

- [x] **阶段 6：落地大A + 07709.HK 聪明钱、券商一致预期与 OOS 回撤风控每日雷达**
  - 新增模块：`src/collectors/smart_money_monitor.py`、`src/reports/build_multi_market_report.py`，并集成进 `src/run_daily_pipeline.py`。
  - 实测接入（零付费、零验证码）：腾讯 `fqkline`（大A + 港股 `07709.HK`/`03096.HK`/`HSI`/`HSTECH`）、东财数据中心龙虎榜机构专用席位（90日净买额）、东财研报中心90日券商一致预期PE、港股通南向资金（修正百万港元单位口径）+ GitHub 开源量化模块（`Yang-Zhang`/`KER14`/`CHOP14`/`CMF20`/`WQ Alpha101`/`Qlib RSV20`）+ `risk_engine.py` 样本外风控。
  - 修复 `.github/workflows/daily-skhynix-review.yml`：拆分为 `build` 与 `deploy` 两个独立 job（带 `environment: github-pages`），消除 `deploy-pages@v4` 偶发 `Found 0 artifact(s)` 竞态报错；同步发布 `docs/smart_money.html` 与 `reports/smart_money_daily.md`。
  - 当日核心信号（2026-12-23 收盘）：`07709.HK` 右侧触发 `0/4`（继续持有 `03096.HK` 吃息等待）；大A 工商银行(`601398`) 守住 `MA60(8.68)` 且 `CMF20=+0.182` 继续作防守底仓；科技备选（`002371`/`300308`/`300604`）均亮 🔴 回避，`002979` 亮 🟡 观察（严禁 688）。
