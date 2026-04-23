"""MemOS Bridge — AstrBot 插件（符合 Star 规范）。

在每次 LLM 请求前自动注入用户历史记忆，
在每次 LLM 响应后自动存储对话记忆。
"""

import logging
from datetime import datetime, timezone

import httpx

from astrbot.api.star import Context, Star, register
from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.provider import ProviderRequest, LLMResponse

logger = logging.getLogger(__name__)

MEMOS_BASE = "http://localhost:8001"

# Memory Cube IDs
CUBE_USER = "user_preferences"
CUBE_TOOL = "tool_call_history"
CUBE_SUPPLY_CHAIN = "supply_chain_knowledge"
CUBE_CONVERSATION = "conversation_context"


@register(
    "astrbot_plugin_memos_bridge",
    "supply-chain-team",
    "MemOS 记忆桥接：跨会话长期记忆",
    "1.0.0",
)
class MemOSBridgePlugin(Star):

    def __init__(self, context: Context):
        super().__init__(context)
        self.base_url = MEMOS_BASE
        self._client: httpx.AsyncClient | None = None

    async def initialize(self):
        """插件启动时初始化 HTTP 客户端和 Memory Cube。"""
        self._client = httpx.AsyncClient(base_url=self.base_url, timeout=10.0)
        for cube_id in [CUBE_USER, CUBE_TOOL, CUBE_SUPPLY_CHAIN, CUBE_CONVERSATION]:
            try:
                await self._client.post("/product/create_cube", json={
                    "cube_id": cube_id,
                    "cube_type": "general",
                    "description": f"Auto-created cube: {cube_id}",
                })
            except httpx.HTTPError:
                pass
        logger.info("MemOS Bridge initialized.")

    async def terminate(self):
        if self._client:
            await self._client.aclose()

    # ── LLM 请求钩子：注入记忆 ──

    @filter.on_llm_request()
    async def inject_memory(self, event: AstrMessageEvent, req: ProviderRequest):
        """在 LLM 调用前，检索用户记忆并注入 system prompt。"""
        user_id = event.session_id
        query = event.message_str

        memories = await self._recall(user_id, query)
        if memories:
            memory_text = "\n".join(f"- {m}" for m in memories)
            req.system_prompt += (
                f"\n\n[用户历史记忆]\n{memory_text}\n"
                "请参考上述记忆来更好地回答用户问题。"
            )

    # ── LLM 响应钩子：存储对话 ──

    @filter.on_llm_response()
    async def store_memory(self, event: AstrMessageEvent, resp: LLMResponse):
        """在 LLM 响应后，自动存储对话记忆。"""
        user_id = event.session_id
        user_msg = event.message_str
        # LLMResponse 的文本内容
        bot_msg = str(resp) if resp else ""

        await self._store(user_id, CUBE_CONVERSATION, [
            {"role": "user", "content": user_msg},
            {"role": "assistant", "content": bot_msg[:500]},  # 截断避免过大
        ])

    # ── 命令：手动管理记忆 ──

    @filter.command("记住")
    async def cmd_remember(self, event: AstrMessageEvent):
        """手动存储一条记忆。用法: /记住 我喜欢用Python"""
        text = event.message_str.replace("记住", "", 1).strip()
        if not text:
            yield event.plain_result("请告诉我你想让我记住什么。用法: /记住 <内容>")
            return
        await self._store(event.session_id, CUBE_USER, [
            {"role": "system", "content": text}
        ])
        yield event.plain_result(f"已记住: {text}")

    @filter.command("回忆")
    async def cmd_recall(self, event: AstrMessageEvent):
        """查看与当前话题相关的记忆。用法: /回忆 Python"""
        query = event.message_str.replace("回忆", "", 1).strip() or "最近对话"
        memories = await self._recall(event.session_id, query)
        if memories:
            text = "\n".join(f"📝 {m}" for m in memories)
            yield event.plain_result(f"相关记忆:\n{text}")
        else:
            yield event.plain_result("暂无相关记忆。")

    # ── 内部方法 ──

    async def _store(self, user_id: str, cube_id: str, messages: list[dict]):
        if not self._client:
            return
        try:
            await self._client.post("/product/add", json={
                "user_id": user_id,
                "mem_cube_id": cube_id,
                "messages": messages,
                "metadata": {"timestamp": datetime.now(timezone.utc).isoformat()},
                "async_mode": "async",
            })
        except httpx.HTTPError as e:
            logger.error(f"MemOS store failed: {e}")

    async def _recall(self, user_id: str, query: str) -> list[str]:
        if not self._client:
            return []
        results = []
        for cube_id in [CUBE_USER, CUBE_CONVERSATION]:
            try:
                resp = await self._client.post("/product/search", json={
                    "user_id": user_id,
                    "mem_cube_id": cube_id,
                    "query": query,
                })
                resp.raise_for_status()
                for m in resp.json().get("memories", [])[:3]:
                    content = m.get("content", "")
                    if content:
                        results.append(content[:200])
            except httpx.HTTPError:
                pass
        return results[:5]

    # ── 公开 API（供其他插件调用）──

    async def store_tool_memory(self, user_id: str, tool_name: str, arguments: dict, result_summary: str):
        """记录 MCP 工具调用（供 coding_agent / supply_chain 插件调用）。"""
        await self._store(user_id, CUBE_TOOL, [
            {"role": "system", "content": f"Tool: {tool_name} | Args: {str(arguments)[:200]} | Result: {result_summary[:300]}"}
        ])

    async def store_supply_chain_knowledge(self, knowledge: str, tags: list[str] | None = None):
        """持久化供应链领域知识。"""
        await self._store("system", CUBE_SUPPLY_CHAIN, [
            {"role": "system", "content": knowledge}
        ])
