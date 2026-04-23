"""Unit tests for mcp-operational server tools."""

import importlib.util
import sys
from pathlib import Path


def _import_operational():
    """Import operational server from its exact file path, bypassing module cache."""
    server_file = Path(__file__).parent.parent / "mcp-operational" / "server.py"
    spec = importlib.util.spec_from_file_location("server_operational", str(server_file))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["server_operational"] = mod
    spec.loader.exec_module(mod)
    return mod


ops = _import_operational()


class TestDwellTimePredict:
    def test_baseline_prediction(self):
        """No event, default vessel → should return base dwell time."""
        result = ops.dwell_time_predict("DEHAM")
        assert result["status"] == "ok"
        assert result["port"]["code"] == "DEHAM"
        pred = result["prediction"]
        assert pred["total_dwell_hours"] > 0
        assert pred["total_dwell_days"] > 0
        assert pred["breakdown"]["event_impact_hours"] == 0

    def test_strike_72h_increases_dwell(self):
        baseline = ops.dwell_time_predict("DEHAM")
        with_strike = ops.dwell_time_predict(
            "DEHAM", event_type="strike_72h", event_probability=1.0
        )
        assert with_strike["prediction"]["total_dwell_hours"] > baseline["prediction"]["total_dwell_hours"]
        assert with_strike["prediction"]["breakdown"]["event_impact_hours"] > 0
        assert with_strike["prediction"]["breakdown"]["post_event_recovery_hours"] > 0

    def test_probability_scaling(self):
        full = ops.dwell_time_predict("DEHAM", event_type="strike_72h", event_probability=1.0)
        partial = ops.dwell_time_predict("DEHAM", event_type="strike_72h", event_probability=0.68)
        assert partial["prediction"]["total_dwell_hours"] < full["prediction"]["total_dwell_hours"]

    def test_large_vessel_penalty(self):
        large = ops.dwell_time_predict("DEHAM", vessel_teu=21237)
        small = ops.dwell_time_predict("DEHAM", vessel_teu=4000)
        assert large["prediction"]["total_dwell_hours"] > small["prediction"]["total_dwell_hours"]
        assert large["vessel_size_factor"] > small["vessel_size_factor"]

    def test_high_yard_utilization_penalty(self):
        result = ops.dwell_time_predict("SGSIN")
        assert result["port"]["current_yard_utilization"] >= 0.90
        assert result["port"]["utilization_status"] == "critical"
        assert result["prediction"]["breakdown"]["yard_utilization_penalty_hours"] > 0

    def test_low_yard_no_penalty(self):
        result = ops.dwell_time_predict("DEHAM")
        assert result["prediction"]["breakdown"]["yard_utilization_penalty_hours"] == 0

    def test_confidence_interval(self):
        result = ops.dwell_time_predict("DEHAM", event_type="strike_72h", event_probability=0.68)
        ci = result["prediction"]["confidence_interval"]
        assert ci["low_hours"] < ci["high_hours"]
        assert ci["low_days"] < ci["high_days"]

    def test_historical_comparison_on_strike(self):
        result = ops.dwell_time_predict("DEHAM", event_type="strike_72h")
        assert len(result["historical_comparison"]) >= 1
        for h in result["historical_comparison"]:
            assert "peak_dwell_hours" in h

    def test_port_not_found(self):
        result = ops.dwell_time_predict("ZZZZZ")
        assert result["status"] == "not_found"

    def test_terminals_returned(self):
        result = ops.dwell_time_predict("DEHAM")
        assert len(result["terminals"]) >= 1
        assert "name" in result["terminals"][0]
        assert "utilization" in result["terminals"][0]


