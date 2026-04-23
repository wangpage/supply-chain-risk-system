"""Unit tests for mcp-news server tools."""

import importlib.util
import sys
from pathlib import Path


def _import_news():
    server_file = Path(__file__).parent.parent / "mcp-news" / "server.py"
    spec = importlib.util.spec_from_file_location("server_news", str(server_file))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["server_news"] = mod
    spec.loader.exec_module(mod)
    return mod


news = _import_news()


class TestGeopoliticalNewsSearch:
    def test_keyword_search(self):
        # days_back=365 guards against mock data aging out of the default 7-day window
        result = news.geopolitical_news_search(keywords=["Red Sea", "Houthi"], days_back=365)
        assert result["status"] == "ok"
        assert result["count"] >= 1
        for article in result["articles"]:
            assert "risk_score" in article
            assert "matched_keywords" in article

    def test_region_filter(self):
        result = news.geopolitical_news_search(
            keywords=["shipping"], region="Middle East"
        )
        assert result["status"] == "ok"
        # All results should be Middle East related
        for article in result["articles"]:
            assert article["region"] == "Middle East" or any(
                kw in article["summary"] for kw in ["Red Sea", "Houthi", "Suez"]
            )

    def test_no_match(self):
        result = news.geopolitical_news_search(keywords=["zzznonexistentzz"])
        assert result["status"] == "ok"
        assert result["count"] == 0

    def test_results_sorted_by_risk(self):
        result = news.geopolitical_news_search(keywords=["shipping", "port"])
        scores = [a["risk_score"] for a in result["articles"]]
        assert scores == sorted(scores, reverse=True)

    def test_days_back_filter(self):
        result = news.geopolitical_news_search(keywords=["shipping"], days_back=1)
        assert result["status"] == "ok"
        # Should only include very recent articles


class TestConflictDisasterMonitor:
    def test_global_events(self):
        result = news.conflict_disaster_monitor()
        assert result["status"] == "ok"
        assert result["count"] >= 1
        assert "summary" in result
        assert "critical" in result["summary"]

    def test_region_filter(self):
        result = news.conflict_disaster_monitor(region="Middle East")
        assert result["status"] == "ok"
        for event in result["events"]:
            assert event["location"] == "Middle East" or any(
                kw in event["description"] for kw in ["Red Sea", "Houthi", "Suez", "Iran"]
            )

    def test_severity_values(self):
        result = news.conflict_disaster_monitor()
        valid_severities = {"Critical", "High", "Medium", "Low"}
        for event in result["events"]:
            assert event["severity"] in valid_severities

    def test_events_sorted_by_risk(self):
        result = news.conflict_disaster_monitor()
        scores = [e["risk_score"] for e in result["events"]]
        assert scores == sorted(scores, reverse=True)


class TestRegionalRiskAssessment:
    def test_high_risk_region(self):
        result = news.regional_risk_assessment("Middle East")
        assert result["status"] == "ok"
        assert result["overall_risk"] >= 60
        assert result["trend"] in ("escalating", "elevated", "stable")
        assert len(result["factors"]) >= 1

    def test_low_risk_region(self):
        result = news.regional_risk_assessment("Oceania")
        assert result["status"] == "ok"
        assert result["overall_risk"] <= 30

    def test_unknown_region_low_risk(self):
        result = news.regional_risk_assessment("Antarctica")
        assert result["status"] == "ok"
        assert result["overall_risk"] == 20

    def test_advisory_text(self):
        result = news.regional_risk_assessment("Middle East")
        assert "advisory" in result
        assert len(result["advisory"]) > 10

    def test_risk_level_function(self):
        assert news._risk_level(90) == "Critical"
        assert news._risk_level(70) == "High"
        assert news._risk_level(50) == "Moderate"
        assert news._risk_level(25) == "Low"
        assert news._risk_level(10) == "Minimal"


class TestFallbackRiskScore:
    def test_high_risk_text(self):
        result = news._fallback_risk_score("Missile attack on commercial vessel near Bab el-Mandeb")
        assert result["risk_score"] >= 20
        assert result["method"] == "fallback_keyword"

    def test_low_risk_text(self):
        result = news._fallback_risk_score("Port expansion and capacity improvement announced")
        assert result["risk_score"] < 30

    def test_empty_text(self):
        result = news._fallback_risk_score("")
        assert "risk_score" in result
