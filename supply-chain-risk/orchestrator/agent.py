"""Core Risk Prediction Agent.

Coordinates shipping, news, and operational MCP servers with LLM reasoning
to produce comprehensive supply chain risk analyses with:
- Port dwell time predictions (event probability → unloading delay)
- EU ETS carbon cost calculations (route diversion → carbon tax delta)
- Canal/strait restriction monitoring (Panama draft, Suez, Malacca)
- Actionable logistics recommendations with provider links
"""

import asyncio
import json
from datetime import datetime, timezone

from . import llm_client
from .mcp_client import ShippingMCPClient, NewsMCPClient, OperationalMCPClient
from .prompts.risk_analysis import (
    RISK_ANALYST_SYSTEM,
    ROUTE_RISK_PROMPT,
    VESSEL_MONITOR_PROMPT,
    FREEFORM_QUERY_PROMPT,
    GLOBAL_SCAN_PROMPT,
)

# Port code → region mapping for news lookups
PORT_REGIONS = {
    "CN": "East Asia", "HK": "East Asia", "TW": "East Asia",
    "JP": "East Asia", "KR": "East Asia",
    "SG": "Southeast Asia", "VN": "Southeast Asia", "MY": "Southeast Asia",
    "NL": "Northern Europe", "DE": "Northern Europe", "BE": "Northern Europe",
    "GB": "Northern Europe",
    "US": "North America",
    "AE": "Middle East", "SA": "Middle East", "EG": "Middle East",
    "IN": "South Asia", "LK": "South Asia",
    "AU": "Oceania",
    "PA": "Central America",
    "ZA": "East Africa",
}

# Port code → country region for logistics lookup
PORT_LOGISTICS_REGION = {
    "DE": "eu", "NL": "eu", "BE": "eu", "GB": "eu", "FR": "eu",
    "ES": "eu", "IT": "eu",
    "US": "us",
}

# Route → canal dependency mapping
ROUTE_CANAL_DEPENDENCIES = {
    ("East Asia", "Northern Europe"): ["suez"],
    ("East Asia", "North America"): ["panama"],
    ("Southeast Asia", "Northern Europe"): ["suez"],
    ("Southeast Asia", "North America"): ["panama"],
    ("North America", "East Asia"): ["panama"],
    ("South Asia", "Northern Europe"): ["suez"],
}

# Monitored routes for global scan
MONITORED_ROUTES = [
    ("CNSHA", "NLRTM", "Asia-Europe"),
    ("CNSZX", "USLAX", "Transpacific"),
    ("CNSHA", "USLAX", "Transpacific"),
    ("SGSIN", "NLRTM", "Southeast Asia-Europe"),
    ("USNYC", "BEANR", "Transatlantic"),
]


def _port_to_region(port_code: str) -> str:
    country = port_code[:2]
    return PORT_REGIONS.get(country, "Global")


def _port_to_logistics_region(port_code: str) -> str:
    country = port_code[:2]
    return PORT_LOGISTICS_REGION.get(country, "eu")


def _detect_event_from_news(news_data: dict, port_code: str) -> tuple[str | None, float | None, int | None]:
    """Extract disruption event type and probability from news for a given port.

    Returns (event_type, probability, strike_duration_hours).
    """
    port_name_map = {
        "DEHAM": ["Hamburg", "HHLA", "ver.di"],
        "NLRTM": ["Rotterdam", "FNV"],
        "USLAX": ["Los Angeles", "Long Beach", "ILWU", "chassis"],
        "SGSIN": ["Singapore"],
        "CNSHA": ["Shanghai", "typhoon"],
    }

    search_terms = port_name_map.get(port_code.upper(), [])
    if not search_terms:
        return None, None, None

    for article in news_data.get("articles", []):
        text = f"{article.get('title', '')} {article.get('summary', '')}".lower()
        if not any(term.lower() in text for term in search_terms):
            continue

        category = article.get("risk_category", "")
        score = article.get("risk_score", 0)
        probability = score / 100.0

        if category == "Labor Dispute":
            # Detect strike duration from text
            if "72-hour" in text or "72 hour" in text:
                return "strike_72h", probability, 72
            elif "unlimited" in text or "indefinite" in text:
                return "strike_unlimited", probability, None
            elif "warning" in text or "24" in text:
                return "strike_24h", probability, 24
            else:
                return "strike_72h", probability, 72
        elif category == "Natural Disaster":
            if "typhoon" in text or "hurricane" in text:
                return "typhoon", probability, None
        elif category in ("Port Congestion", "Infrastructure"):
            if "congestion" in text or "chassis" in text:
                return "congestion", probability, None

    return None, None, None


