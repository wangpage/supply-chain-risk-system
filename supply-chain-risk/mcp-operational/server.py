#!/usr/bin/env python3
"""Operational Intelligence MCP Server.

Provides 4 tools for actionable supply chain cost & constraint analysis:
- dwell_time_predict: Predict port dwell time factoring in events and yard utilization
- carbon_cost_calculate: Calculate EU ETS carbon tax cost for route diversions
- canal_restriction_check: Check Panama Canal draft restrictions and transit availability
- logistics_action_lookup: Get actionable logistics alternatives with cost estimates
"""

import json
import math
from pathlib import Path
from datetime import datetime, timezone

from mcp.server.fastmcp import FastMCP

mcp = FastMCP(
    "operational-intelligence",
    instructions="Operational supply chain intelligence: dwell time prediction, carbon tax calculation, canal restrictions, and logistics actions",
)

DATA_DIR = Path(__file__).parent / "data"


def _load_json(filename: str):
    with open(DATA_DIR / filename, "r", encoding="utf-8") as f:
        return json.load(f)


def _get_dwell_data() -> list:
    return _load_json("mock_dwell_time.json")


def _get_carbon_data() -> dict:
    return _load_json("mock_carbon_data.json")


def _get_canal_data() -> dict:
    return _load_json("mock_canal_restrictions.json")


