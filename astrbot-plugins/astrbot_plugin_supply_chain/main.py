"""Supply Chain Risk Orchestrator — AstrBot 插件（符合 Star 规范）。

供应链多智能体协同分析：
- /航线风险 上海 鹿特丹  → 航线风险分析（含滞留时间/碳税/运河）
- /船舶追踪 COSCO       → 船舶风险监控
- /全局扫描             → 全球风险仪表盘
- /港口滞留 汉堡        → 港口滞留时间预测
- /碳税计算             → EU ETS 碳税成本
- /运河状态 巴拿马       → 运河吃水限制检查
"""

import logging
import re

import httpx

from astrbot.api.star import Context, Star, register
from astrbot.api.event import filter, AstrMessageEvent

logger = logging.getLogger(__name__)

ORCHESTRATOR_URL = "http://localhost:8200"

# 港口名称 → 代码映射
PORT_MAP = {
    "上海": "CNSHA", "深圳": "CNSZX", "宁波": "CNNGB",
    "鹿特丹": "NLRTM", "汉堡": "DEHAM", "安特卫普": "BEANR",
    "新加坡": "SGSIN", "洛杉矶": "USLAX", "纽约": "USNYC",
    "费利克斯托": "GBFXT", "杰贝阿里": "AEJEA",
    "shanghai": "CNSHA", "rotterdam": "NLRTM", "hamburg": "DEHAM",
    "singapore": "SGSIN", "los angeles": "USLAX",
}


def _resolve_port(text: str) -> str:
    """从文本中提取港口代码。"""
    # 先试 LOCODE
    m = re.search(r'\b([A-Z]{2}[A-Z0-9]{3})\b', text)
    if m:
        return m.group(1)
    # 再试名称
    lower = text.lower()
    for name, code in PORT_MAP.items():
        if name in lower:
            return code
    return text.strip().upper()