class TestCarbonCostCalculate:
    def test_asia_europe_suez_vs_cape(self):
        result = ops.carbon_cost_calculate(
            origin="CNSHA", destination="NLRTM",
            vessel_teu=21237, route_standard="suez", route_diversion="cape",
        )
        assert result["status"] == "ok"
        assert "standard_route" in result
        assert "diversion_route" in result
        assert "diversion_impact" in result

        impact = result["diversion_impact"]
        assert impact["extra_distance_nm"] > 0
        assert impact["extra_transit_days"] > 0
        assert impact["extra_co2_tons"] > 0
        assert impact["extra_carbon_cost_eur"] > 0

    def test_eu_port_coverage(self):
        result = ops.carbon_cost_calculate(
            origin="CNSHA", destination="NLRTM", route_standard="suez",
        )
        params = result["parameters"]
        assert params["ets_coverage"] == 0.5  # One EU port = 50%

    def test_non_eu_no_coverage(self):
        result = ops.carbon_cost_calculate(
            origin="CNSHA", destination="USLAX", route_standard="direct",
        )
        assert result.get("parameters", {}).get("ets_coverage", 0) == 0

    def test_large_vessel_more_fuel(self):
        large = ops.carbon_cost_calculate(
            origin="CNSHA", destination="NLRTM", vessel_teu=22000, route_standard="suez",
        )
        small = ops.carbon_cost_calculate(
            origin="CNSHA", destination="NLRTM", vessel_teu=5000, route_standard="suez",
        )
        if "standard_route" in large and "standard_route" in small:
            assert large["standard_route"]["fuel_consumption_tons"] > small["standard_route"]["fuel_consumption_tons"]

    def test_unknown_route(self):
        result = ops.carbon_cost_calculate(origin="ZZZZZ", destination="YYYYY")
        assert result["status"] == "no_route_data"

    def test_vessel_type_profiles(self):
        assert ops._select_consumption_profile(22000, "container") == "container_20000_teu_plus"
        assert ops._select_consumption_profile(16000, "container") == "container_15000_20000_teu"
        assert ops._select_consumption_profile(12000, "container") == "container_10000_15000_teu"
        assert ops._select_consumption_profile(5000, "container") == "container_below_10000_teu"
        assert ops._select_consumption_profile(None, "bulk") == "bulk_carrier_capesize"
        assert ops._select_consumption_profile(None, "tanker") == "tanker_vlcc"
        assert ops._select_consumption_profile(None, "lng") == "lng_carrier"


class TestCanalRestrictionCheck:
    def test_panama_normal(self):
        result = ops.canal_restriction_check(canal="panama")
        assert result["status"] == "ok"
        assert result["canal"] == "Panama Canal"
        assert "gatun_lake" in result
        assert "draft_restriction" in result
        assert "booking" in result
        assert "climate_outlook" in result

    def test_panama_draft_feasibility_ok(self):
        result = ops.canal_restriction_check(
            canal="panama", vessel_draft_ft=48.0, vessel_type="neopanamax_container",
        )
        assert result["transit_feasibility"]["can_transit"] is True

    def test_panama_draft_too_deep(self):
        result = ops.canal_restriction_check(
            canal="panama", vessel_draft_ft=55.0, vessel_type="neopanamax_container",
        )
        assert result["transit_feasibility"]["can_transit"] is False
        assert len(result["transit_feasibility"]["notes"]) >= 1

    def test_suez_disrupted(self):
        result = ops.canal_restriction_check(canal="suez")
        assert result["status"] == "ok"
        assert result["operational_status"] == "severely_disrupted"
        assert result["transit_status"]["decline_pct"] >= 50

    def test_malacca(self):
        result = ops.canal_restriction_check(canal="malacca")
        assert result["status"] == "ok"
        assert result["operational_status"] == "normal_operations"

    def test_unknown_canal(self):
        result = ops.canal_restriction_check(canal="nonexistent")
        assert result["status"] == "error"

    def test_panama_historical_restrictions(self):
        result = ops.canal_restriction_check(canal="panama")
        assert len(result["historical_restrictions"]) >= 1


class TestLogisticsActionLookup:
    def test_inland_transport_eu(self):
        result = ops.logistics_action_lookup(action_type="inland_transport", region="eu")
        assert result["status"] == "ok"
        assert len(result["providers"]) >= 1
        for p in result["providers"]:
            assert "provider" in p
            assert "cost_per_teu_eur" in p

    def test_port_diversion_eu(self):
        result = ops.logistics_action_lookup(
            action_type="port_diversion", origin_port="DEHAM", region="eu",
        )
        assert result["status"] == "ok"
        assert len(result["alternatives"]) >= 1
        for a in result["alternatives"]:
            assert "alternative_port" in a
            assert "cost_premium_pct" in a

    def test_intermodal_rail_us(self):
        result = ops.logistics_action_lookup(action_type="intermodal_rail", region="us")
        assert result["status"] == "ok"
        assert len(result["providers"]) >= 1

    def test_unknown_action_type(self):
        result = ops.logistics_action_lookup(action_type="teleportation")
        assert result["status"] == "error"