# ──────────────────────────────────────────────
# Tool 1: Dwell Time Prediction
# ──────────────────────────────────────────────
@mcp.tool()
def dwell_time_predict(
    port_code: str,
    vessel_teu: int | None = None,
    event_type: str | None = None,
    event_probability: float | None = None,
    strike_duration_hours: int | None = None,
) -> dict:
    """Predict port dwell time (hours from berth to gate-out) considering
    yard utilization, vessel size, and disruption events (strikes, congestion).

    This goes beyond ETA — a vessel can arrive on time but sit idle for days
    if the port can't unload it.

    Args:
        port_code: UN/LOCODE (e.g., DEHAM, NLRTM, USLAX, SGSIN, CNSHA)
        vessel_teu: TEU capacity of the vessel (affects handling time)
        event_type: Optional disruption type: "strike_24h", "strike_72h", "strike_unlimited", "congestion", "typhoon"
        event_probability: Probability of the event occurring (0.0-1.0)
        strike_duration_hours: Override strike duration in hours (if known from union notice)

    Returns:
        Predicted dwell time breakdown: baseline, event impact, yard utilization penalty,
        recovery time, confidence interval, and historical comparisons.
    """
    dwell_data = _get_dwell_data()

    port = None
    for p in dwell_data:
        if p["port_code"] == port_code.upper().strip():
            port = p
            break

    if not port:
        available = [p["port_code"] for p in dwell_data]
        return {
            "status": "not_found",
            "message": f"No dwell time model for port '{port_code}'",
            "available_ports": available,
        }

    model = port["dwell_time_model"]
    yard_util = port["current_yard_utilization"]

    # Base dwell time
    base_hours = model["base_hours"]

    # Vessel size factor
    size_factor = 1.0
    if vessel_teu:
        if vessel_teu >= 20000:
            size_factor = model["vessel_size_factor"]["above_20000_teu"]
        elif vessel_teu >= 15000:
            size_factor = model["vessel_size_factor"]["15000_to_20000_teu"]
        elif vessel_teu >= 10000:
            size_factor = model["vessel_size_factor"]["10000_to_15000_teu"]
        else:
            size_factor = model["vessel_size_factor"]["below_10000_teu"]

    # Yard utilization penalty
    yard_penalty_hours = 0.0
    if yard_util > model["yard_utilization_threshold"]:
        excess_pct = (yard_util - model["yard_utilization_threshold"]) * 100
        yard_penalty_hours = excess_pct * model["yard_utilization_penalty_per_pct"]
        # Non-linear: when > 90%, penalty accelerates
        if yard_util > 0.90:
            yard_penalty_hours *= 1.8

    # Event impact
    event_hours = 0.0
    recovery_hours = 0.0
    strike_multiplier = 1.0

    if event_type:
        prob = event_probability if event_probability is not None else 1.0

        if event_type == "strike_24h":
            strike_multiplier = model["strike_multiplier_24h"]
        elif event_type == "strike_72h":
            strike_multiplier = model["strike_multiplier_72h"]
        elif event_type == "strike_unlimited":
            strike_multiplier = model["strike_multiplier_unlimited"]
        elif event_type == "congestion":
            strike_multiplier = 1.5
        elif event_type == "typhoon":
            strike_multiplier = 2.5

        if strike_duration_hours:
            # Use actual duration if provided
            event_hours = strike_duration_hours * strike_multiplier * 0.5
        else:
            event_hours = base_hours * (strike_multiplier - 1.0)

        event_hours *= prob  # Weight by probability

        # Recovery time (port needs extra time to clear backlog after event)
        recovery_hours = event_hours * model["recovery_factor"] * 0.3

    # Total prediction
    predicted_hours = (base_hours * size_factor) + yard_penalty_hours + event_hours + recovery_hours
    predicted_days = predicted_hours / 24.0

    # Confidence interval
    if event_probability and event_probability < 1.0:
        # Wide interval when event is uncertain
        low_hours = base_hours * size_factor + yard_penalty_hours
        high_hours = (base_hours * size_factor * strike_multiplier) + yard_penalty_hours + (recovery_hours / (event_probability or 0.5))
    else:
        low_hours = predicted_hours * 0.8
        high_hours = predicted_hours * 1.3

    # Find relevant historical events
    relevant_history = []
    for evt in port["historical_events"]:
        if event_type and "strike" in event_type and evt["event_type"] in ("labor_strike", "labor_slowdown"):
            relevant_history.append({
                "date": evt["event_date"],
                "type": evt["event_type"],
                "duration_days": evt["duration_days"],
                "peak_dwell_hours": evt["peak_dwell_hours"],
                "recovery_days": evt["recovery_days"],
                "notes": evt["notes"],
            })

    return {
        "status": "ok",
        "port": {
            "code": port["port_code"],
            "name": port["port_name"],
            "current_yard_utilization": yard_util,
            "utilization_status": "critical" if yard_util >= 0.90 else "high" if yard_util >= 0.80 else "normal",
        },
        "prediction": {
            "total_dwell_hours": round(predicted_hours, 1),
            "total_dwell_days": round(predicted_days, 1),
            "breakdown": {
                "base_dwell_hours": round(base_hours * size_factor, 1),
                "yard_utilization_penalty_hours": round(yard_penalty_hours, 1),
                "event_impact_hours": round(event_hours, 1),
                "post_event_recovery_hours": round(recovery_hours, 1),
            },
            "confidence_interval": {
                "low_hours": round(low_hours, 1),
                "high_hours": round(high_hours, 1),
                "low_days": round(low_hours / 24, 1),
                "high_days": round(high_hours / 24, 1),
            },
        },
        "vessel_size_factor": size_factor,
        "event_scenario": {
            "type": event_type,
            "probability": event_probability,
            "strike_multiplier": strike_multiplier,
        },
        "terminals": port["terminals"],
        "historical_comparison": relevant_history,
        "query_time": datetime.now(timezone.utc).isoformat(),
    }


