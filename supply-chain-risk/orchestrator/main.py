#!/usr/bin/env python3
"""Supply Chain Risk Prediction API.

FastAPI application that exposes risk analysis endpoints,
coordinating shipping and news MCP servers with LLM reasoning.
"""

import asyncio
import os
from datetime import datetime, timezone
from pathlib import Path
from contextlib import asynccontextmanager

from dotenv import load_dotenv

# Load .env from project root before any module-level imports that may rely on env vars
load_dotenv(Path(__file__).parent.parent / ".env")

from fastapi import FastAPI, HTTPException  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402

from .agent import RiskPredictionAgent  # noqa: E402
from .models.query import (  # noqa: E402
    RouteRiskQuery, VesselMonitorQuery, FreeformQuery,
    DwellTimeQuery, CarbonCostQuery, CanalCheckQuery,
)

# Global state
agent = RiskPredictionAgent()
_global_risk_cache: dict = {}
_scheduler_task: asyncio.Task | None = None

SCAN_INTERVAL = int(os.getenv("RISK_SCAN_INTERVAL_MINUTES", "30")) * 60


async def _periodic_scan():
    """Background task for periodic global risk scanning."""
    global _global_risk_cache
    while True:
        try:
            print(f"[{datetime.now(timezone.utc).isoformat()}] Running global risk scan...")
            _global_risk_cache = await agent.global_risk_scan()
            print(f"[{datetime.now(timezone.utc).isoformat()}] Global risk scan complete. Index: {_global_risk_cache.get('global_risk_index', 'N/A')}")
        except Exception as e:
            print(f"[{datetime.now(timezone.utc).isoformat()}] Global risk scan failed: {e}")
        await asyncio.sleep(SCAN_INTERVAL)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _scheduler_task
    _scheduler_task = asyncio.create_task(_periodic_scan())
    print(f"Risk scan scheduler started (interval: {SCAN_INTERVAL // 60} minutes)")
    yield
    if _scheduler_task:
        _scheduler_task.cancel()
        try:
            await _scheduler_task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="Supply Chain Risk Prediction API",
    description="Multi-agent supply chain risk prediction system integrating maritime shipping data and geopolitical news intelligence",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/v1/health")
async def health():
    return {
        "status": "healthy",
        "service": "supply-chain-risk-orchestrator",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "components": {
            "llm": "configured",
            "shipping_mcp": "available",
            "news_mcp": "available",
        },
    }


@app.post("/api/v1/risk/route")
async def analyze_route_risk(query: RouteRiskQuery):
    """Analyze risk for a specific shipping route.

    Gathers data from shipping schedules, port congestion, geopolitical news,
    and conflict monitoring, then uses LLM to synthesize a comprehensive risk report.
    """
    try:
        result = await agent.analyze_route_risk(
            origin=query.origin,
            destination=query.destination,
            carrier=query.carrier,
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Risk analysis failed: {str(e)}")


@app.post("/api/v1/risk/vessel")
async def monitor_vessel(query: VesselMonitorQuery):
    """Monitor a specific vessel's status and risk exposure.

    Tracks vessel position, ETA delays, and assesses regional risk
    at the vessel's current location.
    """
    try:
        result = await agent.monitor_vessel(vessel_id=query.vessel_id)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Vessel monitoring failed: {str(e)}")


@app.get("/api/v1/risk/global")
async def global_risk_scan():
    """Get the latest global risk scan results.

    Returns cached results from periodic automated scans.
    Use POST /api/v1/risk/global/refresh to force a new scan.
    """
    global _global_risk_cache
    if _global_risk_cache:
        return _global_risk_cache
    # No cache yet, run a scan now
    try:
        _global_risk_cache = await agent.global_risk_scan()
        return _global_risk_cache
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Global risk scan failed: {str(e)}")


@app.post("/api/v1/risk/global/refresh")
async def refresh_global_scan():
    """Force a fresh global risk scan (bypasses cache)."""
    global _global_risk_cache
    try:
        _global_risk_cache = await agent.global_risk_scan()
        return _global_risk_cache
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Global risk scan failed: {str(e)}")


@app.post("/api/v1/risk/query")
async def freeform_query(query: FreeformQuery):
    """Handle a free-form natural language query about supply chain risks.

    Examples:
    - "What is the impact of Red Sea attacks on Asia-Europe shipping?"
    - "Is it safe to ship through the Taiwan Strait right now?"
    - "Compare routing options from Shanghai to Rotterdam"
    """
    try:
        result = await agent.freeform_query(query=query.query)
        return {
            "query": query.query,
            "response": result,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Query failed: {str(e)}")


# ── Operational Intelligence Endpoints ──

@app.post("/api/v1/ops/dwell-time")
async def predict_dwell_time(query: DwellTimeQuery):
    """Predict port dwell time considering yard utilization, vessel size, and disruption events.

    Goes beyond ETA: a vessel can arrive on time but sit idle for days
    if the port can't unload it (strike, yard congestion, typhoon).
    """
    try:
        result = await agent.ops.dwell_time_predict(
            port_code=query.port_code,
            vessel_teu=query.vessel_teu,
            event_type=query.event_type,
            event_probability=query.event_probability,
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Dwell time prediction failed: {str(e)}")


@app.post("/api/v1/ops/carbon-cost")
async def calculate_carbon_cost(query: CarbonCostQuery):
    """Calculate EU ETS carbon tax cost for a voyage, including route diversion delta.

    Critical for 2026: EU ETS maritime coverage is 100% for EU port calls.
    Quantifies the extra carbon tax of Cape of Good Hope vs Suez routing.
    """
    try:
        result = await agent.ops.carbon_cost_calculate(
            origin=query.origin,
            destination=query.destination,
            vessel_teu=query.vessel_teu,
            vessel_type=query.vessel_type,
            route_standard=query.route_standard,
            route_diversion=query.route_diversion,
            speed_knots=query.speed_knots,
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Carbon cost calculation failed: {str(e)}")


@app.post("/api/v1/ops/canal-check")
async def check_canal_restrictions(query: CanalCheckQuery):
    """Check canal/strait restrictions and transit feasibility.

    Monitors Panama Canal draft restrictions (Gatun Lake levels), Suez Canal
    disruption status, and Malacca Strait constraints.
    """
    try:
        result = await agent.ops.canal_restriction_check(
            canal=query.canal,
            vessel_draft_ft=query.vessel_draft_ft,
            vessel_beam_ft=query.vessel_beam_ft,
            vessel_type=query.vessel_type,
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Canal restriction check failed: {str(e)}")


@app.get("/api/v1/ops/logistics-actions/{action_type}")
async def lookup_logistics_actions(action_type: str, origin_port: str | None = None, region: str = "eu"):
    """Look up actionable logistics alternatives: inland transport, port diversion, intermodal.

    Turns risk recommendations into executable actions with real providers and cost estimates.
    """
    try:
        result = await agent.ops.logistics_action_lookup(
            action_type=action_type,
            origin_port=origin_port,
            region=region,
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Logistics action lookup failed: {str(e)}")


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("ORCHESTRATOR_PORT", "8200"))
    uvicorn.run(
        "orchestrator.main:app",
        host="0.0.0.0",
        port=port,
        reload=True,
    )
