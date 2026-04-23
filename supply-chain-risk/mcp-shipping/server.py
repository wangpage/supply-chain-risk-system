#!/usr/bin/env python3
"""Maritime Shipping Data MCP Server.

Provides 4 tools for supply chain monitoring:
- vessel_track: Track vessel position and status
- port_congestion_index: Query port congestion metrics
- route_schedule_lookup: Search shipping schedules
- eta_monitor: Monitor vessel ETA and delays

Data sources:
- USE_MOCK=true  → reads mock JSON files (for demo/testing)
- USE_MOCK=false → calls real AIS/maritime APIs (MarineTraffic, Spire, etc.)
"""

import json
import logging
import os
import sys
from pathlib import Path
from datetime import datetime, timezone

from mcp.server.fastmcp import FastMCP

logger = logging.getLogger(__name__)

# Initialize MCP server
mcp = FastMCP(
    "shipping-data",
    instructions="Real-time maritime shipping data: vessel tracking, port congestion, route schedules, and ETA monitoring",
)

# Configuration
DATA_DIR = Path(__file__).parent / "data"
USE_MOCK = os.getenv("USE_MOCK", "true").lower() == "true"
MARINETRAFFIC_API_KEY = os.getenv("MARINETRAFFIC_API_KEY", "")
SPIRE_API_TOKEN = os.getenv("SPIRE_API_TOKEN", "")


def _load_json(filename: str) -> list:
    with open(DATA_DIR / filename, "r", encoding="utf-8") as f:
        return json.load(f)


# ── Real API client (used when USE_MOCK=false) ──

class RealShippingClient:
    """Client for real maritime AIS data APIs.

    Supports MarineTraffic and Spire Maritime as primary data sources.
    Falls back to mock data if API calls fail.
    """

    def __init__(self):
        self._http = None

    def _get_http(self):
        if self._http is None:
            try:
                import httpx
                self._http = httpx.Client(timeout=15.0)
            except ImportError:
                logger.warning("httpx not installed, falling back to mock data")
                return None
        return self._http

    def fetch_vessel(self, query: str, query_type: str = "name") -> list[dict] | None:
        """Fetch vessel data from MarineTraffic API.

        API: GET /exportvessel/v:8/{api_key}/timespan:60/protocol:jsono
        Docs: https://www.marinetraffic.com/en/ais-api-services/documentation
        """
        if not MARINETRAFFIC_API_KEY:
            return None

        client = self._get_http()
        if not client:
            return None

        # MarineTraffic Vessel Export Service
        params = {"timespan": 60, "protocol": "jsono"}
        if query_type == "imo":
            params["imo"] = query
        elif query_type == "mmsi":
            params["mmsi"] = query
        else:
            params["shipname"] = query

        try:
            url = f"https://services.marinetraffic.com/api/exportvessel/v:8/{MARINETRAFFIC_API_KEY}"
            resp = client.get(url, params=params)
            resp.raise_for_status()
            data = resp.json()

            vessels = []
            for v in data:
                vessels.append({
                    "vessel_name": v.get("SHIPNAME", ""),
                    "imo": v.get("IMO", ""),
                    "mmsi": str(v.get("MMSI", "")),
                    "vessel_type": _mt_ship_type(v.get("SHIP_TYPE", 0)),
                    "flag": v.get("FLAG", ""),
                    "lat": float(v.get("LAT", 0)),
                    "lon": float(v.get("LON", 0)),
                    "speed_knots": float(v.get("SPEED", 0)) / 10,
                    "heading": int(v.get("HEADING", 0)),
                    "status": _mt_nav_status(v.get("STATUS", 0)),
                    "destination": v.get("DESTINATION", ""),
                    "destination_name": v.get("DESTINATION", ""),
                    "eta": v.get("ETA", ""),
                    "last_update": v.get("TIMESTAMP", ""),
                    "dwt": int(v.get("DWT", 0)),
                    "teu": None,
                })
            return vessels if vessels else None

        except Exception as e:
            logger.error(f"MarineTraffic API error: {e}")
            return None

    def fetch_port_congestion(self, port_code: str) -> dict | None:
        """Fetch port congestion from Spire Maritime API.

        Spire provides vessel density and port congestion indices.
        """
        if not SPIRE_API_TOKEN:
            return None

        client = self._get_http()
        if not client:
            return None

        try:
            url = "https://api.spire.com/v2/vessels"
            resp = client.get(url, params={
                "destination_port": port_code,
                "status": "0",  # Under way
            }, headers={"Authorization": f"Bearer {SPIRE_API_TOKEN}"})
            resp.raise_for_status()
            data = resp.json()
            vessel_count = len(data.get("data", []))

            # Estimate congestion from vessel count
            if vessel_count > 150:
                level = 85
            elif vessel_count > 100:
                level = 70
            elif vessel_count > 60:
                level = 55
            elif vessel_count > 30:
                level = 35
            else:
                level = 20

            return {
                "port_code": port_code,
                "congestion_level": level,
                "vessel_count": vessel_count,
                "source": "spire_api",
            }

        except Exception as e:
            logger.error(f"Spire API error: {e}")
            return None