# ──────────────────────────────────────────────
# Tool 2: Carbon Cost Calculator (EU ETS)
# ──────────────────────────────────────────────
@mcp.tool()
def carbon_cost_calculate(
    origin: str,
    destination: str,
    vessel_teu: int | None = None,
    vessel_type: str = "container",
    route_standard: str = "suez",
    route_diversion: str = "cape",
    speed_knots: float = 14.0,
) -> dict:
    """Calculate the EU ETS carbon tax cost for a voyage, including the extra
    cost of route diversions (e.g., Cape of Good Hope vs Suez Canal).

    Critical for 2026: EU ETS maritime coverage is now 100% for EU port calls.

    Args:
        origin: Origin port code (e.g., CNSHA)
        destination: Destination port code (e.g., NLRTM)
        vessel_teu: TEU capacity (used to select consumption profile)
        vessel_type: "container", "bulk", "tanker", or "lng"
        route_standard: Standard route: "suez", "panama", "direct"
        route_diversion: Diversion route: "cape", "suez", "panama", "direct"
        speed_knots: Average sailing speed

    Returns:
        Carbon cost breakdown: standard route cost, diversion route cost,
        incremental carbon tax, fuel consumption delta, total extra cost.
    """
    carbon = _get_carbon_data()
    eua_price = carbon["eu_ets"]["current_eua_price_eur"]
    eu_ports = carbon["eu_port_list"]

    # Determine if EU ETS applies (at least one port must be EU)
    origin_upper = origin.upper().strip()
    dest_upper = destination.upper().strip()
    origin_is_eu = origin_upper in eu_ports
    dest_is_eu = dest_upper in eu_ports

    if not origin_is_eu and not dest_is_eu:
        ets_coverage = 0.0
        ets_note = "Neither port is in the EU; EU ETS does not apply to this voyage"
    elif origin_is_eu and dest_is_eu:
        ets_coverage = 1.0
        ets_note = "Both ports are EU; 100% of voyage emissions are covered"
    else:
        ets_coverage = 0.5
        ets_note = "One EU port: 50% of voyage emissions are covered by EU ETS"

    # Select vessel consumption profile
    profile_key = _select_consumption_profile(vessel_teu, vessel_type)
    profile = carbon["vessel_consumption_profiles"][profile_key]
    daily_fuel = profile["daily_consumption_tons"] if speed_knots >= 13 else profile["eco_speed_consumption_tons"]
    fuel_type = profile["fuel_type"]
    co2_factor = carbon["emission_factors"][f"{fuel_type.lower()}_co2_kg_per_ton"]

    # Find route distances
    route_key_std = f"{origin_upper}_{dest_upper}_{route_standard}".replace("-", "_")
    route_key_div = f"{origin_upper}_{dest_upper}_{route_diversion}".replace("-", "_")
    delta_key = f"{origin_upper}_{dest_upper}_delta_nm"

    distances = carbon["route_distances_nm"]

    dist_standard = distances.get(route_key_std)
    dist_diversion = distances.get(route_key_div)
    dist_delta = distances.get(delta_key)

    # Fallback: estimate from delta
    if dist_standard and not dist_diversion and dist_delta:
        dist_diversion = dist_standard + dist_delta
    elif not dist_standard and not dist_diversion:
        return {
            "status": "no_route_data",
            "message": f"No distance data for {origin_upper} → {dest_upper}. Available route keys: {list(distances.keys())}",
            "eua_price_eur": eua_price,
        }

    def _calc_voyage(distance_nm: float) -> dict:
        days = distance_nm / (speed_knots * 24)
        fuel_tons = days * daily_fuel
        co2_tons = fuel_tons * co2_factor / 1000  # kg to tons
        ets_co2 = co2_tons * ets_coverage
        carbon_cost_eur = ets_co2 * eua_price
        return {
            "distance_nm": distance_nm,
            "transit_days": round(days, 1),
            "fuel_consumption_tons": round(fuel_tons, 1),
            "co2_emissions_tons": round(co2_tons, 1),
            "ets_covered_co2_tons": round(ets_co2, 1),
            "carbon_cost_eur": round(carbon_cost_eur, 0),
            "carbon_cost_usd": round(carbon_cost_eur * 1.09, 0),  # EUR/USD approx
        }

    result = {"status": "ok"}

    if dist_standard:
        result["standard_route"] = {
            "name": route_standard,
            **_calc_voyage(dist_standard),
        }

    if dist_diversion:
        result["diversion_route"] = {
            "name": route_diversion,
            **_calc_voyage(dist_diversion),
        }

    if dist_standard and dist_diversion:
        std = result["standard_route"]
        div = result["diversion_route"]
        result["diversion_impact"] = {
            "extra_distance_nm": dist_diversion - dist_standard,
            "extra_transit_days": round(div["transit_days"] - std["transit_days"], 1),
            "extra_fuel_tons": round(div["fuel_consumption_tons"] - std["fuel_consumption_tons"], 1),
            "extra_co2_tons": round(div["co2_emissions_tons"] - std["co2_emissions_tons"], 1),
            "extra_carbon_cost_eur": round(div["carbon_cost_eur"] - std["carbon_cost_eur"], 0),
            "extra_carbon_cost_usd": round(div["carbon_cost_usd"] - std["carbon_cost_usd"], 0),
            "cost_increase_pct": round((div["carbon_cost_eur"] - std["carbon_cost_eur"]) / max(std["carbon_cost_eur"], 1) * 100, 1),
        }

    result["parameters"] = {
        "vessel_profile": profile["description"],
        "fuel_type": fuel_type,
        "daily_fuel_tons": daily_fuel,
        "speed_knots": speed_knots,
        "eua_price_eur": eua_price,
        "ets_coverage": ets_coverage,
        "ets_note": ets_note,
        "maritime_coverage_2026": carbon["eu_ets"]["maritime_coverage_pct"],
    }

    result["query_time"] = datetime.now(timezone.utc).isoformat()
    return result


