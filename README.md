# OKX_Boost

一个偏实战的数据项目：
- 只筛选 **0.85x 且有额外加成（50%优先，20%其次）** 的候选交易对
- 拉取流动性与24h成交量，过滤低质量池
- 根据本地一周 gas 快照给出各链低费时段
- 生成 Markdown 总结报告

> 注意：项目默认做 **合规优化**（提高有效成交、降低磨损），不包含绕过风控、多号、伪造交易行为。

## 目录

- `config/wallet.yaml`：你的资金与筛选参数
- `data/okx_boost_ranking.csv`：OKX Boost 排行导出的代币列表（手工/脚本填充）
- `data/gas_snapshots.csv`：7天 gas 快照（用于低费时段统计）
- `reports/`：生成的报告

## 快速开始（uv）

```bash
cd OKX_Boost
uv venv
source .venv/bin/activate
uv pip install -e .
cp data/okx_boost_ranking_template.csv data/okx_boost_ranking.csv
# 编辑 data/okx_boost_ranking.csv，填入候选token
okx-boost
```

## 标准流水线（推荐）

```bash
cd /home/howie-ubuntu-wsl/projects/OKX_Boost

# 1) 抓取 Boost 榜单分页数据
uv run okx-boost-monitor --headless --start-page 1 --end-page 5

# 2) 将最新抓取结果标准化为 ranking.csv
uv run okx-boost-build-ranking

# 3) 批量查询 token group 并回写 group 列
uv run okx-boost-group-check --update-ranking

# 4) 生成统一 run 报告（json/csv/md）
uv run okx-boost

# 5) 运行 Dune 五个实用查询（参与人数/链分布/市场份额/成本/大盘活跃）
set -a; source ~/.secrets/dune.env; set +a
uv run okx-boost-dune-queries
```

或一键执行全流程：

```bash
uv run okx-boost-run-all --headless --start-page 1 --end-page 5
```

## 标准化输出格式（便于后续读取）

每次 `okx-boost` 运行会生成：

- `data/runs/<run_id>/report.json`（主报告，机器可读）
- `data/runs/<run_id>/recommendations.csv`（推荐清单，表格可读）
- `reports/report_<run_id>.md`（人类阅读）
- `data/runs/latest.json`（最新一次输出指针）

`report.json` 主结构：

- `meta`: run_id、生成时间、来源文件、过滤条件
- `summary`: 各阶段数量统计
- `recommendations`: 最终推荐（symbol/quote、bonus、group、token_ca、liq、vol 等）
- `gas_windows`: 低 gas 时段

## 数据字段要求

`data/okx_boost_ranking.csv` 列：

- `symbol`
- `chain`
- `address`
- `group` (1/2/other)
- `bonus_percent` (50/20/0)
- `in_boost_ranking_since` (YYYY-MM-DD)
- `multiplier` (只保留0.85)

`data/gas_snapshots.csv` 列：

- `chain`
- `timestamp_iso`（ISO时间）
- `fee_native`

## 新功能：Boost 榜单新币监控（基于前端 Network）

已内置 `okx-boost-monitor`：
- 打开 OKX Boost 首页 + `https://web3.okx.com/token?ct=boost&page=N`（支持分页）
- 自动捕获 URL 中含 `boost/x-launch/x-campaign/ranking/ct=boost` 的 JSON 请求
- 重点解析 `advanced/ranking/content` 响应（含 symbol/chain/address，及 `dexBoost` 标签加成）
- 与历史 `seen_tokens.json` 对比，输出新出现的 token

### 使用方式

```bash
cd /home/howie-ubuntu-wsl/projects/OKX_Boost
uv run okx-boost-monitor
```

首次建议非 headless（默认）运行并完成登录。会话保存在：
- `.playwright_okx_profile/`

输出目录：
- `data/boost_monitor/captured_endpoints_*.json`
- `data/boost_monitor/captured_tokens_*.json`
- `data/boost_monitor/new_tokens_*.json`
- `data/boost_monitor/seen_tokens.json`

可选参数：

```bash
uv run okx-boost-monitor --headless --timeout-ms 60000
uv run okx-boost-monitor --channel chrome --headless
uv run okx-boost-monitor --headless --start-page 1 --end-page 5
```

如果在 WSL/Ubuntu 报错缺少 `libnspr4.so` / `libnss3`，先安装系统依赖：

```bash
sudo apt-get update && sudo apt-get install -y libnspr4 libnss3
```

## 新功能：批量查询 Group1/Group2/Other（按合约地址）

已内置 `okx-boost-group-check`：
- 读取 `data/okx_boost_ranking.csv`
- 过滤 `multiplier=0.85` 且 `bonus in (50,20)`
- 逐个调用：`/priapi/v1/dx/trade/multi/feeToken/search?tokenAddress=...`
- 产出查询结果 CSV，并可选择回写 `group` 列

命令：

```bash
cd /home/howie-ubuntu-wsl/projects/OKX_Boost
uv run okx-boost-group-check
# 回写 group 到 ranking.csv
uv run okx-boost-group-check --update-ranking
```

## 项目架构（重构后）

- `boost_monitor.py`：抓取 Boost 榜单（分页 + Network 接口解析）
- `ranking_build.py`：把抓取 JSON 统一转为 `okx_boost_ranking.csv`
- `group_lookup.py`：按 token 合约地址查询 `group1/group2/other`
- `data_sources.py`：市场数据与 group 查询适配层（DexScreener + OKX feeToken）
- `pipeline.py`：核心筛选逻辑（严格规则、分层挑选、组装 run report）
- `storage.py`：统一落盘（json/csv/md + latest 指针）
- `main.py`：运行入口（调用 pipeline + storage）
- `dune_queries.py`：执行 Dune 模板查询并输出时效性巡检报告
- `reporter.py`：报告渲染

## 建议接入（下一步）

### 1) OKX Boost 候选数据抓取
如果没有公开稳定 API，建议两条路：
- **Playwright**（推荐）登录后抓 Boost Ranking 页面数据（本仓库已实现基础监控器）
- 或 **Chrome DevTools + MCP** 抓页面 XHR 接口并反向结构化

### 2) Gas 数据自动化
可先从公开 API 汇总成 `gas_snapshots.csv`：
- Ethereum: Etherscan Gas Oracle（需 key）
- BSC: BscScan Gas Tracker（需 key）
- Arbitrum: Arbiscan（需 key）
- Polygon: Polygonscan（需 key）
- Solana: 可记录优先费/网络费估算（无统一官方 key）

## 你现在需要准备的 Key / 环境

### 必需（建议）
- `Playwright` 运行环境（用于抓 Boost 排行与活动加成）
- Chrome（如走 DevTools/MCP 方案）

### API Key（建议）
- `ETHERSCAN_API_KEY`
- `BSCSCAN_API_KEY`
- `ARBISCAN_API_KEY`
- `POLYGONSCAN_API_KEY`

按你的安全规范，放在：`~/.secrets/*.env`，不要写入仓库。
