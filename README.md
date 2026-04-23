# 全球供应链风险预测与移动端编程助手系统

基于 **AstrBot + MemOS + OpenClaw** 三大开源基座的智能工作流系统，覆盖两大核心场景：

| 场景 | 描述 |
|------|------|
| **供应链风险预测** | 多智能体协同监控航运与地缘政治，含港口滞留预测、EU ETS碳税、运河吃水限制 |
| **移动端编程助手** | 飞书/钉钉/微信对话即编程，沙盒安全执行，结果卡片回传 |

## 架构总览

```
飞书/钉钉/微信 → AstrBot 插件层 ──┬─→ 风险编排引擎 (FastAPI)
                    │             │          │
                    │             │     3 个 MCP Server
                    │             │   ┌──────┼──────┐
                    │             │  航运  新闻  运营智能
                    │             │   │    │    │
                    │             │  AIS  RSS  滞留/碳税/运河
                    │             │
                    │             └─→ mcp-python-interpreter ─→ OpenClaw 沙盒
                    │                       ▲                        ▲
                    │                       │ file:// pip index      │ cache RO
                    │                       │                        │
                    │             ┌─────────┴──────────┐            │
                    │             │ prefetch-cache     │────────────┘
                    │             │ (依赖预热 glue)    │
                    │             └────────▲───────────┘
                    │                      │ /collect (非阻塞)
                    └──────────────────────┘
                    │
                  MemOS 记忆
                    │
                  Neo4j + Qdrant
```

**依赖预热链路** (解决沙盒冷启动 import 缺失):
- coding_agent 提交代码前 → 非阻塞 POST `prefetch-cache:9100/collect`
- background_downloader 在 3-8am 批量下载 pip/apt/hf 到共享 volume
- mcp-python-interpreter 通过 `PIP_INDEX_URL=file://` 命中本地缓存,miss 走清华镜像 fallback

## 快速开始

### 1. 环境准备

```bash
cp .env.example .env
# 编辑 .env 填入 LLM API Key 和飞书凭证
```

### 2. 运行 Demo（仅供应链模块）

```bash
cd supply-chain-risk
pip install -e .
python -m uvicorn orchestrator.main:app --port 8200

# 另一个终端
bash scripts/demo.sh local
```

### 3. Docker 全栈部署

```bash
docker compose up -d
# 启动: orchestrator + python-interpreter + prefetch-cache + memos + neo4j + qdrant + astrbot
```

服务端口一览:

| 服务 | 端口 | 说明 |
|------|------|------|
| orchestrator | 8200 | FastAPI 编排引擎 |
| python-interpreter | 8102 | 代码执行 MCP |
| prefetch-cache | 9100 | 依赖预热 HTTP 收集器 |
| memos | 8001 | 记忆系统 |
| neo4j | 7474 / 7687 | 知识图谱 Web / Bolt |
| qdrant | 6333 / 6334 | 向量检索 REST / gRPC |
| astrbot | 9000 | Bot 平台 Web |

### 4. 运行测试

```bash
cd supply-chain-risk
python -m pytest tests/ -v
# 89 tests, 覆盖全部 4 个 MCP Server + Agent 编排
```

## 核心能力

### 4 个 MCP Server · 15 个工具

| Server | 工具 | 功能 |
|--------|------|------|
| **mcp-shipping** | vessel_track, port_congestion_index, route_schedule_lookup, eta_monitor | 船舶追踪、港口拥堵、航线班期、ETA 监控 |
| **mcp-news** | geopolitical_news_search, news_risk_score, conflict_disaster_monitor, regional_risk_assessment | 新闻搜索、风险评分、冲突监控、区域评估 |
| **mcp-operational** | dwell_time_predict, carbon_cost_calculate, canal_restriction_check, logistics_action_lookup | 滞留预测、碳税计算、运河限制、物流供应商 |
| **mcp-python-interpreter** | execute_code, install_package, list_files | 沙盒代码执行 |

### 10 个 API 端点

| 端点 | 功能 |
|------|------|
| `POST /api/v1/risk/route` | 航线风险分析（含滞留/碳税/运河） |
| `POST /api/v1/risk/vessel` | 船舶风险监控 |
| `GET  /api/v1/risk/global` | 全局风险扫描 |
| `POST /api/v1/risk/query` | 自然语言查询 |
| `POST /api/v1/ops/dwell-time` | 港口滞留时间预测 |
| `POST /api/v1/ops/carbon-cost` | EU ETS 碳税计算 |
| `POST /api/v1/ops/canal-check` | 运河吃水限制检查 |
| `GET  /api/v1/ops/logistics-actions/{type}` | 物流供应商查询 |