def _detect_route_canals(origin_region: str, dest_region: str) -> list[str]:
    """Detect which canals a route depends on."""
    key = (origin_region, dest_region)
    return ROUTE_CANAL_DEPENDENCIES.get(key, [])


def _detect_diversion_params(origin: str, destination: str, origin_region: str, dest_region: str) -> dict | None:
    """Determine standard vs diversion route for carbon cost calculation."""
    # Asia → Europe: Suez vs Cape
    if origin_region == "East Asia" and dest_region == "Northern Europe":
        return {"route_standard": "suez", "route_diversion": "cape"}
    if origin_region == "Southeast Asia" and dest_region == "Northern Europe":
        return {"route_standard": "suez", "route_diversion": "cape"}
    # Asia → US East Coast: Panama vs Suez
    if origin_region == "East Asia" and "US" in destination and ("NYC" in destination or "SAV" in destination):
        return {"route_standard": "panama", "route_diversion": "suez"}
    return None


def _format_json(data: dict) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False, default=str)


def _safe_result(result, fallback: dict | None = None) -> dict:
    """Safely unwrap an asyncio.gather result — convert exceptions to error dicts."""
    if isinstance(result, Exception):
        return fallback or {"status": "error", "error": str(result), "degraded": True}
    return result


def _degraded_notice(data: dict) -> str:
    """Return a notice string if data is degraded (from a failed MCP call)."""
    if isinstance(data, dict) and data.get("degraded"):
        return f" [DEGRADED: {data.get('error', 'unknown')}]"
    return ""