def _select_consumption_profile(vessel_teu: int | None, vessel_type: str) -> str:
    if vessel_type == "bulk":
        return "bulk_carrier_capesize"
    elif vessel_type == "tanker":
        return "tanker_vlcc"
    elif vessel_type == "lng":
        return "lng_carrier"

    if vessel_teu:
        if vessel_teu >= 20000:
            return "container_20000_teu_plus"
        elif vessel_teu >= 15000:
            return "container_15000_20000_teu"
        elif vessel_teu >= 10000:
            return "container_10000_15000_teu"
        else:
            return "container_below_10000_teu"

    return "container_15000_20000_teu"  # default


# ──────────────────────────────────────────────
# Tool 3: Canal & Strait Restriction Check
# ──────────────────────────────────────────────
@mcp.tool()
def canal_restriction_check(
    canal: str = "panama",
    vessel_draft_ft: float | None = None,
    vessel_beam_ft: float | None = None,
    vessel_type: str = "neopanamax_container",
) -> dict:
    """Check current canal/strait restrictions and assess vessel transit feasibility.

    Monitors Panama Canal draft restrictions (Gatun Lake levels), Suez Canal
    disruption status, and Malacca Strait constraints.

    Args:
        canal: "panama", "suez", or "malacca"
        vessel_draft_ft: Vessel's loaded draft in feet (for transit feasibility)
        vessel_beam_ft: Vessel beam in feet (for lock fit check)
        vessel_type: "neopanamax_container", "panamax_container", "capesize_bulk", etc.

    Returns:
        Canal status, draft restrictions, transit feasibility, booking availability,
        climate forecast, and alternative routing suggestions.
    """
    canal_data = _get_canal_data()
    canal_key = canal.lower().strip()

    if canal_key == "panama":
        pc = canal_data["panama_canal"]
        lake = pc["gatun_lake"]
        restrictions = pc["draft_restrictions"]
        slots = pc["transit_slots"]
        climate = pc["climate_outlook"]
        advisory = pc["advisory_to_shipping"]

        # Determine which lock set to check
        if "neopanamax" in vessel_type:
            lock_data = restrictions["neopanamax_locks"]
            lock_name = "Neopanamax (Agua Clara / Cocoli)"
        else:
            lock_data = restrictions["panamax_locks"]
            lock_name = "Panamax (Gatun / Miraflores)"

        # Transit feasibility
        can_transit = True
        feasibility_notes = []

        if vessel_draft_ft:
            if vessel_draft_ft > lock_data["current_max_draft_ft"]:
                can_transit = False
                excess = vessel_draft_ft - lock_data["current_max_draft_ft"]
                feasibility_notes.append(
                    f"Vessel draft ({vessel_draft_ft} ft) exceeds max allowed ({lock_data['current_max_draft_ft']} ft) by {excess:.1f} ft. "
                    f"Must reduce cargo or use alternative route."
                )
            else:
                margin = lock_data["current_max_draft_ft"] - vessel_draft_ft
                feasibility_notes.append(f"Draft OK. Margin: {margin:.1f} ft under limit.")

        if vessel_beam_ft:
            if vessel_beam_ft > lock_data["beam_limit_ft"]:
                can_transit = False
                feasibility_notes.append(
                    f"Vessel beam ({vessel_beam_ft} ft) exceeds lock beam limit ({lock_data['beam_limit_ft']} ft). Cannot transit."
                )

        # Vessel class impact
        vessel_impact = pc["vessel_class_impact"].get(vessel_type, {})

        # Payload penalty calculation
        payload_penalty = None
        if vessel_draft_ft and lock_data["is_restricted"]:
            if vessel_draft_ft > lock_data["current_max_draft_ft"]:
                payload_penalty = vessel_impact.get(
                    f"payload_penalty_at_{int(lock_data['current_max_draft_ft'])}ft",
                    "Requires detailed calculation based on vessel specifics"
                )

        return {
            "status": "ok",
            "canal": "Panama Canal",
            "operational_status": pc["status"],
            "gatun_lake": {
                "water_level_ft": lake["current_water_level_ft"],
                "normal_range": lake["normal_range_ft"],
                "trend": lake["trend"],
                "forecast_30d": lake["forecast_30d"],
                "forecast_reason": lake["forecast_reason"],
            },
            "draft_restriction": {
                "lock_set": lock_name,
                "max_draft_ft": lock_data["current_max_draft_ft"],
                "is_restricted": lock_data["is_restricted"],
                "normal_max_ft": lock_data["normal_max_draft_ft"],
            },
            "transit_feasibility": {
                "can_transit": can_transit,
                "notes": feasibility_notes,
                "payload_penalty": payload_penalty,
            },
            "booking": {
                "daily_slots": slots["current_daily_slots"],
                "normal_slots": slots["normal_daily_slots"],
                "avg_wait_days": slots["avg_wait_days"],
                "booking_status": slots["booking_status"],
                "auction_premium_usd": slots["auction_premium_usd"],
            },
            "advisory": {
                "number": advisory["advisory_number"],
                "content": advisory["content"],
                "next_review": advisory["next_review_date"],
            },
            "climate_outlook": climate,
            "historical_restrictions": pc["historical_restrictions"],
            "query_time": datetime.now(timezone.utc).isoformat(),
        }

    elif canal_key == "suez":
        sc = canal_data["suez_canal"]
        return {
            "status": "ok",
            "canal": "Suez Canal",
            "operational_status": sc["status"],
            "transit_status": sc["transit_status"],
            "toll_incentives": sc["toll_incentives"],
            "recommendation": "Due to Houthi attacks, most carriers continue Cape of Good Hope diversions. "
                             "Monitor security situation before routing through Red Sea.",
            "query_time": datetime.now(timezone.utc).isoformat(),
        }

    elif canal_key == "malacca":
        ms = canal_data["malacca_strait"]
        return {
            "status": "ok",
            "canal": "Malacca Strait",
            "operational_status": ms["status"],
            "draft_restriction_ft": ms["draft_restriction_ft"],
            "piracy_risk": ms["piracy_risk"],
            "traffic_density": ms["traffic_density"],
            "notes": ms["notes"],
            "query_time": datetime.now(timezone.utc).isoformat(),
        }

    return {
        "status": "error",
        "message": f"Unknown canal '{canal}'. Supported: panama, suez, malacca",
    }


