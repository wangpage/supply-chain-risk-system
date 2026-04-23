#!/usr/bin/env python3
"""Geopolitical News Monitoring MCP Server.

Provides 4 tools for supply chain risk intelligence:
- geopolitical_news_search: Search maritime/geopolitical news by keywords and region
- news_risk_score: Score article text for supply chain risk using LLM
- conflict_disaster_monitor: Monitor active conflicts, disasters, and strikes
- regional_risk_assessment: Comprehensive risk assessment for a region

Data sources:
- USE_MOCK=true  → reads mock_news.json (for demo/testing)
- USE_MOCK=false → fetches real RSS feeds defined in rss_feeds.yaml
"""

import hashlib
import json
import logging
import os
import sys
import time
from pathlib import Path
from datetime import datetime, timezone, timedelta

import yaml

try:
    import feedparser
except ImportError:
    feedparser = None

from mcp.server.fastmcp import FastMCP
from openai import OpenAI

logger = logging.getLogger(__name__)

# Initialize MCP server
mcp = FastMCP(
    "news-monitor",
    instructions="Geopolitical news monitoring and risk assessment for maritime supply chains",
)

# Configuration
DATA_DIR = Path(__file__).parent / "data"
API_KEY = os.getenv("ZHIZENGZENG_API_KEY", "")
BASE_URL = os.getenv("ZHIZENGZENG_BASE_URL", "https://api.zhizengzeng.com/v1")
LLM_MODEL = os.getenv("LLM_MODEL", "gemini-2.5-flash-preview-05-20")
USE_MOCK = os.getenv("USE_MOCK", "true").lower() == "true"

llm_client = None

# RSS feed cache: {feed_url: {"articles": [...], "fetched_at": timestamp}}
_rss_cache: dict = {}
_RSS_CACHE_TTL = int(os.getenv("RSS_CACHE_TTL", "900"))  # 15 min default


def _get_llm() -> OpenAI:
    global llm_client
    if llm_client is None:
        llm_client = OpenAI(api_key=API_KEY, base_url=BASE_URL)
    return llm_client


def _load_json(filename: str) -> list:
    with open(DATA_DIR / filename, "r", encoding="utf-8") as f:
        return json.load(f)