class RiskPredictionAgent:
    def __init__(self):
        self.shipping = ShippingMCPClient()
        self.news = NewsMCPClient()
        self.ops = OperationalMCPClient()

    async def analyze_route_risk(self, origin: str, destination: str, carrier: str | None = None) -> dict:
        """Comprehensive risk analysis for a shipping route.

        Enhanced with:
        - Destination port dwell time prediction (event + yard utilization)
        - EU ETS carbon cost for route diversions
        - Canal restriction checks for route-dependent canals
        - Actionable logistics alternatives linked to recommendations
        """
        origin_region = _port_to_region(origin)
        dest_region = _port_to_region(destination)

        # Gather keywords for news search based on route
        route_keywords = [origin, destination]
        if "SG" in origin or "SG" in destination:
            route_keywords.extend(["Singapore", "Malacca"])
        if origin_region == "East Asia" and dest_region == "Northern Europe":
            route_keywords.extend(["Red Sea", "Suez Canal", "Houthi"])
        if "US" in origin or "US" in destination:
            route_keywords.extend(["tariff", "port congestion"])
        # Add carbon/ETS keywords for EU-bound routes
        if dest_region == "Northern Europe":
            route_keywords.extend(["carbon", "EU ETS", "emission"])
        # Add Panama keywords for relevant routes
        canals = _detect_route_canals(origin_region, dest_region)
        if "panama" in canals:
            route_keywords.extend(["Panama Canal", "draft", "water level"])

        # ── Phase 1: Parallel data gathering from all three MCP servers ──
        results = await asyncio.gather(
            self.shipping.route_schedule(origin, destination, carrier),
            self.shipping.port_congestion(origin),
            self.shipping.port_congestion(destination),
            self.news.search_news(route_keywords),
            self.news.regional_risk(origin_region),
            self.news.regional_risk(dest_region) if origin_region != dest_region else asyncio.coroutine(lambda: {"status": "skipped"})(),
            self.news.conflict_monitor(),
            return_exceptions=True,
        )

        # Handle exceptions gracefully
        for i, r in enumerate(results):
            if isinstance(r, Exception):
                results[i] = {"error": str(r)}
        schedules, origin_port, dest_port, news, origin_risk, dest_risk, conflicts = results

        # ── Phase 2: Operational intelligence (depends on news data for event detection) ──
        # Detect disruption events from news for dwell time prediction
        event_type, event_prob, strike_hours = _detect_event_from_news(news, destination)

        # Determine vessel TEU from schedules (use first matching vessel)
        vessel_teu = None
        if schedules.get("schedules"):
            # Look up vessel TEU from the schedule data
            first_vessel = schedules["schedules"][0].get("vessel", "")
            vessel_teu = _guess_vessel_teu(first_vessel)

        # Build operational tasks
        ops_tasks = []

        # 1. Dwell time prediction for destination port
        ops_tasks.append(
            self.ops.dwell_time_predict(
                port_code=destination,
                vessel_teu=vessel_teu,
                event_type=event_type,
                event_probability=event_prob,
                strike_duration_hours=strike_hours,
            )
        )

        # 2. Carbon cost calculation (if diversion route is relevant)
        diversion_params = _detect_diversion_params(origin, destination, origin_region, dest_region)
        if diversion_params:
            ops_tasks.append(
                self.ops.carbon_cost_calculate(
                    origin=origin,
                    destination=destination,
                    vessel_teu=vessel_teu,
                    **diversion_params,
                )
            )
        else:
            ops_tasks.append(asyncio.coroutine(lambda: {"status": "not_applicable"})())

        # 3. Canal restriction checks
        canal_tasks = []
        for canal in canals:
            canal_tasks.append(self.ops.canal_restriction_check(canal=canal))
        if not canal_tasks:
            canal_tasks.append(asyncio.coroutine(lambda: {"status": "no_canal_dependency"})())

        # 4. Logistics action lookup for destination region
        dest_logistics_region = _port_to_logistics_region(destination)
        ops_tasks.append(
            self.ops.logistics_action_lookup(
                action_type="port_diversion",
                origin_port=destination,
                region=dest_logistics_region,
            )
        )
        ops_tasks.append(
            self.ops.logistics_action_lookup(
                action_type="inland_transport",
                region=dest_logistics_region,
            )
        )

        # Run all operational tasks in parallel
        all_ops = await asyncio.gather(
            *ops_tasks, *canal_tasks,
            return_exceptions=True,
        )

        # Unpack results with graceful degradation
        n_base = len(ops_tasks)
        for i, r in enumerate(all_ops):
            all_ops[i] = _safe_result(r, {"status": "unavailable", "degraded": True, "error": str(r) if isinstance(r, Exception) else ""})

        dwell_data = all_ops[0]
        carbon_data = all_ops[1]
        port_diversion_data = all_ops[2]
        inland_transport_data = all_ops[3]
        canal_results = all_ops[n_base:]

        # Log degraded components for monitoring
        degraded = []
        if dwell_data.get("degraded"):
            degraded.append("dwell_time")
        if carbon_data.get("degraded"):
            degraded.append("carbon_cost")
        if any(c.get("degraded") for c in canal_results if isinstance(c, dict)):
            degraded.append("canal_check")
        if degraded:
            import logging
            logging.getLogger(__name__).warning(f"Degraded operational data sources: {degraded}")

        # ── Phase 3: LLM synthesis with enriched data ──
        prompt = ROUTE_RISK_PROMPT.format(
            origin=origin,
            destination=destination,
            schedules_data=_format_json(schedules),
            origin_port_data=_format_json(origin_port),
            dest_port_data=_format_json(dest_port),
            news_data=_format_json(news),
            regional_risk_data=_format_json({"origin": origin_risk, "destination": dest_risk}),
            conflict_data=_format_json(conflicts),
            dwell_time_data=_format_json(dwell_data),
            carbon_cost_data=_format_json(carbon_data),
            canal_restriction_data=_format_json(canal_results),
            logistics_actions_data=_format_json({
                "port_diversion": port_diversion_data,
                "inland_transport": inland_transport_data,
            }),
        )

        analysis = llm_client.chat_json(
            messages=[
                {"role": "system", "content": RISK_ANALYST_SYSTEM},
                {"role": "user", "content": prompt},
            ],
            temperature=0.3,
        )

        analysis["generated_at"] = datetime.now(timezone.utc).isoformat()
        analysis["data_sources"] = {
            "schedules_count": schedules.get("count", 0),
            "news_articles": news.get("count", 0),
            "active_conflicts": conflicts.get("count", 0),
            "dwell_time_model": dwell_data.get("status") == "ok",
            "carbon_cost_model": carbon_data.get("status") == "ok",
            "canal_checks": len([c for c in canal_results if isinstance(c, dict) and c.get("status") == "ok"]),
            "logistics_providers": (
                len(port_diversion_data.get("alternatives", []))
                + len(inland_transport_data.get("providers", []))
            ),
            "degraded_sources": degraded if degraded else None,
        }

        return analysis

    async def monitor_vessel(self, vessel_id: str) -> dict:
        """Monitor a specific vessel's status and risk exposure.

        Enhanced with dwell time prediction at destination and carbon cost awareness.
        """
        # Get vessel data
        vessel_data = await self.shipping.vessel_track(vessel_id)
        eta_data = await self.shipping.eta_monitor(vessel_id)

        # Determine vessel's current region and destination for risk context
        dest_code = ""
        vessel_teu = None
        if vessel_data.get("vessels"):
            v = vessel_data["vessels"][0]
            dest_code = v.get("destination_port_code", "")
            vessel_teu = v.get("capacity", {}).get("teu")
            region = _port_to_region(dest_code)
        else:
            region = "Global"

        # Phase 1: News + regional risk
        regional_risk, conflicts, dest_news = await asyncio.gather(
            self.news.regional_risk(region),
            self.news.conflict_monitor(region),
            self.news.search_news([dest_code, region], days_back=3) if dest_code else asyncio.coroutine(lambda: {"articles": []})(),
        )

        # Phase 2: Operational intelligence for destination port
        ops_tasks = []

        # Dwell time at destination
        event_type, event_prob, strike_hours = _detect_event_from_news(dest_news, dest_code)
        ops_tasks.append(
            self.ops.dwell_time_predict(
                port_code=dest_code,
                vessel_teu=vessel_teu,
                event_type=event_type,
                event_probability=event_prob,
                strike_duration_hours=strike_hours,
            ) if dest_code else asyncio.coroutine(lambda: {"status": "no_destination"})()
        )

        # Logistics alternatives at destination
        dest_logistics_region = _port_to_logistics_region(dest_code) if dest_code else "eu"
        ops_tasks.append(
            self.ops.logistics_action_lookup(
                action_type="port_diversion",
                origin_port=dest_code,
                region=dest_logistics_region,
            )
        )

        dwell_data, logistics_data = await asyncio.gather(*ops_tasks, return_exceptions=True)
        if isinstance(dwell_data, Exception):
            dwell_data = {"error": str(dwell_data)}
        if isinstance(logistics_data, Exception):
            logistics_data = {"error": str(logistics_data)}

        prompt = VESSEL_MONITOR_PROMPT.format(
            vessel_data=_format_json(vessel_data),
            eta_data=_format_json(eta_data),
            regional_risk_data=_format_json(regional_risk),
            conflict_data=_format_json(conflicts),
            dwell_time_data=_format_json(dwell_data),
            logistics_actions_data=_format_json(logistics_data),
        )

        analysis = llm_client.chat_json(
            messages=[
                {"role": "system", "content": RISK_ANALYST_SYSTEM},
                {"role": "user", "content": prompt},
            ],
            temperature=0.3,
        )

        analysis["generated_at"] = datetime.now(timezone.utc).isoformat()
        return analysis

    async def global_risk_scan(self) -> dict:
        """Scan all monitored routes and produce a global risk summary.

        Enhanced with canal status, carbon market, and dwell time hotspots.
        """
        # Get global conflict overview and key port congestion
        conflicts = await self.news.conflict_monitor()

        # Get regional risk for key regions
        key_regions = ["Middle East", "East Asia", "Northern Europe", "North America", "Southeast Asia"]
        regional_tasks = [self.news.regional_risk(r) for r in key_regions]
        regional_results = await asyncio.gather(*regional_tasks, return_exceptions=True)

        regional_risks = {}
        for region, result in zip(key_regions, regional_results):
            if not isinstance(result, Exception):
                regional_risks[region] = result

        # Get congestion for major ports
        major_ports = ["CNSHA", "SGSIN", "NLRTM", "USLAX", "AEJEA", "DEHAM"]
        port_tasks = [self.shipping.port_congestion(p) for p in major_ports]
        port_results = await asyncio.gather(*port_tasks, return_exceptions=True)

        congestion = {}
        for port, result in zip(major_ports, port_results):
            if not isinstance(result, Exception):
                congestion[port] = result

        # Get latest news headlines
        news = await self.news.search_news(
            keywords=["shipping", "port", "trade", "maritime"],
            days_back=3,
        )

        headlines = []
        for article in news.get("articles", [])[:10]:
            headlines.append(f"[{article['risk_category']}] {article['title']} (Risk: {article['risk_score']})")

        # ── Operational intelligence for global scan ──
        canal_panama, canal_suez, canal_malacca = await asyncio.gather(
            self.ops.canal_restriction_check(canal="panama"),
            self.ops.canal_restriction_check(canal="suez"),
            self.ops.canal_restriction_check(canal="malacca"),
            return_exceptions=True,
        )
        for i, r in enumerate([canal_panama, canal_suez, canal_malacca]):
            if isinstance(r, Exception):
                if i == 0:
                    canal_panama = {"error": str(r)}
                elif i == 1:
                    canal_suez = {"error": str(r)}
                else:
                    canal_malacca = {"error": str(r)}

        # Carbon cost sample: Asia-Europe diversion
        carbon_sample = await self.ops.carbon_cost_calculate(
            origin="CNSHA", destination="NLRTM",
            vessel_teu=20000,
            route_standard="suez", route_diversion="cape",
        )

        # Dwell time hotspots for key ports
        dwell_tasks = [self.ops.dwell_time_predict(port_code=p) for p in ["DEHAM", "USLAX", "SGSIN"]]
        dwell_results = await asyncio.gather(*dwell_tasks, return_exceptions=True)
        dwell_hotspots = {}
        for port, result in zip(["DEHAM", "USLAX", "SGSIN"], dwell_results):
            if not isinstance(result, Exception):
                dwell_hotspots[port] = result

        prompt = GLOBAL_SCAN_PROMPT.format(
            conflicts=_format_json(conflicts),
            regional_risks=_format_json(regional_risks),
            congestion_data=_format_json(congestion),
            headlines="\n".join(headlines),
            canal_status=_format_json({
                "panama": canal_panama,
                "suez": canal_suez,
                "malacca": canal_malacca,
            }),
            carbon_market=_format_json(carbon_sample),
            dwell_hotspots=_format_json(dwell_hotspots),
        )

        analysis = llm_client.chat_json(
            messages=[
                {"role": "system", "content": RISK_ANALYST_SYSTEM},
                {"role": "user", "content": prompt},
            ],
            temperature=0.3,
        )

        analysis["generated_at"] = datetime.now(timezone.utc).isoformat()
        analysis["monitored_routes"] = [r[2] for r in MONITORED_ROUTES]
        return analysis

    async def freeform_query(self, query: str) -> str:
        """Handle a free-form natural language query about supply chain risks.

        Enhanced: auto-detects when to include operational data (dwell time, carbon, canals).
        """
        keywords = _extract_keywords(query)

        # Gather relevant data
        news = await self.news.search_news(keywords, days_back=7)
        conflicts = await self.news.conflict_monitor()

        # Try to find relevant shipping data
        shipping_data = {}
        for kw in keywords:
            if len(kw) == 5 and kw.isupper():
                port_data = await self.shipping.port_congestion(kw)
                shipping_data[kw] = port_data

        # Auto-detect operational queries
        ops_data = {}
        query_lower = query.lower()

        if any(t in query_lower for t in ["dwell", "unload", "wait", "berth", "strike", "cargo handling"]):
            for kw in keywords:
                if len(kw) == 5 and kw.isupper():
                    dwell = await self.ops.dwell_time_predict(port_code=kw)
                    ops_data[f"dwell_time_{kw}"] = dwell

        if any(t in query_lower for t in ["carbon", "emission", "ets", "green", "co2", "碳"]):
            ops_data["carbon_info"] = await self.ops.carbon_cost_calculate(
                origin="CNSHA", destination="NLRTM", vessel_teu=20000,
            )

        if any(t in query_lower for t in ["panama", "canal", "draft", "水位", "吃水"]):
            ops_data["panama_canal"] = await self.ops.canal_restriction_check(canal="panama")

        if any(t in query_lower for t in ["suez", "红海", "苏伊士"]):
            ops_data["suez_canal"] = await self.ops.canal_restriction_check(canal="suez")

        prompt = FREEFORM_QUERY_PROMPT.format(
            query=query,
            shipping_data=_format_json(shipping_data) if shipping_data else "No specific shipping data requested",
            news_data=_format_json(news),
            risk_data=_format_json(conflicts),
            operational_data=_format_json(ops_data) if ops_data else "No operational data queried",
        )

        response = llm_client.chat(
            messages=[
                {"role": "system", "content": RISK_ANALYST_SYSTEM},
                {"role": "user", "content": prompt},
            ],
            temperature=0.4,
        )

        return response