# ──────────────────────────────────────────────
# Tool 4: Logistics Action Lookup
# ──────────────────────────────────────────────

# Mock logistics providers and cost data
LOGISTICS_PROVIDERS = {
    "inland_transport_eu": [
        {
            "provider": "DB Cargo Logistics",
            "type": "rail",
            "coverage": "Hamburg ↔ Duisburg/Munich/Basel/Milan",
            "lead_time_days": "1-3",
            "cost_per_teu_eur": "450-800",
            "capacity_status": "available",
            "contact": "dbcargo.com/logistics",
            "notes": "Can bypass Rhine barge restrictions during low-water periods",
        },
        {
            "provider": "Kombiverkehr",
            "type": "intermodal_rail",
            "coverage": "Major EU rail corridors",
            "lead_time_days": "2-4",
            "cost_per_teu_eur": "500-900",
            "capacity_status": "available",
            "contact": "kombiverkehr.de",
            "notes": "Largest European intermodal operator",
        },
        {
            "provider": "Contargo",
            "type": "barge_and_rail",
            "coverage": "Rhine/Main/Danube corridor + rail backup",
            "lead_time_days": "2-5",
            "cost_per_teu_eur": "300-600",
            "capacity_status": "limited_barge",
            "contact": "contargo.net",
            "notes": "Barge capacity dependent on Rhine water levels; rail fallback available",
        },
    ],
    "port_diversion_eu": [
        {
            "alternative_port": "BEANR (Antwerp-Bruges)",
            "distance_from_hamburg_km": 580,
            "truck_transit_hours": 6,
            "rail_transit_hours": 12,
            "port_congestion": "moderate",
            "cost_premium_pct": 8,
            "notes": "Best alternative to Hamburg for Northern Europe; deep-water access",
        },
        {
            "alternative_port": "NLRTM (Rotterdam)",
            "distance_from_hamburg_km": 500,
            "truck_transit_hours": 5,
            "rail_transit_hours": 10,
            "port_congestion": "moderate",
            "cost_premium_pct": 5,
            "notes": "Europe's largest port; excellent hinterland connections",
        },
        {
            "alternative_port": "DEBRV (Bremerhaven)",
            "distance_from_hamburg_km": 120,
            "truck_transit_hours": 1.5,
            "rail_transit_hours": 3,
            "port_congestion": "low",
            "cost_premium_pct": 3,
            "notes": "Closest alternative; same labor union risk during nationwide strikes",
        },
    ],
    "us_west_coast_alternatives": [
        {
            "provider": "BNSF Railway",
            "type": "intermodal_rail",
            "coverage": "LA/Long Beach → Chicago/Memphis/Dallas",
            "lead_time_days": "4-6",
            "cost_per_teu_usd": "1800-2500",
            "capacity_status": "tight",
            "notes": "Primary chassis-free option; direct on-dock rail available at some terminals",
        },
        {
            "provider": "Union Pacific",
            "type": "intermodal_rail",
            "coverage": "LA/Long Beach → Midwest/Gulf Coast",
            "lead_time_days": "5-7",
            "cost_per_teu_usd": "1700-2400",
            "capacity_status": "available",
            "notes": "Alternative to BNSF; competitive on southern routes",
        },
    ],
}


