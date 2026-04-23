"""Pydantic models for risk reports and API responses."""

from pydantic import BaseModel, Field
from datetime import datetime


class RiskFactor(BaseModel):
    factor: str
    score: int = Field(ge=0, le=100)
    description: str
    mitigation: str = ""


class TransitTimeImpact(BaseModel):
    normal_days: int
    expected_days: int
    delay_probability: float = Field(ge=0.0, le=1.0)
    delay_causes: list[str] = []


class AlternativeRoute(BaseModel):
    route: str
    transit_days: int
    risk_score: int = Field(ge=0, le=100)
    trade_off: str = ""
    carbon_cost_delta_eur: float | None = None


class DwellTimePrediction(BaseModel):
    """Port dwell time prediction factoring in events and yard utilization."""
    port_code: str
    port_name: str
    predicted_dwell_hours: float
    predicted_dwell_days: float
    baseline_hours: float
    yard_utilization: float
    yard_utilization_penalty_hours: float = 0
    event_impact_hours: float = 0
    recovery_hours: float = 0
    confidence_low_hours: float = 0
    confidence_high_hours: float = 0
    event_scenario: str = ""


class CarbonCostBreakdown(BaseModel):
    """EU ETS carbon tax cost for a voyage or route diversion."""
    route_name: str
    distance_nm: float
    transit_days: float
    fuel_consumption_tons: float
    co2_emissions_tons: float
    ets_covered_co2_tons: float
    carbon_cost_eur: float
    carbon_cost_usd: float


class DiversionCarbonImpact(BaseModel):
    """Extra cost/emissions from a route diversion."""
    standard_route: CarbonCostBreakdown | None = None
    diversion_route: CarbonCostBreakdown | None = None
    extra_distance_nm: float = 0
    extra_transit_days: float = 0
    extra_co2_tons: float = 0
    extra_carbon_cost_eur: float = 0
    extra_carbon_cost_usd: float = 0
    eua_price_eur: float = 0
    ets_coverage_pct: float = 0


class CanalRestriction(BaseModel):
    """Canal draft/transit restriction status."""
    canal_name: str
    status: str
    max_draft_ft: float | None = None
    is_restricted: bool = False
    daily_slots: int | None = None
    avg_wait_days: float | None = None
    water_level_ft: float | None = None
    climate_risk: str = ""
    transit_feasible: bool = True
    notes: str = ""


class LogisticsAction(BaseModel):
    """Actionable logistics alternative linked to a recommendation."""
    action_type: str
    provider: str
    coverage: str
    lead_time_days: str
    cost_estimate: str
    capacity_status: str
    contact: str = ""


class RouteRiskReport(BaseModel):
    route: str
    overall_risk_score: int = Field(ge=0, le=100)
    risk_level: str
    confidence: float = Field(ge=0.0, le=1.0)
    risk_factors: list[RiskFactor] = []
    transit_time_impact: TransitTimeImpact | None = None
    dwell_time_prediction: DwellTimePrediction | None = None
    carbon_cost: DiversionCarbonImpact | None = None
    canal_restrictions: list[CanalRestriction] = []
    alternative_routes: list[AlternativeRoute] = []
    logistics_actions: list[LogisticsAction] = []
    recommendations: list[str] = []
    monitoring_points: list[str] = []
    analysis_summary: str = ""
    generated_at: str = ""


class VesselRiskReport(BaseModel):
    vessel_name: str
    current_status: str
    risk_score: int = Field(ge=0, le=100)
    risk_level: str
    eta_assessment: dict = {}
    dwell_time_prediction: DwellTimePrediction | None = None
    carbon_cost: DiversionCarbonImpact | None = None
    location_risks: list[dict] = []
    recommendations: list[str] = []
    logistics_actions: list[LogisticsAction] = []
    alert_level: str = "None"
    generated_at: str = ""


class GlobalRiskSummary(BaseModel):
    global_risk_index: int = Field(ge=0, le=100)
    trend: str
    top_risks: list[dict] = []
    hotspot_regions: list[str] = []
    safe_corridors: list[dict] = []
    canal_status: list[CanalRestriction] = []
    carbon_market: dict = {}
    outlook_24h: str = ""
    recommendations: list[str] = []
    generated_at: str = ""
