"""Coding Agent — AstrBot 插件（符合 Star 规范）。

移动端对话式编程助手：
自然语言 → LLM 生成代码 → prefetch-cache 收集依赖 → OpenClaw 沙盒执行 → 富文本卡片回传
"""

import asyncio
import json
import logging
import os
import re

import httpx

from astrbot.api.star import Context, Star, register
from astrbot.api.event import filter, AstrMessageEvent

logger = logging.getLogger(__name__)

OPENCLAW_URL = os.getenv("OPENCLAW_URL", "http://localhost:8300")
PREFETCH_URL = os.getenv("PREFETCH_URL", "http://prefetch-cache:9100")
PREFETCH_TIMEOUT = float(os.getenv("PREFETCH_TIMEOUT", "1.0"))

# 编程意图正则
_CODING_RE = re.compile(
    r"写[一个]*(代码|脚本|程序|函数)|"
    r"(用|帮我用)\s*(python|javascript|js|bash|shell)|"
    r"(解析|处理|分析|读取|转换)\s*(csv|json|xml|excel|数据)|"
    r"(运行|执行|跑一下)|"
    r"(画[一个]*|生成[一个]*|可视化)\s*(图|图表)|"
    r"(debug|调试|修复|bug)|"
    r"code|coding|编程",
    re.IGNORECASE,
)


@register(
    "astrbot_plugin_coding_agent",
    "supply-chain-team",
    "移动端编程助手：对话即编程",
    "1.0.0",
)
class CodingAgentPlugin(Star):

    def __init__(self, context: Context):
        super().__init__(context)
        self._client: httpx.AsyncClient | None = None

    async def initialize(self):
        self._client = httpx.AsyncClient(timeout=60.0)

    async def terminate(self):
        if self._client:
            await self._client.aclose()

    @filter.command("run")
    async def cmd_run(self, event: AstrMessageEvent):
        """直接执行代码。用法: /run print('hello')"""
        code = event.message_str.replace("run", "", 1).strip()
        if not code:
            yield event.plain_result("请提供要执行的代码。用法: /run <代码>")
            return

        result = await self._execute(code, "python", session_id=event.unified_msg_origin)
        yield event.plain_result(self._format_result(code, result))

    @filter.command("code")
    async def cmd_code(self, event: AstrMessageEvent):
        """根据自然语言描述生成并执行代码。用法: /code 画一个正弦波"""
        desc = event.message_str.replace("code", "", 1).strip()
        if not desc:
            yield event.plain_result("请描述你想要的程序。用法: /code <描述>")
            return

        yield event.plain_result("正在生成代码...")
        event.stop_event()

        # 用 LLM 生成代码（通过 AstrBot 的 provider）
        language = self._detect_language(desc)
        gen_prompt = (
            f"你是一个 {language} 编程助手。根据以下描述生成可直接运行的代码。\n"
            f"只输出代码，不要解释。如果需要输出结果用 print()。\n"
            f"如果需要画图用 matplotlib 保存到 /tmp/output.png。\n\n"
            f"描述: {desc}"
        )

        # 这里我们直接调用沙盒执行，代码生成由 LLM pipeline 完成
        # 实际场景中 AstrBot 会将此消息转发给 LLM
        yield event.plain_result(f"请直接发送你想执行的 {language} 代码，我会在沙盒中运行它。")

    @filter.on_decorating_result()
    async def check_coding_intent(self, event: AstrMessageEvent):
        """检查消息是否包含编程意图并拦截处理。"""
        msg = event.message_str
        if not _CODING_RE.search(msg):
            return  # 不是编程意图，交给其他插件

        # 检查是否直接包含代码块
        code_match = re.search(r'```(?:python|js|bash)?\n(.*?)```', msg, re.DOTALL)
        if code_match:
            code = code_match.group(1).strip()
            result = await self._execute(code, "python", session_id=event.unified_msg_origin)
            # 修改结果追加执行输出
            chain = event.get_result()
            if chain:
                chain.message(f"\n\n执行结果:\n```\n{result.get('stdout', '')}\n```")

    async def _execute(self, code: str, language: str = "python", session_id: str | None = None) -> dict:
        """在 OpenClaw 沙盒中执行代码。提交前非阻塞通知 prefetch-cache 收集依赖。"""
        if not self._client:
            return {"status": "error", "stdout": "", "stderr": "Client not initialized"}

        asyncio.create_task(self._notify_prefetch(code, session_id))

        try:
            resp = await self._client.post(
                f"{OPENCLAW_URL}/api/v1/execute",
                json={
                    "code": code,
                    "language": language,
                    "timeout": 30,
                    "sandbox": {"filesystem": "readonly", "network": "whitelist"},
                },
            )
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError as e:
            return {"status": "error", "stdout": "", "stderr": str(e)}

    async def _notify_prefetch(self, code: str, session_id: str | None) -> None:
        """契约 A: 将代码依赖采集请求发给 prefetch-cache。失败不影响执行。"""
        if not self._client:
            return
        try:
            await self._client.post(
                f"{PREFETCH_URL}/collect",
                json={"code": code, "session_id": session_id, "trigger": "feishu-coding-agent"},
                timeout=PREFETCH_TIMEOUT,
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("prefetch-cache notify failed: %s", exc)

    def _detect_language(self, text: str) -> str:
        lower = text.lower()
        if any(kw in lower for kw in ["javascript", "js", "node"]):
            return "javascript"
        if any(kw in lower for kw in ["bash", "shell", "命令行"]):
            return "bash"
        return "python"

    def _format_result(self, code: str, result: dict) -> str:
        status = "✅ 成功" if result.get("status") == "success" else "❌ 失败"
        stdout = result.get("stdout", "")[:2000]
        stderr = result.get("stderr", "")[:500]

        parts = [f"{status}\n```python\n{code}\n```"]
        if stdout:
            parts.append(f"输出:\n```\n{stdout}\n```")
        if stderr:
            parts.append(f"错误:\n```\n{stderr}\n```")
        return "\n".join(parts)
