"""Integration tests for the RiskPredictionAgent orchestration logic.

Tests the agent's data-gathering, event detection, and routing logic
WITHOUT calling the actual LLM (mocks llm_client).
"""

import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch, MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from orchestrator.agent import (
    _port_to_region,
    _port_to_logistics_region,
    _detect_event_from_news,
    _detect_route_canals,
    _detect_diversion_params,
    _extract_keywords,
    _guess_vessel_teu,
    RiskPredictionAgent,
)


# ── 纯函数单元测试 ──

class TestPortToRegion:
    def test_china(self):
        assert _port_to_region("CNSHA") == "East Asia"

    def test_singapore(self):
        assert _port_to_region("SGSIN") == "Southeast Asia"

    def test_netherlands(self):
        assert _port_to_region("NLRTM") == "Northern Europe"

    def test_usa(self):
        assert _port_to_region("USLAX") == "North America"

    def test_unknown(self):
        assert _port_to_region("ZZZZZ") == "Global"


class TestPortToLogisticsRegion:
    def test_eu_ports(self):
        assert _port_to_logistics_region("DEHAM") == "eu"
        assert _port_to_logistics_region("NLRTM") == "eu"
        assert _port_to_logistics_region("BEANR") == "eu"

    def test_us_ports(self):
        assert _port_to_logistics_region("USLAX") == "us"
        assert _port_to_logistics_region("USNYC") == "us"


class TestDetectEventFromNews:
    def test_hamburg_strike_detected(self):
        news_data = {
            "articles": [
                {
                    "title": "Port Workers in Hamburg Threaten Strike",
                    "summary": "The ver.di labor union has issued a 72-hour strike notice affecting HHLA terminals",
                    "risk_category": "Labor Dispute",
                    "risk_score": 68,
                }
            ]
        }
        event_type, prob, hours = _detect_event_from_news(news_data, "DEHAM")
        assert event_type == "strike_72h"
        assert prob == pytest.approx(0.68)
        assert hours == 72

    def test_typhoon_detected(self):
        news_data = {
            "articles": [
                {
                    "title": "Typhoon Warning for Shanghai Region",
                    "summary": "Major typhoon approaching Shanghai port",
                    "risk_category": "Natural Disaster",
                    "risk_score": 75,
                }
            ]
        }
        event_type, prob, hours = _detect_event_from_news(news_data, "CNSHA")
        assert event_type == "typhoon"
        assert prob == pytest.approx(0.75)

    def test_la_congestion_detected(self):
        news_data = {
            "articles": [
                {
                    "title": "Los Angeles chassis shortage worsens",
                    "summary": "Chassis shortage at Los Angeles port causing delays",
                    "risk_category": "Infrastructure",
                    "risk_score": 62,
                }
            ]
        }
        event_type, prob, _ = _detect_event_from_news(news_data, "USLAX")
        assert event_type == "congestion"
        assert prob == pytest.approx(0.62)

    def test_no_event_for_unrelated_port(self):
        news_data = {
            "articles": [
                {
                    "title": "Hamburg strike",
                    "summary": "ver.di strike in Hamburg",
                    "risk_category": "Labor Dispute",
                    "risk_score": 68,
                }
            ]
        }
        event_type, prob, hours = _detect_event_from_news(news_data, "SGSIN")
        assert event_type is None

    def test_empty_news(self):
        event_type, prob, hours = _detect_event_from_news({"articles": []}, "DEHAM")
        assert event_type is None


class TestDetectRouteCanals:
    def test_asia_europe_needs_suez(self):
        canals = _detect_route_canals("East Asia", "Northern Europe")
        assert "suez" in canals

    def test_asia_us_needs_panama(self):
        canals = _detect_route_canals("East Asia", "North America")
        assert "panama" in canals

    def test_transatlantic_no_canal(self):
        canals = _detect_route_canals("North America", "Northern Europe")
        assert canals == []


class TestDetectDiversionParams:
    def test_asia_europe_suez_cape(self):
        params = _detect_diversion_params("CNSHA", "NLRTM", "East Asia", "Northern Europe")
        assert params["route_standard"] == "suez"
        assert params["route_diversion"] == "cape"

    def test_irrelevant_route_none(self):
        params = _detect_diversion_params("CNSHA", "USLAX", "East Asia", "North America")
        assert params is None


