"""Unit tests for mcp-shipping server tools."""

import importlib.util
import sys
from pathlib import Path


def _import_shipping():
    server_file = Path(__file__).parent.parent / "mcp-shipping" / "server.py"
    spec = importlib.util.spec_from_file_location("server_shipping", str(server_file))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["server_shipping"] = mod
    spec.loader.exec_module(mod)
    return mod


shipping = _import_shipping()


class TestVesselTrack:
    def test_search_by_name_exact(self):
        result = shipping.vessel_track("COSCO SHIPPING UNIVERSE")
        assert result["status"] == "ok"
        assert result["count"] == 1
        assert result["vessels"][0]["vessel_name"] == "COSCO SHIPPING UNIVERSE"
        assert result["vessels"][0]["imo"] == "9795610"

    def test_search_by_name_partial(self):
        result = shipping.vessel_track("COSCO")
        assert result["status"] == "ok"
        assert result["count"] >= 2  # COSCO SHIPPING UNIVERSE + COSCO SHIPPING ARIES

    def test_search_by_imo(self):
        result = shipping.vessel_track("9795610", query_type="imo")
        assert result["status"] == "ok"
        assert result["vessels"][0]["vessel_name"] == "COSCO SHIPPING UNIVERSE"

    def test_search_by_mmsi(self):
        result = shipping.vessel_track("477325800", query_type="mmsi")
        assert result["status"] == "ok"
        assert result["vessels"][0]["vessel_name"] == "COSCO SHIPPING UNIVERSE"

    def test_not_found(self):
        result = shipping.vessel_track("NONEXISTENT VESSEL XYZ")
        assert result["status"] == "not_found"

    def test_vessel_fields_complete(self):
        result = shipping.vessel_track("EVER GIVEN")
        v = result["vessels"][0]
        assert "position" in v
        assert "lat" in v["position"]
        assert "lon" in v["position"]
        assert "speed_knots" in v
        assert "destination" in v
        assert "eta" in v
        assert "capacity" in v

    def test_bulk_carrier_no_teu(self):
        result = shipping.vessel_track("ATLANTIC SAIL")
        assert result["status"] == "ok"
        assert result["vessels"][0]["capacity"]["teu"] is None

    def test_case_insensitive(self):
        result = shipping.vessel_track("ever given")
        assert result["status"] == "ok"
        assert result["count"] == 1


class TestPortCongestion:
    def test_valid_port(self):
        result = shipping.port_congestion_index("CNSHA")
        assert result["status"] == "ok"
        assert result["port"]["port_name"] == "Shanghai"
        assert 0 <= result["congestion"]["level"] <= 100

    def test_congestion_severity_levels(self):
        # Shanghai has congestion 72 → High
        result = shipping.port_congestion_index("CNSHA")
        assert result["congestion"]["severity"] == "High"

        # Singapore has congestion 81 → Critical
        result = shipping.port_congestion_index("SGSIN")
        assert result["congestion"]["severity"] == "Critical"

        # Yokohama has congestion 30 → Low
        result = shipping.port_congestion_index("JPYOK")
        assert result["congestion"]["severity"] == "Low"

    def test_port_not_found(self):
        result = shipping.port_congestion_index("ZZZZZ")
        assert result["status"] == "not_found"
        assert "available_ports" in result

    def test_case_insensitive_port(self):
        result = shipping.port_congestion_index("cnsha")
        assert result["status"] == "ok"


class TestRouteScheduleLookup:
    def test_origin_dest_match(self):
        result = shipping.route_schedule_lookup("CNSHA", "NLRTM")
        assert result["status"] == "ok"
        assert result["count"] >= 1
        for s in result["schedules"]:
            assert "carrier" in s
            assert "eta" in s
            assert "transit_days" in s

    def test_carrier_filter(self):
        result = shipping.route_schedule_lookup("CNSHA", "NLRTM", carrier="COSCO")
        assert result["status"] == "ok"
        for s in result["schedules"]:
            assert "COSCO" in s["carrier"].upper()

    def test_no_match(self):
        result = shipping.route_schedule_lookup("ZZZZZ", "YYYYY")
        assert result["status"] == "ok"
        assert result["count"] == 0

    def test_delayed_route_has_reason(self):
        result = shipping.route_schedule_lookup("CNSZX", "NLRTM", carrier="Maersk")
        delayed = [s for s in result["schedules"] if "delay_reason" in s]
        assert len(delayed) >= 1
        assert "Cape" in delayed[0]["delay_reason"] or "Red Sea" in delayed[0]["delay_reason"]


class TestETAMonitor:
    def test_vessel_on_schedule(self):
        result = shipping.eta_monitor("COSCO SHIPPING UNIVERSE")
        assert result["status"] == "ok"
        assert result["vessel"]["name"] == "COSCO SHIPPING UNIVERSE"
        assert "eta_analysis" in result
        assert "delay_hours" in result["eta_analysis"]

    def test_vessel_not_found(self):
        result = shipping.eta_monitor("NONEXISTENT")
        assert result["status"] == "not_found"

    def test_delay_category_values(self):
        assert shipping._delay_category(0) == "On Time"
        assert shipping._delay_category(-5) == "On Time"
        assert shipping._delay_category(3) == "Minor Delay"
        assert shipping._delay_category(15) == "Moderate Delay"
        assert shipping._delay_category(48) == "Significant Delay"
        assert shipping._delay_category(100) == "Severe Delay"