_real_client = RealShippingClient()


def _mt_ship_type(code: int) -> str:
    types = {70: "Cargo Ship", 71: "Container Ship", 80: "Oil Tanker",
             82: "LNG Carrier", 60: "Passenger Ship"}
    return types.get(code, "Unknown")


def _mt_nav_status(code: int) -> str:
    statuses = {0: "Under Way", 1: "At Anchor", 5: "Moored", 8: "Under Way (Sailing)"}
    return statuses.get(code, "Unknown")


def _get_vessels() -> list:
    if not USE_MOCK:
        # When USE_MOCK=false, we still load mock as base data
        # and enhance with real API calls per request
        pass
    return _load_json("mock_vessels.json")


def _get_ports() -> list:
    return _load_json("mock_ports.json")


def _get_schedules() -> list:
    return _load_json("mock_schedules.json")


@mcp.tool()
def vessel_track(query: str, query_type: str = "name") -> dict:
    """Track a vessel's real-time position, speed, heading, destination and ETA.

    Args:
        query: The search term - vessel name, IMO number, or MMSI number
        query_type: Type of search - "name", "imo", or "mmsi"

    Returns:
        Vessel tracking data including position, speed, status, destination and ETA.
        Returns matching vessels if multiple found, or error if none found.
    """
    # Try real API first when enabled
    if not USE_MOCK:
        real_data = _real_client.fetch_vessel(query, query_type)
        if real_data:
            results = []
            for v in real_data:
                results.append({
                    "vessel_name": v["vessel_name"],
                    "imo": v["imo"],
                    "mmsi": v["mmsi"],
                    "vessel_type": v["vessel_type"],
                    "flag": v["flag"],
                    "position": {"lat": v["lat"], "lon": v["lon"]},
                    "speed_knots": v["speed_knots"],
                    "heading": v["heading"],
                    "navigation_status": v["status"],
                    "destination": v["destination_name"],
                    "destination_port_code": v["destination"],
                    "eta": v["eta"],
                    "last_update": v["last_update"],
                    "capacity": {"dwt": v["dwt"], "teu": v.get("teu")},
                    "data_source": "marinetraffic_api",
                })
            return {
                "status": "ok",
                "count": len(results),
                "vessels": results,
                "query_time": datetime.now(timezone.utc).isoformat(),
            }

    # Fall back to mock data
    vessels = _get_vessels()
    query_lower = query.lower().strip()

    matches = []
    for v in vessels:
        if query_type == "name" and query_lower in v["vessel_name"].lower():
            matches.append(v)
        elif query_type == "imo" and v["imo"] == query:
            matches.append(v)
        elif query_type == "mmsi" and v["mmsi"] == query:
            matches.append(v)

    if not matches:
        return {
            "status": "not_found",
            "message": f"No vessel found for {query_type}='{query}'",
            "suggestion": "Try searching by vessel name with partial match",
        }

    results = []
    for v in matches:
        results.append({
            "vessel_name": v["vessel_name"],
            "imo": v["imo"],
            "mmsi": v["mmsi"],
            "vessel_type": v["vessel_type"],
            "flag": v["flag"],
            "position": {"lat": v["lat"], "lon": v["lon"]},
            "speed_knots": v["speed_knots"],
            "heading": v["heading"],
            "navigation_status": v["status"],
            "destination": v["destination_name"],
            "destination_port_code": v["destination"],
            "eta": v["eta"],
            "last_update": v["last_update"],
            "capacity": {
                "dwt": v["dwt"],
                "teu": v.get("teu"),
            },
            "data_source": "mock",
        })

    return {
        "status": "ok",
        "count": len(results),
        "vessels": results,
        "query_time": datetime.now(timezone.utc).isoformat(),
    }


