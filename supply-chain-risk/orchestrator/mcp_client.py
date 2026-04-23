"""MCP client that connects to shipping, news, and operational MCP servers via subprocess (stdio)."""

import json
import sys
import os
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

PROJECT_ROOT = Path(__file__).parent.parent
PYTHON = os.getenv("PYTHON_PATH", sys.executable)


def _shipping_params() -> StdioServerParameters:
    return StdioServerParameters(
        command=PYTHON,
        args=[str(PROJECT_ROOT / "mcp-shipping" / "server.py")],
        env={**os.environ, "USE_MOCK": os.getenv("USE_MOCK", "true")},
    )


def _news_params() -> StdioServerParameters:
    return StdioServerParameters(
        command=PYTHON,
        args=[str(PROJECT_ROOT / "mcp-news" / "server.py")],
        env={
            **os.environ,
            "USE_MOCK": os.getenv("USE_MOCK", "true"),
            "ZHIZENGZENG_API_KEY": os.getenv("ZHIZENGZENG_API_KEY", ""),
            "ZHIZENGZENG_BASE_URL": os.getenv("ZHIZENGZENG_BASE_URL", "https://api.zhizengzeng.com/v1"),
            "LLM_MODEL": os.getenv("LLM_MODEL", "gemini-2.5-flash-preview-05-20"),
        },
    )


def _operational_params() -> StdioServerParameters:
    return StdioServerParameters(
        command=PYTHON,
        args=[str(PROJECT_ROOT / "mcp-operational" / "server.py")],
        env={**os.environ, "USE_MOCK": os.getenv("USE_MOCK", "true")},
    )


async def call_shipping_tool(tool_name: str, arguments: dict) -> dict:
    """Call a tool on the shipping MCP server."""
    async with stdio_client(_shipping_params()) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(tool_name, arguments)
            return _parse_result(result)


async def call_news_tool(tool_name: str, arguments: dict) -> dict:
    """Call a tool on the news MCP server."""
    async with stdio_client(_news_params()) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(tool_name, arguments)
            return _parse_result(result)


async def call_operational_tool(tool_name: str, arguments: dict) -> dict:
    """Call a tool on the operational intelligence MCP server."""
    async with stdio_client(_operational_params()) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(tool_name, arguments)
            return _parse_result(result)


def _parse_result(result) -> dict:
    """Parse MCP tool result into a dict."""
    if hasattr(result, "content") and result.content:
        for block in result.content:
            if hasattr(block, "text"):
                try:
                    return json.loads(block.text)
                except json.JSONDecodeError:
                    return {"raw_text": block.text}
    return {"error": "Empty result from MCP server"}


class ShippingMCPClient:
    """High-level client for shipping MCP server tools."""

    async def vessel_track(self, query: str, query_type: str = "name") -> dict:
        return await call_shipping_tool("vessel_track", {"query": query, "query_type": query_type})

    async def port_congestion(self, port_code: str) -> dict:
        return await call_shipping_tool("port_congestion_index", {"port_code": port_code})

    async def route_schedule(self, origin: str, destination: str, carrier: str | None = None) -> dict:
        args = {"origin": origin, "destination": destination}
        if carrier:
            args["carrier"] = carrier
        return await call_shipping_tool("route_schedule_lookup", args)

    async def eta_monitor(self, vessel_id: str) -> dict:
        return await call_shipping_tool("eta_monitor", {"vessel_id": vessel_id})


class NewsMCPClient:
    """High-level client for news MCP server tools."""

    async def search_news(self, keywords: list[str], region: str | None = None, days_back: int = 7) -> dict:
        args = {"keywords": keywords, "days_back": days_back}
        if region:
            args["region"] = region
        return await call_news_tool("geopolitical_news_search", args)

    async def risk_score(self, article_text: str) -> dict:
        return await call_news_tool("news_risk_score", {"article_text": article_text})

    async def conflict_monitor(self, region: str | None = None) -> dict:
        args = {}
        if region:
            args["region"] = region
        return await call_news_tool("conflict_disaster_monitor", args)

    async def regional_risk(self, region: str) -> dict:
        return await call_news_tool("regional_risk_assessment", {"region": region})


class OperationalMCPClient:
    """High-level client for operational intelligence MCP server tools.

    Provides access to:
    - Port dwell time prediction (event + yard utilization → unloading delay)
    - EU ETS carbon cost calculation (route diversion → carbon tax delta)
    - Canal/strait restriction monitoring (Panama draft, Suez status, Malacca)
    - Logistics action lookup (inland transport, port diversion, intermodal)
    """

    async def dwell_time_predict(
        self,
        port_code: str,
        vessel_teu: int | None = None,
        event_type: str | None = None,
        event_probability: float | None = None,
        strike_duration_hours: int | None = None,
    ) -> dict:
        args = {"port_code": port_code}
        if vessel_teu is not None:
            args["vessel_teu"] = vessel_teu
        if event_type:
            args["event_type"] = event_type
        if event_probability is not None:
            args["event_probability"] = event_probability
        if strike_duration_hours is not None:
            args["strike_duration_hours"] = strike_duration_hours
        return await call_operational_tool("dwell_time_predict", args)

    async def carbon_cost_calculate(
        self,
        origin: str,
        destination: str,
        vessel_teu: int | None = None,
        vessel_type: str = "container",
        route_standard: str = "suez",
        route_diversion: str = "cape",
        speed_knots: float = 14.0,
    ) -> dict:
        args = {
            "origin": origin,
            "destination": destination,
            "vessel_type": vessel_type,
            "route_standard": route_standard,
            "route_diversion": route_diversion,
            "speed_knots": speed_knots,
        }
        if vessel_teu is not None:
            args["vessel_teu"] = vessel_teu
        return await call_operational_tool("carbon_cost_calculate", args)

    async def canal_restriction_check(
        self,
        canal: str = "panama",
        vessel_draft_ft: float | None = None,
        vessel_beam_ft: float | None = None,
        vessel_type: str = "neopanamax_container",
    ) -> dict:
        args = {"canal": canal, "vessel_type": vessel_type}
        if vessel_draft_ft is not None:
            args["vessel_draft_ft"] = vessel_draft_ft
        if vessel_beam_ft is not None:
            args["vessel_beam_ft"] = vessel_beam_ft
        return await call_operational_tool("canal_restriction_check", args)

    async def logistics_action_lookup(
        self,
        action_type: str,
        origin_port: str | None = None,
        region: str = "eu",
    ) -> dict:
        args = {"action_type": action_type, "region": region}
        if origin_port:
            args["origin_port"] = origin_port
        return await call_operational_tool("logistics_action_lookup", args)