class TestExtractKeywords:
    def test_shipping_terms(self):
        kws = _extract_keywords("Red Sea crisis affecting Suez Canal shipping")
        assert "red sea" in kws
        assert "suez" in kws

    def test_carbon_terms(self):
        kws = _extract_keywords("EU ETS carbon emission costs for shipping")
        assert "carbon" in kws
        assert "ets" in kws

    def test_fallback_words(self):
        kws = _extract_keywords("something completely unrelated to maritime")
        assert len(kws) > 0  # Should still return some words

    def test_max_10_keywords(self):
        long_text = " ".join(["red sea", "suez", "panama", "shanghai", "singapore",
                              "rotterdam", "houthi", "typhoon", "strike", "tariff",
                              "congestion", "delay", "maersk"])
        kws = _extract_keywords(long_text)
        assert len(kws) <= 10


class TestGuessVesselTeu:
    def test_known_vessel(self):
        assert _guess_vessel_teu("COSCO SHIPPING UNIVERSE") == 21237
        assert _guess_vessel_teu("MSC GULSUN") == 23756

    def test_unknown_vessel(self):
        assert _guess_vessel_teu("NONEXISTENT SHIP") is None

    def test_case_insensitive(self):
        assert _guess_vessel_teu("cosco shipping universe") == 21237


# ── Agent 编排集成测试（Mock LLM） ──

class TestAgentOrchestration:
    """Test agent data flow with mocked MCP clients and LLM."""

    @pytest.fixture
    def agent(self):
        agent = RiskPredictionAgent()
        # Mock all MCP clients
        agent.shipping = MagicMock()
        agent.news = MagicMock()
        agent.ops = MagicMock()
        return agent

    @pytest.mark.asyncio
    async def test_analyze_route_gathers_all_data(self, agent):
        """Route analysis should call shipping, news, AND operational MCP servers."""
        # Setup mocks
        agent.shipping.route_schedule = AsyncMock(return_value={"count": 1, "schedules": [{"vessel": "TEST SHIP"}]})
        agent.shipping.port_congestion = AsyncMock(return_value={"status": "ok"})
        agent.news.search_news = AsyncMock(return_value={"count": 0, "articles": []})
        agent.news.regional_risk = AsyncMock(return_value={"status": "ok"})
        agent.news.conflict_monitor = AsyncMock(return_value={"count": 0, "events": []})
        agent.ops.dwell_time_predict = AsyncMock(return_value={"status": "ok"})
        agent.ops.carbon_cost_calculate = AsyncMock(return_value={"status": "ok"})
        agent.ops.canal_restriction_check = AsyncMock(return_value={"status": "ok"})
        agent.ops.logistics_action_lookup = AsyncMock(return_value={"status": "ok", "alternatives": [], "providers": []})

        with patch("orchestrator.agent.llm_client") as mock_llm:
            mock_llm.chat_json.return_value = {
                "overall_risk_score": 65,
                "risk_level": "High",
            }
            result = await agent.analyze_route_risk("CNSHA", "NLRTM")

        # Verify all data sources were called
        agent.shipping.route_schedule.assert_called_once()
        assert agent.shipping.port_congestion.call_count == 2  # origin + dest
        agent.news.search_news.assert_called_once()
        agent.news.conflict_monitor.assert_called_once()
        agent.ops.dwell_time_predict.assert_called_once()
        # Asia→Europe should trigger carbon cost calculation
        agent.ops.carbon_cost_calculate.assert_called_once()
        # Asia→Europe should check Suez canal
        agent.ops.canal_restriction_check.assert_called()
        # Should have logistics lookups
        assert agent.ops.logistics_action_lookup.call_count >= 2

        assert result["overall_risk_score"] == 65
        assert "data_sources" in result
        assert result["data_sources"]["dwell_time_model"] is True
        assert result["data_sources"]["carbon_cost_model"] is True

    @pytest.mark.asyncio
    async def test_monitor_vessel_includes_dwell_time(self, agent):
        """Vessel monitoring should include dwell time prediction at destination."""
        agent.shipping.vessel_track = AsyncMock(return_value={
            "vessels": [{
                "vessel_name": "TEST SHIP",
                "destination_port_code": "DEHAM",
                "capacity": {"teu": 21000},
            }]
        })
        agent.shipping.eta_monitor = AsyncMock(return_value={"status": "ok"})
        agent.news.regional_risk = AsyncMock(return_value={"status": "ok"})
        agent.news.conflict_monitor = AsyncMock(return_value={"status": "ok"})
        agent.news.search_news = AsyncMock(return_value={"articles": []})
        agent.ops.dwell_time_predict = AsyncMock(return_value={"status": "ok"})
        agent.ops.logistics_action_lookup = AsyncMock(return_value={"status": "ok"})

        with patch("orchestrator.agent.llm_client") as mock_llm:
            mock_llm.chat_json.return_value = {"risk_score": 50, "risk_level": "Moderate"}
            result = await agent.monitor_vessel("TEST SHIP")

        agent.ops.dwell_time_predict.assert_called_once()
        agent.ops.logistics_action_lookup.assert_called_once()