# ── Vessel TEU lookup helper ──
_VESSEL_TEU_MAP = {
    "COSCO SHIPPING UNIVERSE": 21237,
    "EVER GIVEN": 20124,
    "MSC GULSUN": 23756,
    "HMM ALGECIRAS": 23964,
    "CMA CGM JACQUES SAADE": 23112,
    "MAERSK MC-KINNEY MOLLER": 18340,
    "ONE INNOVATION": 24136,
    "YANG MING WITNESS": 15300,
    "OOCL HONG KONG": 21413,
    "EVERGREEN TRITON": 24188,
    "HAPAG-LLOYD BERLIN EXPRESS": 13169,
    "ZIM MOUNT EVEREST": 15500,
    "MSC IRINA": 24346,
    "WAN HAI 625": 7024,
    "SITC TOKYO": 4253,
}


def _guess_vessel_teu(vessel_name: str) -> int | None:
    """Look up vessel TEU from known vessels."""
    return _VESSEL_TEU_MAP.get(vessel_name.upper().strip())


def _extract_keywords(text: str) -> list[str]:
    """Extract relevant keywords from a query for data gathering."""
    shipping_terms = {
        "red sea", "suez", "panama", "shanghai", "singapore", "rotterdam",
        "houthi", "typhoon", "strike", "tariff", "congestion", "delay",
        "piracy", "sanctions", "drought", "maersk", "cosco", "msc",
        "evergreen", "cma cgm", "hapag", "one", "yang ming",
        "container", "tanker", "bulk", "lng",
        "carbon", "ets", "emission", "dwell", "draft", "hamburg",
    }

    words = text.lower().split()
    found = []
    text_lower = text.lower()

    for term in shipping_terms:
        if term in text_lower:
            found.append(term)

    if not found:
        stop_words = {"the", "a", "an", "is", "are", "what", "how", "will", "can", "do", "about", "for", "on", "in", "to", "of", "and", "or"}
        found = [w for w in words if w not in stop_words and len(w) > 3][:5]

    return found[:10]