def _load_rss_config() -> dict:
    """Load RSS feeds configuration from rss_feeds.yaml."""
    config_path = DATA_DIR / "rss_feeds.yaml"
    if not config_path.exists():
        return {"feeds": [], "regions": []}
    with open(config_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {"feeds": [], "regions": []}


def _fetch_rss_feed(feed_url: str, feed_name: str, category: str) -> list[dict]:
    """Fetch and parse a single RSS feed. Returns list of article dicts."""
    if feedparser is None:
        logger.warning("feedparser not installed, falling back to mock data")
        return []

    try:
        feed = feedparser.parse(feed_url)
        if feed.bozo and not feed.entries:
            logger.warning(f"RSS feed error for {feed_name}: {feed.bozo_exception}")
            return []

        articles = []
        for entry in feed.entries[:20]:  # Max 20 per feed
            pub_date = _parse_feed_date(entry)
            summary = entry.get("summary", entry.get("description", ""))
            # Strip HTML tags from summary
            summary = _strip_html(summary)
            if len(summary) > 500:
                summary = summary[:500] + "..."

            article_id = hashlib.md5(
                (entry.get("link", "") + entry.get("title", "")).encode()
            ).hexdigest()[:12]

            articles.append({
                "id": f"rss-{article_id}",
                "title": entry.get("title", "Untitled"),
                "source": feed_name,
                "url": entry.get("link", ""),
                "published": pub_date,
                "summary": summary,
                "region": "Global",  # Will be classified later
                "keywords": _extract_article_keywords(entry.get("title", "") + " " + summary),
                "risk_score": 0,     # Will be scored later
                "risk_category": category,
                "affected_routes": [],
                "impact_level": "Low",
            })
        return articles

    except Exception as e:
        logger.error(f"Failed to fetch RSS feed {feed_name} ({feed_url}): {e}")
        return []


def _parse_feed_date(entry) -> str:
    """Parse RSS entry date to ISO format string."""
    if hasattr(entry, "published_parsed") and entry.published_parsed:
        try:
            dt = datetime(*entry.published_parsed[:6], tzinfo=timezone.utc)
            return dt.isoformat()
        except (TypeError, ValueError):
            pass
    if hasattr(entry, "updated_parsed") and entry.updated_parsed:
        try:
            dt = datetime(*entry.updated_parsed[:6], tzinfo=timezone.utc)
            return dt.isoformat()
        except (TypeError, ValueError):
            pass
    return datetime.now(timezone.utc).isoformat()


def _strip_html(text: str) -> str:
    """Remove HTML tags from text."""
    import re
    clean = re.sub(r'<[^>]+>', '', text)
    clean = re.sub(r'\s+', ' ', clean).strip()
    return clean


def _extract_article_keywords(text: str) -> list[str]:
    """Extract shipping/geopolitical keywords from article text."""
    keyword_bank = [
        "Red Sea", "Houthi", "Suez Canal", "Panama Canal", "Taiwan Strait",
        "South China Sea", "piracy", "strike", "typhoon", "hurricane",
        "tariff", "sanctions", "congestion", "drought", "blockade",
        "container", "shipping", "port", "vessel", "maritime",
        "Maersk", "COSCO", "MSC", "CMA CGM", "Hapag-Lloyd",
        "Shanghai", "Singapore", "Rotterdam", "Hamburg", "Los Angeles",
        "EU ETS", "carbon", "emission", "automation", "labor",
    ]
    text_lower = text.lower()
    return [kw for kw in keyword_bank if kw.lower() in text_lower]


def _classify_region(article: dict, region_config: list[dict]) -> str:
    """Classify article into a region based on keyword matching."""
    text = f"{article['title']} {article['summary']}".lower()
    best_region = "Global"
    best_score = 0

    for region_def in region_config:
        score = sum(1 for kw in region_def.get("keywords", []) if kw.lower() in text)
        if score > best_score:
            best_score = score
            best_region = region_def["name"]

    # Normalize region names to match REGION_KEYWORDS keys
    region_map = {
        "Red Sea / Middle East": "Middle East",
        "Black Sea": "Eastern Europe",
    }
    return region_map.get(best_region, best_region)


def _score_article_risk(article: dict) -> tuple[int, str, str]:
    """Quick keyword-based risk scoring for RSS articles.

    Returns (risk_score, impact_level, risk_category).
    """
    text = f"{article['title']} {article['summary']}".lower()

    # Category detection
    category_patterns = {
        "Armed Conflict": ["attack", "missile", "military", "war", "bomb", "drone strike"],
        "Natural Disaster": ["typhoon", "hurricane", "earthquake", "flood", "tsunami", "drought"],
        "Labor Dispute": ["strike", "labor", "union", "walkout", "protest", "automation"],
        "Trade Policy": ["tariff", "sanction", "trade war", "duty", "embargo", "ban"],
        "Piracy": ["piracy", "pirate", "hijack", "seize", "boarding"],
        "Port Congestion": ["congestion", "backlog", "queue", "delay", "wait time", "chassis"],
        "Geopolitical Tension": ["military exercise", "tensions", "strait", "escalat"],
        "Infrastructure": ["canal", "draft", "water level", "expansion", "capacity"],
        "Regulatory": ["imo", "regulation", "compliance", "ets", "carbon"],
        "Sanctions": ["sanction", "blacklist", "shadow fleet", "restriction"],
    }

    detected_category = "Infrastructure"
    max_cat_score = 0
    for cat, patterns in category_patterns.items():
        score = sum(1 for p in patterns if p in text)
        if score > max_cat_score:
            max_cat_score = score
            detected_category = cat

    # Risk scoring
    high_risk = ["attack", "war", "missile", "strike", "blockade", "seizure", "hijack",
                 "sanctions", "military", "piracy", "typhoon", "hurricane"]
    medium_risk = ["congestion", "delay", "tariff", "drought", "closure", "tension",
                   "disruption", "shortage", "diversion"]
    low_risk = ["expansion", "improvement", "recovery", "easing", "growth", "capacity",
                "automation", "efficiency"]

    h = sum(1 for t in high_risk if t in text)
    m = sum(1 for t in medium_risk if t in text)
    l = sum(1 for t in low_risk if t in text)

    score = min(h * 22 + m * 12 + max(0, 25 - l * 8), 100)
    score = max(score, 5)  # Floor at 5

    if score >= 80:
        impact = "Critical"
    elif score >= 60:
        impact = "High"
    elif score >= 40:
        impact = "Medium"
    else:
        impact = "Low"

    return score, impact, detected_category


def _detect_affected_routes(article: dict) -> list[str]:
    """Detect affected shipping routes from article text."""
    text = f"{article['title']} {article['summary']}".lower()
    routes = set()

    route_triggers = {
        "Asia-Europe": ["red sea", "suez", "houthi", "cape of good hope", "asia-europe", "asia to europe"],
        "Transpacific": ["transpacific", "us-china", "los angeles", "long beach", "pacific"],
        "Asia-US East Coast": ["panama canal", "us east coast", "new york"],
        "Intra-Asia": ["south china sea", "taiwan strait", "singapore", "malacca"],
        "Transatlantic": ["transatlantic", "europe to us", "atlantic"],
        "Black Sea-Mediterranean": ["black sea", "ukraine", "grain", "odessa"],
        "Northern Europe inland logistics": ["rhine", "barge", "inland waterway"],
    }

    for route, triggers in route_triggers.items():
        if any(t in text for t in triggers):
            routes.add(route)

    return sorted(routes) if routes else ["Global"]


def _fetch_all_rss_feeds() -> list[dict]:
    """Fetch all configured RSS feeds and return unified article list.

    Uses a TTL cache to avoid re-fetching within the cache window.
    """
    global _rss_cache
    config = _load_rss_config()
    all_articles = []
    now = time.time()

    for feed_def in config.get("feeds", []):
        url = feed_def["url"]
        name = feed_def["name"]
        category = feed_def.get("category", "maritime_news")

        # Check cache
        cached = _rss_cache.get(url)
        if cached and (now - cached["fetched_at"]) < _RSS_CACHE_TTL:
            all_articles.extend(cached["articles"])
            continue

        # Fetch fresh
        articles = _fetch_rss_feed(url, name, category)

        # Enrich articles
        region_config = config.get("regions", [])
        for article in articles:
            article["region"] = _classify_region(article, region_config)
            score, impact, cat = _score_article_risk(article)
            article["risk_score"] = score
            article["impact_level"] = impact
            article["risk_category"] = cat
            article["affected_routes"] = _detect_affected_routes(article)

        # Update cache
        _rss_cache[url] = {"articles": articles, "fetched_at": now}
        all_articles.extend(articles)

    return all_articles


def _get_news() -> list:
    """Get news articles — mock data or real RSS feeds based on USE_MOCK flag."""
    if USE_MOCK:
        return _load_json("mock_news.json")

    articles = _fetch_all_rss_feeds()
    if not articles:
        # Fallback to mock if RSS fetch returned nothing
        logger.warning("RSS fetch returned no articles, falling back to mock data")
        return _load_json("mock_news.json")

    return articles


# Region keyword mapping
REGION_KEYWORDS = {
    "Red Sea": ["Red Sea", "Houthi", "Yemen", "Suez Canal", "Bab el-Mandeb"],
    "Middle East": ["Red Sea", "Houthi", "Yemen", "Suez", "Iran", "Gulf of Oman", "Jebel Ali", "UAE"],
    "East Asia": ["Taiwan Strait", "South China Sea", "Kinmen", "PLA", "typhoon", "Shanghai", "Shenzhen", "China"],
    "Northern Europe": ["Hamburg", "Rotterdam", "Antwerp", "Rhine", "Felixstowe", "strike", "labor"],
    "North America": ["Los Angeles", "Long Beach", "New York", "tariff", "chassis", "ILA", "ILWU", "US"],
    "Southeast Asia": ["Singapore", "Malacca", "Vietnam", "Malaysia", "congestion"],
    "East Africa": ["Somalia", "piracy", "Gulf of Aden", "Horn of Africa", "Djibouti"],
    "Central America": ["Panama Canal", "drought", "water level", "transit slots"],
    "Eastern Europe": ["Russia", "Ukraine", "Black Sea", "grain", "sanctions", "Odessa"],
    "South Asia": ["India", "Mundra", "Chennai", "Colombo"],
    "Global": [],
}


@mcp.tool()
def geopolitical_news_search(
    keywords: list[str],
    region: str | None = None,
    days_back: int = 7,
) -> dict:
    """Search for geopolitical and maritime news relevant to supply chain risks.

    Args:
        keywords: List of search keywords (e.g., ["Red Sea", "Houthi", "shipping attack"])
        region: Optional region filter (e.g., "Middle East", "East Asia", "Northern Europe")
        days_back: Number of days to look back (default 7)

    Returns:
        Matching news articles with title, source, summary, relevance score,
        risk score, and affected shipping routes.
    """
    news = _get_news()
    cutoff = datetime.now(timezone.utc) - timedelta(days=days_back)

    results = []
    for article in news:
        pub_date = datetime.fromisoformat(article["published"].replace("Z", "+00:00"))
        if pub_date < cutoff:
            continue

        # Region filter
        if region:
            region_normalized = region.strip()
            if article["region"] != region_normalized:
                # Check if region keywords match
                region_kws = REGION_KEYWORDS.get(region_normalized, [])
                if not any(kw.lower() in article["summary"].lower() for kw in region_kws):
                    continue

        # Keyword relevance scoring
        relevance = 0
        matched_keywords = []
        text = f"{article['title']} {article['summary']}".lower()
        for kw in keywords:
            if kw.lower() in text:
                relevance += 1
                matched_keywords.append(kw)

        # Also check article keywords
        for kw in keywords:
            if kw.lower() in [ak.lower() for ak in article.get("keywords", [])]:
                relevance += 0.5

        if relevance > 0:
            relevance_score = min(relevance / max(len(keywords), 1) * 100, 100)
            results.append({
                "id": article["id"],
                "title": article["title"],
                "source": article["source"],
                "url": article["url"],
                "published": article["published"],
                "summary": article["summary"],
                "region": article["region"],
                "risk_score": article["risk_score"],
                "risk_category": article["risk_category"],
                "impact_level": article["impact_level"],
                "affected_routes": article["affected_routes"],
                "relevance_score": round(relevance_score, 1),
                "matched_keywords": matched_keywords,
            })

    results.sort(key=lambda x: x["risk_score"], reverse=True)

    return {
        "status": "ok",
        "count": len(results),
        "articles": results,
        "search_params": {
            "keywords": keywords,
            "region": region,
            "days_back": days_back,
        },
        "query_time": datetime.now(timezone.utc).isoformat(),
    }


@mcp.tool()
def news_risk_score(article_text: str) -> dict:
    """Analyze a news article text and score its supply chain risk impact using LLM.

    Args:
        article_text: The full text or summary of a news article to analyze

    Returns:
        Risk assessment including risk score (0-100), risk category,
        impact assessment, affected regions, and recommended actions.
    """
    client = _get_llm()

    prompt = f"""Analyze the following maritime/supply chain news article and provide a structured risk assessment.

Article:
{article_text}

Respond in JSON format with these fields:
- risk_score: integer 0-100 (0=no risk, 100=critical disruption)
- risk_category: one of ["Armed Conflict", "Natural Disaster", "Labor Dispute", "Trade Policy", "Sanctions", "Piracy", "Port Congestion", "Infrastructure", "Regulatory", "Geopolitical Tension", "Industry Restructuring", "Cybersecurity"]
- impact_assessment: 2-3 sentence description of potential supply chain impact
- affected_regions: list of affected geographic regions
- affected_routes: list of affected trade routes
- impact_level: one of ["Critical", "High", "Medium", "Low"]
- duration_estimate: estimated duration of impact (e.g., "2-4 weeks", "3-6 months")
- recommended_actions: list of 2-3 recommended mitigation actions for supply chain managers"""

    try:
        response = client.chat.completions.create(
            model=LLM_MODEL,
            messages=[
                {
                    "role": "system",
                    "content": "You are a maritime supply chain risk analyst. Analyze news articles for their impact on global shipping and trade. Always respond with valid JSON.",
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0.3,
        )

        result_text = response.choices[0].message.content.strip()
        # Try to parse JSON from the response
        if result_text.startswith("```"):
            result_text = result_text.split("\n", 1)[1].rsplit("```", 1)[0].strip()
        result = json.loads(result_text)

        return {
            "status": "ok",
            "analysis": result,
            "model_used": LLM_MODEL,
            "query_time": datetime.now(timezone.utc).isoformat(),
        }
    except json.JSONDecodeError:
        return {
            "status": "ok",
            "analysis": {
                "risk_score": 50,
                "risk_category": "Unknown",
                "impact_assessment": result_text if 'result_text' in dir() else "Analysis produced non-JSON output",
                "raw_response": result_text if 'result_text' in dir() else None,
            },
            "model_used": LLM_MODEL,
            "query_time": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as e:
        return {
            "status": "error",
            "message": f"LLM analysis failed: {str(e)}",
            "fallback": _fallback_risk_score(article_text),
        }


def _fallback_risk_score(text: str) -> dict:
    """Simple keyword-based risk scoring when LLM is unavailable."""
    high_risk_terms = ["attack", "war", "missile", "strike", "blockade", "seizure", "hijack", "sanctions"]
    medium_risk_terms = ["congestion", "delay", "typhoon", "drought", "tariff", "closure"]
    low_risk_terms = ["expansion", "improvement", "recovery", "easing", "growth"]

    text_lower = text.lower()
    high_count = sum(1 for t in high_risk_terms if t in text_lower)
    medium_count = sum(1 for t in medium_risk_terms if t in text_lower)
    low_count = sum(1 for t in low_risk_terms if t in text_lower)

    score = min(high_count * 25 + medium_count * 12 + max(0, 30 - low_count * 10), 100)

    return {
        "risk_score": score,
        "risk_category": "Auto-scored (LLM unavailable)",
        "impact_assessment": f"Keyword-based scoring: {high_count} high-risk, {medium_count} medium-risk terms detected",
        "method": "fallback_keyword",
    }


@mcp.tool()
def conflict_disaster_monitor(region: str | None = None) -> dict:
    """Monitor active conflicts, natural disasters, strikes, and disruptions affecting shipping.

    Args:
        region: Optional region to focus on (e.g., "Middle East", "East Asia").
                If not specified, returns all active events globally.

    Returns:
        Active events with type, location, severity, description,
        and estimated supply chain impact.
    """
    news = _get_news()

    # Filter for conflict/disaster categories
    event_categories = {
        "Armed Conflict", "Natural Disaster", "Labor Dispute",
        "Piracy", "Geopolitical Tension", "Sanctions",
    }

    events = []
    for article in news:
        if article["risk_category"] not in event_categories:
            continue

        if region:
            if article["region"] != region:
                region_kws = REGION_KEYWORDS.get(region, [])
                if not any(kw.lower() in article["summary"].lower() for kw in region_kws):
                    continue

        severity = "Critical" if article["risk_score"] >= 80 else \
                   "High" if article["risk_score"] >= 60 else \
                   "Medium" if article["risk_score"] >= 40 else "Low"

        events.append({
            "event_type": article["risk_category"],
            "title": article["title"],
            "location": article["region"],
            "severity": severity,
            "risk_score": article["risk_score"],
            "start_date": article["published"],
            "description": article["summary"],
            "affected_routes": article["affected_routes"],
            "impact_level": article["impact_level"],
            "source": article["source"],
        })

    events.sort(key=lambda x: x["risk_score"], reverse=True)

    return {
        "status": "ok",
        "count": len(events),
        "events": events,
        "filter": {"region": region or "Global"},
        "summary": {
            "critical": sum(1 for e in events if e["severity"] == "Critical"),
            "high": sum(1 for e in events if e["severity"] == "High"),
            "medium": sum(1 for e in events if e["severity"] == "Medium"),
            "low": sum(1 for e in events if e["severity"] == "Low"),
        },
        "query_time": datetime.now(timezone.utc).isoformat(),
    }


@mcp.tool()
def regional_risk_assessment(region: str) -> dict:
    """Get a comprehensive risk assessment for a specific geographic region.

    Args:
        region: Region name (e.g., "Middle East", "East Asia", "Northern Europe",
                "North America", "Southeast Asia", "East Africa", "Central America")

    Returns:
        Overall risk score, breakdown by risk factors, trend analysis,
        active events count, and advisory recommendations.
    """
    news = _get_news()

    # Collect articles for this region
    region_articles = []
    region_kws = REGION_KEYWORDS.get(region, [])

    for article in news:
        if article["region"] == region:
            region_articles.append(article)
        elif region_kws and any(kw.lower() in article["summary"].lower() for kw in region_kws):
            region_articles.append(article)

    if not region_articles:
        return {
            "status": "ok",
            "region": region,
            "overall_risk": 20,
            "assessment": "No significant risk events detected for this region",
            "factors": [],
            "trend": "stable",
            "advisory": "Normal operations. Continue standard monitoring protocols.",
        }

    # Calculate overall risk
    risk_scores = [a["risk_score"] for a in region_articles]
    overall_risk = min(int(max(risk_scores) * 0.7 + (sum(risk_scores) / len(risk_scores)) * 0.3), 100)

    # Build risk factors
    factors = []
    categories_seen = set()
    for article in sorted(region_articles, key=lambda x: x["risk_score"], reverse=True):
        cat = article["risk_category"]
        if cat not in categories_seen:
            categories_seen.add(cat)
            factors.append({
                "category": cat,
                "score": article["risk_score"],
                "description": article["title"],
                "impact_level": article["impact_level"],
            })

    # Determine trend
    high_risk_count = sum(1 for s in risk_scores if s >= 70)
    trend = "escalating" if high_risk_count >= 2 else \
            "elevated" if high_risk_count >= 1 else \
            "stable"

    # Generate advisory
    if overall_risk >= 80:
        advisory = f"HIGH ALERT: {region} presents critical supply chain risks. Recommend activating contingency plans, diversifying routes, and increasing buffer inventory for affected lanes."
    elif overall_risk >= 60:
        advisory = f"ELEVATED RISK: {region} has significant disruption factors. Monitor closely, prepare alternative routing, and communicate with affected carriers."
    elif overall_risk >= 40:
        advisory = f"MODERATE RISK: {region} shows some risk factors. Maintain enhanced monitoring and review contingency plans."
    else:
        advisory = f"LOW RISK: {region} conditions are generally favorable for shipping operations. Continue standard monitoring."

    # Affected routes
    all_routes = set()
    for a in region_articles:
        all_routes.update(a.get("affected_routes", []))

    return {
        "status": "ok",
        "region": region,
        "overall_risk": overall_risk,
        "risk_level": _risk_level(overall_risk),
        "factors": factors,
        "trend": trend,
        "active_events": len(region_articles),
        "affected_routes": sorted(all_routes),
        "advisory": advisory,
        "query_time": datetime.now(timezone.utc).isoformat(),
    }


def _risk_level(score: int) -> str:
    if score >= 80:
        return "Critical"
    elif score >= 60:
        return "High"
    elif score >= 40:
        return "Moderate"
    elif score >= 20:
        return "Low"
    return "Minimal"


if __name__ == "__main__":
    mcp.run()
