"""Pydantic models for API request payloads."""

from pydantic import BaseModel, Field


class RouteRiskQuery(BaseModel):
    origin: str = Field(description="Origin port code or name (e.g., CNSHA or Shanghai)")
    destination: str = Field(description="Destination port code or name (e.g., NLRTM or Rotterdam)")
    carrier: str | None = Field(default=None, description="Optional carrier filter")


class VesselMonitorQuery(BaseModel):
    vessel_id: str = Field(description="Vessel name, IMO, or MMSI number")


class FreeformQuery(BaseModel):
    query: str = Field(description="Natural language query about supply chain risks")


class DwellTimeQuery(BaseModel):
    port_code: str = Field(description="UN/LOCODE port code (e.g., DEHAM)")
    vessel_teu: int | None = Field(default=None, description="Vessel TEU capacity")
    event_type: str | None = Field(default=None, description="Disruption type: strike_24h, strike_72h, strike_unlimited, congestion, typhoon")
    event_probability: float | None = Field(default=None, ge=0.0, le=1.0, description="Event probability 0-1")


class CarbonCostQuery(BaseModel):
    origin: str = Field(description="Origin port code")
    destination: str = Field(description="Destination port code")
    vessel_teu: int | None = Field(default=None, description="Vessel TEU capacity")
    vessel_type: str = Field(default="container", description="container, bulk, tanker, or lng")
    route_standard: str = Field(default="suez", description="Standard route: suez, panama, direct")
    route_diversion: str = Field(default="cape", description="Diversion route: cape, suez, panama")
    speed_knots: float = Field(default=14.0, description="Average sailing speed")


class CanalCheckQuery(BaseModel):
    canal: str = Field(default="panama", description="panama, suez, or malacca")
    vessel_draft_ft: float | None = Field(default=None, description="Vessel loaded draft in feet")
    vessel_beam_ft: float | None = Field(default=None, description="Vessel beam in feet")
    vessel_type: str = Field(default="neopanamax_container", description="Vessel class for impact assessment")