@mcp.tool()
def port_congestion_index(port_code: str) -> dict:
    """Get the congestion index and operational status for a specific port.

    Args:
        port_code: UN/LOCODE port code (e.g., CNSHA for Shanghai, SGSIN for Singapore, NLRTM for Rotterdam)

    Returns:
        Port congestion data including congestion level (0-100), average wait time,
        vessel count at anchorage, trend direction, and operational notes.
    """
    port_code_upper = port_code.upper().strip()

    # Try real API first
    if not USE_MOCK:
        real_data = _real_client.fetch_port_congestion(port_code_upper)
        if real_data:
            return {
                "status": "ok",
                "port": {"port_code": port_code_upper},
                "congestion": {
                    "level": real_data["congestion_level"],
                    "severity": _congestion_severity(real_data["congestion_level"]),
                    "vessel_count": real_data["vessel_count"],
                },
                "data_source": real_data["source"],
                "query_time": datetime.now(timezone.utc).isoformat(),
            }

    # Fall back to mock
    ports = _get_ports()
    for p in ports:
        if p["port_code"] == port_code_upper:
            return {
                "status": "ok",
                "port": {
                    "port_code": p["port_code"],
                    "port_name": p["port_name"],
                    "country": p["country"],
                    "region": p["region"],
                },
                "congestion": {
                    "level": p["congestion_level"],
                    "severity": _congestion_severity(p["congestion_level"]),
                    "avg_wait_days": p["avg_wait_days"],
                    "vessel_count": p["vessel_count"],
                    "berth_utilization": p["berth_utilization"],
                    "trend": p["trend"],
                },
                "notes": p["notes"],
                "data_source": "mock",
                "query_time": datetime.now(timezone.utc).isoformat(),
            }

    available = [f"{p['port_code']} ({p['port_name']})" for p in ports]
    return {
        "status": "not_found",
        "message": f"Port code '{port_code_upper}' not found",
        "available_ports": available,
    }


def _congestion_severity(level: int) -> str:
    if level >= 80:
        return "Critical"
    elif level >= 60:
        return "High"
    elif level >= 40:
        return "Moderate"
    elif level >= 20:
        return "Low"
    return "Minimal"


@mcp.tool()
def route_schedule_lookup(
    origin: str,
    destination: str,
    carrier: str | None = None,
) -> dict:
    """Look up shipping schedules between two ports, optionally filtered by carrier.

    Args:
        origin: Origin port code (e.g., CNSHA) or partial port name (e.g., Shanghai)
        destination: Destination port code (e.g., NLRTM) or partial port name (e.g., Rotterdam)
        carrier: Optional carrier name filter (e.g., COSCO, Maersk, MSC)

    Returns:
        List of available shipping schedules with carrier, vessel, ETD/ETA,
        transit time, routing waypoints, and current status.
    """
    schedules = _get_schedules()

    origin_upper = origin.upper().strip()
    dest_upper = destination.upper().strip()

    matches = []
    for s in schedules:
        origin_match = (
            origin_upper in s["origin"].upper()
            or origin_upper in s["origin_name"].upper()
        )
        dest_match = (
            dest_upper in s["destination"].upper()
            or dest_upper in s["destination_name"].upper()
        )
        carrier_match = (
            carrier is None
            or carrier.upper() in s["carrier"].upper()
        )

        if origin_match and dest_match and carrier_match:
            entry = {
                "carrier": s["carrier"],
                "service": s["service"],
                "vessel": s["vessel"],
                "origin": {"port_code": s["origin"], "name": s["origin_name"]},
                "destination": {"port_code": s["destination"], "name": s["destination_name"]},
                "etd": s["etd"],
                "eta": s["eta"],
                "transit_days": s["transit_days"],
                "status": s["status"],
                "via_ports": s.get("via", []),
            }
            if "delay_reason" in s:
                entry["delay_reason"] = s["delay_reason"]
            matches.append(entry)

    return {
        "status": "ok",
        "count": len(matches),
        "schedules": matches,
        "search_params": {
            "origin": origin,
            "destination": destination,
            "carrier": carrier,
        },
        "query_time": datetime.now(timezone.utc).isoformat(),
    }


