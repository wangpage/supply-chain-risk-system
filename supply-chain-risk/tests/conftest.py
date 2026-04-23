"""Shared test fixtures for supply-chain-risk test suite."""

import json
import pytest
from pathlib import Path

DATA_DIR = Path(__file__).parent.parent


@pytest.fixture
def mock_vessels():
    with open(DATA_DIR / "mcp-shipping" / "data" / "mock_vessels.json", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def mock_ports():
    with open(DATA_DIR / "mcp-shipping" / "data" / "mock_ports.json", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def mock_schedules():
    with open(DATA_DIR / "mcp-shipping" / "data" / "mock_schedules.json", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def mock_news():
    with open(DATA_DIR / "mcp-news" / "data" / "mock_news.json", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def mock_dwell_time():
    with open(DATA_DIR / "mcp-operational" / "data" / "mock_dwell_time.json", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def mock_carbon_data():
    with open(DATA_DIR / "mcp-operational" / "data" / "mock_carbon_data.json", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def mock_canal_data():
    with open(DATA_DIR / "mcp-operational" / "data" / "mock_canal_restrictions.json", encoding="utf-8") as f:
        return json.load(f)
