---
name: prefetch-cache
description: 本项目的沙盒依赖预热器 (glue layer)。串联 coding_agent 插件 → mcp-python-interpreter → OpenClaw 沙盒 → orchestrator 指标,解决「飞书用户 /code 生成代码 → 沙盒首次执行依赖缺失」的断点。在空闲时段预下载 pip/apt/hf 模型/git 仓库到共享 volume,执行时直接命中。使用前调用 collect_dependencies 解析本次代码需求,再由 background_downloader 按策略执行。
metadata: { "openclaw": { "emoji": "⚡" }, "role": "glue-layer" }
---

# Prefetch Cache — 供应链系统的沙盒依赖预热器

**角色定位**:本 skill 不是通用工具,而是本项目 (全球供应链风险预测 + 移动端编程助手) 的 **依赖 glue layer**。它把 `coding_agent` plugin、`mcp-python-interpreter`、`OpenClaw` 沙盒、`orchestrator` 指标接口串成一条闭环。

## 一、系统上下文

```
飞书用户发送 /code 画股票K线图
        │
        ▼
astrbot-plugin-coding-agent (main.py)
        │  LLM 生成代码: import pandas, mplfinance
        ▼
┌─ ① HOOK: prefetch-cache.collect_dependencies(code) ─┐
│  解析 import / apt-get / git clone                   │
│  去重后 append 到 manifest.json → dynamic_entries    │
└──────────────────────────────────────────────────────┘
        │
        ▼
mcp-python-interpreter → OpenClaw sandbox 执行
        │  优先从 /tmp/sandbox/.cache 读取 (已预热)
        │  miss 时 fallback 到在线 pip install
        ▼
返回结果 + 命中率元数据
        │
        ▼
orchestrator /api/v1/metrics/cache (统计 hit/miss)
```

**后台侧** (与在线请求解耦):

```
background_downloader (cron/服务)
   │  每 60s 检查: 磁盘 / 时间窗 / 网速
   │  满足条件 → download_all.sh
   ▼
pip download → /var/cache/prefetch/pip/
apt download → /var/cache/prefetch/apt/
hf snapshot   → /var/cache/prefetch/hf/
git clone     → /var/cache/prefetch/git/
   │
   ▼ (docker-compose volume 挂载)
sandbox-data:/tmp/sandbox/.cache  ← OpenClaw 沙盒可读
```

## 二、集成契约 (对接口)

### 契约 A — coding_agent → prefetch-cache

当 [astrbot-plugin-coding-agent/main.py](../../astrbot-plugins/astrbot_plugin_coding_agent/main.py) 生成代码后、提交沙盒执行前,应调用:

```bash
python3 skills/prefetch-cache/scripts/collect_dependencies.py \
    --code-file /tmp/sandbox/latest.py \
    --trigger "feishu-coding-agent" \
    --session-id "${EVENT_ID}"
```

该脚本将:
1. 解析 `import` / `from X import` → pip 清单
2. 解析 `subprocess.run(["apt-get", "install", ...])` → apt 清单
3. 解析注释里的 `# pip: foo==1.2` / `# apt: bar` 显式声明
4. 写入 `manifest.json` 的 `dynamic_entries` 数组(带 session_id 溯源)
5. **同步** 触发 `smart_download_single.sh` —— 若是热门包且当前网速好,立即下载而非等到夜间

### 契约 B — mcp-python-interpreter → prefetch-cache

在 [mcp-python-interpreter](../../mcp-python-interpreter/) 的启动脚本中,把预热缓存挂成沙盒内的 pip index:

```bash
export PIP_INDEX_URL="file:///tmp/sandbox/.cache/pip/simple"
export PIP_EXTRA_INDEX_URL="https://pypi.tuna.tsinghua.edu.cn/simple"
export HF_HOME="/tmp/sandbox/.cache/hf"
export HF_ENDPOINT="https://hf-mirror.com"
```

沙盒首次 `pip install foo` → 命中 file:// 本地索引 → 秒级完成; miss → fallback 到镜像源。

### 契约 C — prefetch-cache → orchestrator

每次下载完成后,`background_downloader.py` 上报:

```
POST http://orchestrator:8200/api/v1/metrics/cache
{
  "type": "prefetch_complete",
  "package": "mplfinance==0.12.10",
  "size_bytes": 1234567,
  "duration_sec": 3.2,
  "trigger": "feishu-coding-agent",
  "session_id": "..."
}
```

orchestrator 汇总后可通过 `/api/v1/risk/query` 返回给供应链预警插件 (飞书卡片可显示 "今日沙盒冷启动节省 37s")。

## 三、manifest.json 分区

本项目的预热清单按**用途**分 5 区,方便按需启停:

| 分区 | 内容 | 何时下载 |
|------|------|----------|
| `pip_project` | 本项目自身依赖(fastapi/mcp/neo4j-driver 等) | 首次部署 |
| `pip_coding_assistant` | 编程助手高频库(pandas/matplotlib/mplfinance 等) | 部署时预热 |
| `pip_supply_chain` | 供应链专用(geopy/pyais/searoute) | 按需 |
| `apt` | 编译工具链 + 中日韩字体(matplotlib 画中文图必需) | 部署时 |
| `models` | 嵌入模型 + 可选 Qwen-7B(DGX Spark 时) | 首次部署 + DGX 模式 |
| `git` | AstrBot / MemOS / MCP SDK / TRT-LLM | 首次部署 |