@register(
    "astrbot_plugin_supply_chain",
    "supply-chain-team",
    "供应链风险预警：航线/船舶/全局扫描/滞留/碳税/运河",
    "1.0.0",
)
class SupplyChainPlugin(Star):

    def __init__(self, context: Context):
        super().__init__(context)
        self._client: httpx.AsyncClient | None = None

    async def initialize(self):
        self._client = httpx.AsyncClient(
            base_url=ORCHESTRATOR_URL, timeout=120.0
        )

    async def terminate(self):
        if self._client:
            await self._client.aclose()

    # ── 航线风险 ──

    @filter.command("航线风险")
    async def cmd_route_risk(self, event: AstrMessageEvent):
        """分析航线风险。用法: /航线风险 上海 鹿特丹"""
        parts = event.message_str.replace("航线风险", "").split()
        if len(parts) < 2:
            yield event.plain_result("用法: /航线风险 <起始港> <目的港>\n示例: /航线风险 上海 鹿特丹")
            return

        origin = _resolve_port(parts[0])
        dest = _resolve_port(parts[1])
        yield event.plain_result(f"正在分析 {origin} → {dest} 航线风险...")
        event.stop_event()

        data = await self._api_post("/api/v1/risk/route", {
            "origin": origin, "destination": dest,
        })
        if not data:
            yield event.plain_result("分析服务暂不可用，请稍后再试。")
            return

        score = data.get("overall_risk_score", "N/A")
        level = data.get("risk_level", "N/A")
        summary = data.get("analysis_summary", "暂无摘要")
        recs = data.get("recommendations", data.get("actionable_recommendations", []))

        text = (
            f"🚢 **航线风险: {data.get('route', f'{origin}→{dest}')}**\n"
            f"风险评分: **{score}/100** | 等级: {level}\n\n"
        )

        # 滞留时间
        dwell = data.get("dwell_time_assessment", {})
        if dwell:
            text += (
                f"⏱ 港口滞留预测: **{dwell.get('predicted_dwell_days', 'N/A')}天**"
                f" (基准{dwell.get('baseline_dwell_days', 'N/A')}天)\n"
            )

        # 碳税
        carbon = data.get("carbon_cost_analysis", {})
        if carbon and carbon.get("applies"):
            text += f"🌱 碳税差额: **EUR {carbon.get('carbon_cost_delta_eur', 'N/A')}**\n"

        text += f"\n📋 摘要:\n{str(summary)[:600]}\n"

        # 建议
        if recs:
            text += "\n**行动建议:**\n"
            for i, r in enumerate(recs[:5], 1):
                if isinstance(r, dict):
                    text += f"{i}. {r.get('action', r)} | {r.get('provider', '')}\n"
                else:
                    text += f"{i}. {r}\n"

        yield event.plain_result(text)

    # ── 船舶追踪 ──

    @filter.command("船舶追踪")
    async def cmd_vessel(self, event: AstrMessageEvent):
        """追踪船舶风险。用法: /船舶追踪 COSCO SHIPPING UNIVERSE"""
        vessel_id = event.message_str.replace("船舶追踪", "").strip()
        if not vessel_id:
            yield event.plain_result("用法: /船舶追踪 <船名或IMO号>")
            return

        data = await self._api_post("/api/v1/risk/vessel", {"vessel_id": vessel_id})
        if not data:
            yield event.plain_result("查询失败，请稍后再试。")
            return

        name = data.get("vessel_name", vessel_id)
        score = data.get("risk_score", "N/A")
        alert = data.get("alert_level", "None")
        eta = data.get("eta_assessment", {})

        text = (
            f"🚢 **{name}**\n"
            f"风险: {score}/100 | 警报: {alert}\n"
        )
        if eta:
            text += f"ETA 延误: {eta.get('delay_hours', 0)}小时 | 原因: {eta.get('delay_reason', '无')}\n"

        dwell = data.get("dwell_time_forecast", {})
        if dwell:
            text += f"⏱ 目的港滞留: {dwell.get('predicted_dwell_days', 'N/A')}天\n"

        yield event.plain_result(text)

    # ── 全局扫描 ──

    @filter.command("全局扫描")
    async def cmd_global(self, event: AstrMessageEvent):
        """全球供应链风险扫描。"""
        data = await self._api_get("/api/v1/risk/global")
        if not data:
            yield event.plain_result("扫描失败，请稍后再试。")
            return

        gri = data.get("global_risk_index", "N/A")
        trend = data.get("trend", "stable")
        trend_icon = "📈" if trend == "escalating" else "📉" if trend == "improving" else "➡️"

        text = f"🌍 **全球风险指数: {gri}/100** {trend_icon} {trend}\n\n"

        # Top Risks
        for r in data.get("top_risks", [])[:5]:
            text += f"  {r.get('rank', '?')}. **{r.get('region', '')}** — {r.get('summary', '')} ({r.get('score', '')}分)\n"

        # Canal status
        canals = data.get("canal_status_summary", [])
        if canals:
            text += "\n🚢 运河状态:\n"
            for c in canals:
                text += f"  - {c.get('canal', '')}: {c.get('status', '')} | {c.get('key_metric', '')}\n"

        # Carbon
        carbon = data.get("carbon_market_alert", {})
        if carbon:
            text += f"\n🌱 碳市场: EUA EUR {carbon.get('eua_price_eur', 'N/A')}/吨 ({carbon.get('trend', '')})"

        yield event.plain_result(text)

    # ── 港口滞留 ──

    @filter.command("港口滞留")
    async def cmd_dwell(self, event: AstrMessageEvent):
        """港口滞留时间预测。用法: /港口滞留 汉堡"""
        port_text = event.message_str.replace("港口滞留", "").strip()
        port_code = _resolve_port(port_text) if port_text else "DEHAM"

        data = await self._api_post("/api/v1/ops/dwell-time", {"port_code": port_code})
        if not data or data.get("status") != "ok":
            yield event.plain_result(f"无法查询 {port_code} 的滞留数据。")
            return

        port = data["port"]
        pred = data["prediction"]
        bd = pred["breakdown"]
        ci = pred["confidence_interval"]

        text = (
            f"⏱ **{port['name']} ({port['code']}) 滞留时间预测**\n"
            f"堆场利用率: {port['current_yard_utilization']*100:.0f}% ({port['utilization_status']})\n\n"
            f"预测滞留: **{pred['total_dwell_days']}天** ({pred['total_dwell_hours']}小时)\n"
            f"  - 基础: {bd['base_dwell_hours']}h\n"
            f"  - 堆场惩罚: {bd['yard_utilization_penalty_hours']}h\n"
            f"  - 事件冲击: {bd['event_impact_hours']}h\n"
            f"  - 恢复期: {bd['post_event_recovery_hours']}h\n\n"
            f"置信区间: {ci['low_days']} - {ci['high_days']}天"
        )
        yield event.plain_result(text)

    # ── 碳税计算 ──

    @filter.command("碳税计算")
    async def cmd_carbon(self, event: AstrMessageEvent):
        """EU ETS 碳税成本计算。"""
        data = await self._api_post("/api/v1/ops/carbon-cost", {
            "origin": "CNSHA", "destination": "NLRTM",
            "vessel_teu": 20000,
            "route_standard": "suez", "route_diversion": "cape",
        })
        if not data or data.get("status") != "ok":
            yield event.plain_result("碳税计算服务暂不可用。")
            return

        std = data.get("standard_route", {})
        div = data.get("diversion_route", {})
        impact = data.get("diversion_impact", {})
        params = data.get("parameters", {})

        text = (
            f"🌱 **EU ETS 碳税成本分析**\n"
            f"EUA 价格: EUR {params.get('eua_price_eur', 'N/A')}/吨 | 覆盖率: {params.get('ets_coverage', 0)*100:.0f}%\n\n"
            f"| 指标 | 苏伊士 | 好望角 |\n"
            f"|------|--------|--------|\n"
            f"| 距离 | {std.get('distance_nm', 'N/A')} nm | {div.get('distance_nm', 'N/A')} nm |\n"
            f"| CO₂ | {std.get('co2_emissions_tons', 'N/A')}吨 | {div.get('co2_emissions_tons', 'N/A')}吨 |\n"
            f"| 碳税 | EUR {std.get('carbon_cost_eur', 'N/A')} | EUR {div.get('carbon_cost_eur', 'N/A')} |\n\n"
            f"**绕行额外碳税: EUR {impact.get('extra_carbon_cost_eur', 'N/A')}** (+{impact.get('cost_increase_pct', 'N/A')}%)"
        )
        yield event.plain_result(text)

    # ── 运河状态 ──

    @filter.command("运河状态")
    async def cmd_canal(self, event: AstrMessageEvent):
        """运河限制检查。用法: /运河状态 巴拿马"""
        canal_text = event.message_str.replace("运河状态", "").strip().lower()
        canal = "panama"
        if "苏伊士" in canal_text or "suez" in canal_text:
            canal = "suez"
        elif "马六甲" in canal_text or "malacca" in canal_text:
            canal = "malacca"

        data = await self._api_post("/api/v1/ops/canal-check", {"canal": canal})
        if not data or data.get("status") != "ok":
            yield event.plain_result("运河状态查询失败。")
            return

        canal_name = data.get("canal", canal)
        status = data.get("operational_status", "unknown")
        text = f"🚢 **{canal_name}** — 状态: **{status}**\n"

        if "gatun_lake" in data:
            lake = data["gatun_lake"]
            draft = data.get("draft_restriction", {})
            booking = data.get("booking", {})
            text += (
                f"\n加通湖水位: {lake['water_level_ft']} ft (正常: {lake['normal_range']})\n"
                f"趋势: {lake['trend']} | 30天预测: {lake['forecast_30d']}\n"
                f"最大吃水: {draft.get('max_draft_ft', 'N/A')} ft "
                f"{'⚠️ 受限' if draft.get('is_restricted') else '✅ 正常'}\n"
                f"每日槽位: {booking.get('daily_slots', 'N/A')} | 等待: {booking.get('avg_wait_days', 'N/A')}天\n"
            )
            climate = data.get("climate_outlook", {})
            if climate:
                text += f"\n气候展望: {climate.get('risk_assessment', 'N/A')}"

        elif "transit_status" in data:
            ts = data["transit_status"]
            text += (
                f"通行量下降: {ts.get('decline_pct', 0)}%\n"
                f"原因: {ts.get('reason', 'N/A')}"
            )

        yield event.plain_result(text)

    # ── 自由查询 ──

    @filter.command("供应链")
    async def cmd_freeform(self, event: AstrMessageEvent):
        """自然语言供应链查询。用法: /供应链 红海危机对亚欧航线影响"""
        query = event.message_str.replace("供应链", "").strip()
        if not query:
            yield event.plain_result(
                "供应链风险查询命令:\n"
                "  /航线风险 <起始港> <目的港>\n"
                "  /船舶追踪 <船名>\n"
                "  /全局扫描\n"
                "  /港口滞留 <港口名>\n"
                "  /碳税计算\n"
                "  /运河状态 <巴拿马|苏伊士>\n"
                "  /供应链 <自然语言问题>"
            )
            return

        data = await self._api_post("/api/v1/risk/query", {"query": query})
        if not data:
            yield event.plain_result("查询失败。")
            return

        response = data.get("response", "无法获取分析结果")
        yield event.plain_result(str(response)[:3000])

    # ── HTTP 工具方法 ──

    async def _api_post(self, path: str, body: dict) -> dict | None:
        if not self._client:
            return None
        try:
            resp = await self._client.post(path, json=body)
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError as e:
            logger.error(f"API error {path}: {e}")
            return None

    async def _api_get(self, path: str) -> dict | None:
        if not self._client:
            return None
        try:
            resp = await self._client.get(path)
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError as e:
            logger.error(f"API error {path}: {e}")
            return None