### 4 个 AstrBot 插件

| 插件 | 飞书命令 |
|------|---------|
| MemOS 记忆桥接 | `/记住` `/回忆` + 自动注入/存储 |
| 编程助手 | `/run` `/code` (自动触发 prefetch-cache 依赖预热) |
| 供应链预警 | `/航线风险` `/船舶追踪` `/全局扫描` `/港口滞留` `/碳税计算` `/运河状态` `/供应链` |
| 视频推荐 | `/学习` + 自动追加推荐 |

### Prefetch Cache — 沙盒依赖预热 glue layer

把 `coding_agent → mcp-python-interpreter → OpenClaw 沙盒` 串成一条闭环,解决「飞书用户 /code 生成代码 → 沙盒首次执行依赖缺失」的断点。

| 契约 | 路径 | 职责 |
|------|------|------|
| A: 代码 → 依赖清单 | `POST prefetch-cache:9100/collect` | coding_agent 非阻塞上报代码,解析 import/apt/git 写入 manifest |
| B: 缓存 → 沙盒 | `PIP_INDEX_URL=file:///tmp/sandbox/.cache/pip/simple` | 沙盒执行时优先命中本地,miss 走清华镜像 |
| C: 下载 → 指标 | `POST orchestrator:8200/api/v1/metrics/cache` | background_downloader 上报命中率 |

详见 [skills/prefetch-cache/SKILL.md](skills/prefetch-cache/SKILL.md)。

## 运营智能三大模块

### 1. 港口滞留时间预测

```
罢工概率 68% + 堆场利用率 61% + 21000 TEU 大船
→ 预测滞留 8.8 天（基准 2 天）
→ 建议: 转港 Bremerhaven 或 DB Cargo 铁路
```

### 2. EU ETS 碳税计算

```
亚欧线绕行好望角 vs 苏伊士
→ 多 5260 海里 / +15.6 天 / +12196 吨 CO₂
→ 额外碳税: EUR 417,820/航次
```

### 3. 巴拿马运河吃水限制

```
加通湖水位 86.2 ft（正常）
→ Neopanamax 闸: 50 ft 吃水限制 ✅ 无限制
→ NOAA 预测: 拉尼娜减弱，6 个月低风险
```

## 数据源

| 模式 | 说明 |
|------|------|
| `USE_MOCK=true` | 使用内置 mock 数据（Demo/测试） |
| `USE_MOCK=false` | 真实数据：MarineTraffic AIS + 8 个 RSS 源 + Spire Maritime |

## 技术栈

| 组件 | 选型 |
|------|------|
| Bot 框架 | AstrBot（飞书/钉钉/微信/Telegram/Discord） |
| 记忆系统 | MemOS 2.0 + Neo4j + Qdrant |
| 安全沙盒 | OpenClaw |
| 工具协议 | MCP (Model Context Protocol) |
| 推理引擎 | TensorRT-LLM (NVFP4/FP8) 或云端 API |
| API 框架 | FastAPI |
| 测试 | pytest (89 tests) |
| CI/CD | GitHub Actions |

## 项目结构

```
├── config/                           # AstrBot 配置 + 视频库
├── astrbot-plugins/                  # 4 个 AstrBot Star 插件
│   ├── astrbot_plugin_memos_bridge/
│   ├── astrbot_plugin_coding_agent/
│   ├── astrbot_plugin_supply_chain/
│   └── astrbot_plugin_video_recommender/
├── supply-chain-risk/                # 供应链核心
│   ├── orchestrator/                 # FastAPI 编排引擎
│   ├── mcp-shipping/                 # 航运数据 MCP
│   ├── mcp-news/                     # 新闻监测 MCP
│   ├── mcp-operational/              # 运营智能 MCP
│   ├── tests/                        # 89 个测试
│   └── scripts/demo.sh              # 9 个 Demo 场景
├── mcp-python-interpreter/           # 代码执行 MCP
├── openclaw-config/                  # 沙盒安全策略
├── skills/prefetch-cache/            # 沙盒依赖预热 glue layer
│   ├── SKILL.md                      # 串联契约文档
│   ├── manifest.json                 # 分区预热清单
│   └── scripts/
│       ├── collect_server.py         # 契约 A: HTTP 收集入口 (port 9100)
│       ├── collect_dependencies.py   # 代码 → 依赖解析
│       ├── background_downloader.py  # 3-8am 批量下载
│       └── smart_download_single.sh  # 高网速时即时下载
├── scripts/setup_trtllm.sh          # TRT-LLM 部署脚本
├── docker-compose.yml               # 全栈编排 (7 个服务)
└── .github/workflows/test.yml       # CI/CD
```
