"""Video Recommender — AstrBot 插件（符合 Star 规范）。

当用户对话命中技术关键词时，自动推荐相关视频。
使用 on_decorating_result 钩子在 LLM 响应后追加推荐。
"""

import logging
from pathlib import Path

import yaml

from astrbot.api.star import Context, Star, register
from astrbot.api.event import filter, AstrMessageEvent

logger = logging.getLogger(__name__)

# 内置视频库（也可从外部 YAML 加载）
DEFAULT_VIDEOS = [
    {
        "title": "OpenClaw 安全沙盒实战教程",
        "url": "https://example.com/videos/openclaw-tutorial",
        "keywords": ["openclaw", "沙盒", "sandbox", "安全执行", "隔离"],
        "duration": "15:30",
    },
    {
        "title": "Model Context Protocol (MCP) 入门与实战",
        "url": "https://example.com/videos/mcp-guide",
        "keywords": ["mcp", "model context protocol", "工具协议", "tool use"],
        "duration": "22:45",
    },
    {
        "title": "TensorRT-LLM 推理优化指南",
        "url": "https://example.com/videos/trt-llm-optimization",
        "keywords": ["tensorrt", "trt-llm", "量化", "nvfp4", "fp8", "推理加速"],
        "duration": "35:10",
    },
    {
        "title": "AI 供应链风险管理算法讲解",
        "url": "https://example.com/videos/supply-chain-risk-ai",
        "keywords": ["供应链", "航运", "延误预测", "风险管理", "supply chain"],
        "duration": "28:20",
    },
    {
        "title": "MemOS AI 记忆系统实战",
        "url": "https://example.com/videos/memos-tutorial",
        "keywords": ["memos", "记忆", "memory", "知识库", "向量检索"],
        "duration": "18:55",
    },
    {
        "title": "AstrBot 多平台 Bot 开发教程",
        "url": "https://example.com/videos/astrbot-dev",
        "keywords": ["astrbot", "飞书", "钉钉", "微信", "bot", "机器人"],
        "duration": "20:15",
    },
    {
        "title": "欧盟碳交易 EU ETS 对航运的影响",
        "url": "https://example.com/videos/eu-ets-shipping",
        "keywords": ["碳税", "eu ets", "碳排放", "绿色航运", "carbon"],
        "duration": "25:00",
    },
    {
        "title": "巴拿马运河吃水限制与航运影响",
        "url": "https://example.com/videos/panama-canal-restrictions",
        "keywords": ["巴拿马", "运河", "吃水", "draft", "panama canal"],
        "duration": "19:40",
    },
]


@register(
    "astrbot_plugin_video_recommender",
    "supply-chain-team",
    "技术视频推荐：关键词匹配自动推送",
    "1.0.0",
)
class VideoRecommenderPlugin(Star):

    def __init__(self, context: Context):
        super().__init__(context)
        self.videos = DEFAULT_VIDEOS
        self._load_external_library()

    def _load_external_library(self):
        """尝试从外部 YAML 加载视频库。"""
        try:
            lib_path = Path(__file__).parent.parent.parent / "config" / "video_library.yaml"
            if lib_path.exists():
                with open(lib_path, "r", encoding="utf-8") as f:
                    data = yaml.safe_load(f)
                if data and "videos" in data:
                    self.videos = data["videos"]
                    logger.info(f"Loaded {len(self.videos)} videos from external library.")
        except Exception as e:
            logger.warning(f"Failed to load external video library: {e}")

    @filter.command("学习")
    async def cmd_learn(self, event: AstrMessageEvent):
        """搜索学习视频。用法: /学习 MCP"""
        query = event.message_str.replace("学习", "").strip()
        if not query:
            yield event.plain_result(
                "用法: /学习 <关键词>\n"
                "示例: /学习 MCP、/学习 供应链、/学习 TensorRT"
            )
            return

        matches = self._find_videos(query)
        if not matches:
            yield event.plain_result(f"未找到与 \"{query}\" 相关的视频。")
            return

        text = "🎬 **推荐学习资源**\n"
        for v in matches:
            text += (
                f"\n📹 **{v['title']}**\n"
                f"   链接: {v.get('url', 'N/A')}\n"
                f"   时长: {v.get('duration', 'N/A')}\n"
            )
        yield event.plain_result(text)

    @filter.on_decorating_result()
    async def append_video_recommendation(self, event: AstrMessageEvent):
        """在 LLM 响应后，如果消息命中技术关键词，追加视频推荐。"""
        matches = self._find_videos(event.message_str, max_results=1)
        if not matches:
            return

        chain = event.get_result()
        if chain:
            v = matches[0]
            chain.message(
                f"\n\n---\n🎬 推荐学习: [{v['title']}]({v.get('url', '')})"
                f" (时长 {v.get('duration', 'N/A')})"
            )

    def _find_videos(self, query: str, max_results: int = 3) -> list[dict]:
        """根据查询文本匹配视频。"""
        query_lower = query.lower()
        scored = []

        for video in self.videos:
            matches = sum(
                1 for kw in video.get("keywords", [])
                if kw.lower() in query_lower
            )
            if matches > 0:
                scored.append((matches, video))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [v for _, v in scored[:max_results]]