动态采集的依赖追加到 `dynamic_entries`,附带 `session_id` 和 `triggered_by` 以便追溯是哪次 `/code` 请求带来的。

## 四、关键脚本 (已存在,职责不变)

| 脚本 | 在本项目中的职责 |
|------|------------------|
| [collect_dependencies.py](scripts/collect_dependencies.py) | 契约 A 入口。被 coding_agent 每次 /code 触发 |
| [background_downloader.py](scripts/background_downloader.py) | 契约 C 源头。常驻服务,3-8am 批量下载 |
| [smart_download_single.sh](scripts/smart_download_single.sh) | 契约 A 的同步路径。网速 >1MB/s 时立即下载热门包 |
| [download_all.sh](scripts/download_all.sh) | 执行分区下载(`--section pip_project` 可按分区下载) |
| [check_disk.sh](scripts/check_disk.sh) | 沙盒 volume 满 80% 时阻断下载 |
| [view_speed_log.py](scripts/view_speed_log.py) | 供 orchestrator 拉取网络健康度 |
| [sync_manifest.sh](scripts/sync_manifest.sh) | 将 manifest 同步到远端 DGX Spark 节点 |

## 五、部署接入步骤

### Step 1 — docker-compose 共享 volume

在 [docker-compose.yml](../../docker-compose.yml) 补一条挂载,让 prefetch 产物进入沙盒:

```yaml
  python-interpreter:
    volumes:
      - sandbox-data:/tmp/sandbox
      - prefetch-cache:/tmp/sandbox/.cache:ro    # 新增: 只读挂载预热缓存
volumes:
  prefetch-cache:
    driver: local
    driver_opts:
      device: /var/cache/prefetch
      o: bind
      type: none
```

### Step 2 — 启动后台下载服务

```bash
docker compose exec orchestrator \
  python3 /app/skills/prefetch-cache/scripts/background_downloader.py \
    --interval 60 --manifest /app/skills/prefetch-cache/manifest.json &
```

### Step 3 — 插件侧 Hook

在 [astrbot_plugin_coding_agent/main.py](../../astrbot-plugins/astrbot_plugin_coding_agent/main.py) 的 `cmd_code`/`cmd_run` 提交沙盒前追加一行:

```python
await httpx.AsyncClient().post(
    "http://prefetch-cache:9100/collect",
    json={"code": code, "session_id": event.unified_msg_origin},
    timeout=1.0,   # 非阻塞,失败忽略
)
```

(需要把 `collect_dependencies.py` 包一层 FastAPI 暴露为 HTTP,见 Step 4)

### Step 4 — (可选) 把 collect_dependencies 包装为 HTTP 端点

当前是 CLI 脚本,加个极简 FastAPI wrapper 即可与 astrbot/orchestrator 走 HTTP:

```python
# scripts/collect_server.py (新增,~30 行)
from fastapi import FastAPI
from .collect_dependencies import parse_and_append
app = FastAPI()

@app.post("/collect")
async def collect(payload: dict):
    return parse_and_append(payload["code"], payload.get("session_id"))
```

## 六、资源策略 (保留自上版,已适配项目)

- **磁盘阈值**: >80% 暂停 (沙盒 volume 共享,必须留余量)
- **时间窗**: 3:00-8:00 AM 批量 / 白天只允许 `smart_download_single.sh` 小文件即时下载
- **网速**: <100 KB/s 重试 3 次, 间隔 5 分钟
- **去重**: 按 `package==version` 精确匹配,不同版本并存

## 七、可观测性

- `logs/download.log` — 下载操作
- `logs/speed_log.json` — 最近 100 条网速
- `downloaded.json` — 已完成清单,供契约 B 查询命中率
- orchestrator `/api/v1/metrics/cache` — 命中率对外面板

## 八、失败模式 & Fallback

| 场景 | 行为 |
|------|------|
| collect_dependencies 挂了 | coding_agent 不阻塞,沙盒 fallback 到在线 pip install |
| 缓存 miss | `PIP_EXTRA_INDEX_URL` 走清华镜像,不报错 |
| 磁盘满 | background_downloader 暂停并写告警日志; orchestrator 通过 `/api/v1/metrics/cache` 可感知 |
| HF 镜像挂了 | 走官方 `huggingface.co` fallback (需联网) |

## 九、不做的事

- **不做**通用 LLM 训练依赖预热(torch/vllm/flash-attn 已从 manifest 移除,和本项目无关)
- **不做**代码分析之外的 AST 理解 —— 只识别 import 和显式声明
- **不做**版本求解 —— 交给 pip 自己处理

---

**一句话**: `prefetch-cache` 是**沙盒侧的本地 PyPI 镜像**,由 `coding_agent` 的请求驱动填充,由 `mcp-python-interpreter` 通过 pip index 消费,向 `orchestrator` 暴露命中指标。改造这三处接入点,项目链路就完整了。