@mcp.tool()
def logistics_action_lookup(
    action_type: str,
    origin_port: str | None = None,
    region: str = "eu",
) -> dict:
    """Look up actionable logistics alternatives: inland transport providers,
    port diversion options, and freight rate references.

    Turns risk recommendations into executable actions with real providers.

    Args:
        action_type: "inland_transport", "port_diversion", or "intermodal_rail"
        origin_port: The port in question (e.g., DEHAM for Hamburg)
        region: "eu" or "us"

    Returns:
        List of logistics providers/alternatives with costs, lead times,
        capacity status, and contact information.
    """
    action = action_type.lower().strip()
    region_lower = region.lower().strip()

    if action == "inland_transport":
        if region_lower == "eu":
            providers = LOGISTICS_PROVIDERS["inland_transport_eu"]
        elif region_lower == "us":
            providers = LOGISTICS_PROVIDERS["us_west_coast_alternatives"]
        else:
            providers = []

        return {
            "status": "ok",
            "action_type": action,
            "region": region,
            "providers": providers,
            "note": "Contact providers directly for spot rates. Prices are indicative ranges.",
            "query_time": datetime.now(timezone.utc).isoformat(),
        }

    elif action == "port_diversion":
        if region_lower == "eu":
            alternatives = LOGISTICS_PROVIDERS["port_diversion_eu"]
        else:
            alternatives = []

        # Filter by proximity to origin port if specified
        if origin_port:
            origin_upper = origin_port.upper().strip()
            # Sort by distance from origin port
            for alt in alternatives:
                if origin_upper == "DEHAM":
                    pass  # distances already relative to Hamburg
                # Could add more origin-specific logic

        return {
            "status": "ok",
            "action_type": action,
            "origin_port": origin_port,
            "alternatives": alternatives,
            "recommendation": "For Hamburg strike contingency, Bremerhaven offers shortest diversion "
                             "but shares labor risk. Rotterdam/Antwerp provide independent labor markets.",
            "query_time": datetime.now(timezone.utc).isoformat(),
        }

    elif action == "intermodal_rail":
        providers = LOGISTICS_PROVIDERS.get(
            "us_west_coast_alternatives" if region_lower == "us" else "inland_transport_eu",
            [],
        )
        return {
            "status": "ok",
            "action_type": action,
            "region": region,
            "providers": providers,
            "query_time": datetime.now(timezone.utc).isoformat(),
        }

    return {
        "status": "error",
        "message": f"Unknown action_type '{action_type}'. Supported: inland_transport, port_diversion, intermodal_rail",
    }


if __name__ == "__main__":
    mcp.run()
