import copy
from datetime import UTC, datetime

import pytest

from app import tools
from app.agent import CapstoneAgent
from app.config import Settings
from app.llm import OfflineModel
from app.seed import seed
from app.store import MemoryStore

CUSTOMER = "CUST-0001"
OTHER_CUSTOMER = "CUST-0002"
SUPPORT = "SL-001"
OWNER = "BO-001"
REVIEWER = "RV-001"
NOW = datetime(2026, 3, 1, tzinfo=UTC)


@pytest.fixture
def store():
    s = MemoryStore()
    seed(s)
    return s


@pytest.fixture
def settings():
    return Settings(memory_retention_days=30, eval_threshold=0.8, cost_budget_per_1000=5.0,
                    rollback_budget_seconds=300.0)


@pytest.fixture
def agent(store, settings):
    return CapstoneAgent(store, OfflineModel(), settings, clock=lambda: NOW)


@pytest.fixture
def manifest(store):
    return copy.deepcopy(store.get("release_manifest", "1.0.0"))