@mcp.tool()
def eta_monitor(vessel_id: str) -> dict:
    """Monitor a vessel's ETA and detect any delays compared to scheduled arrival.

    Args:
        vessel_id: Vessel name, IMO, or MMSI number to monitor

    Returns:
        ETA monitoring data including original scheduled ETA, current projected ETA,
        delay hours, delay reason, and confidence level.
    """
    vessels = _get_vessels()
    schedules = _get_schedules()

    # Find vessel
    vessel = None
    vessel_id_lower = vessel_id.lower().strip()
    for v in vessels:
        if (
            vessel_id_lower in v["vessel_name"].lower()
            or v["imo"] == vessel_id
            or v["mmsi"] == vessel_id
        ):
            vessel = v
            break

    if not vessel:
        return {
            "status": "not_found",
            "message": f"Vessel '{vessel_id}' not found",
        }

    # Find matching schedule
    schedule = None
    for s in schedules:
        if s["vessel"].lower() == vessel["vessel_name"].lower():
            schedule = s
            break

    current_eta = vessel["eta"]
    original_eta = schedule["eta"] if schedule else current_eta

    # Calculate delay
    try:
        current_dt = datetime.fromisoformat(current_eta.replace("Z", "+00:00"))
        original_dt = datetime.fromisoformat(original_eta.replace("Z", "+00:00"))
        delay_hours = (current_dt - original_dt).total_seconds() / 3600
    except (ValueError, TypeError):
        delay_hours = 0

    delay_reason = None
    confidence = 0.85
    if schedule and "delay_reason" in schedule:
        delay_reason = schedule["delay_reason"]
        confidence = 0.72
    elif delay_hours > 12:
        delay_reason = "Congestion at destination port"
        confidence = 0.65
    elif delay_hours > 0:
        delay_reason = "Minor schedule adjustment"
        confidence = 0.90

    return {
        "status": "ok",
        "vessel": {
            "name": vessel["vessel_name"],
            "imo": vessel["imo"],
            "current_position": {"lat": vessel["lat"], "lon": vessel["lon"]},
            "speed_knots": vessel["speed_knots"],
            "navigation_status": vessel["status"],
        },
        "eta_analysis": {
            "destination": vessel["destination_name"],
            "original_eta": original_eta,
            "current_eta": current_eta,
            "delay_hours": round(delay_hours, 1),
            "delay_category": _delay_category(delay_hours),
            "delay_reason": delay_reason,
            "confidence": confidence,
        },
        "schedule": {
            "carrier": schedule["carrier"] if schedule else "Unknown",
            "service": schedule["service"] if schedule else "Unknown",
            "status": schedule["status"] if schedule else "Unknown",
        },
        "query_time": datetime.now(timezone.utc).isoformat(),
    }


def _delay_category(hours: float) -> str:
    if hours <= 0:
        return "On Time"
    elif hours <= 6:
        return "Minor Delay"
    elif hours <= 24:
        return "Moderate Delay"
    elif hours <= 72:
        return "Significant Delay"
    return "Severe Delay"


if __name__ == "__main__":
    mcp.run()
