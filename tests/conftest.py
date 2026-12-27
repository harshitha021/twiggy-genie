import os
import tempfile
from pathlib import Path

import pytest

# isolate settings BEFORE twiggy is imported anywhere
_TMP = Path(tempfile.mkdtemp(prefix="twiggy-test-"))
os.environ["DATABASE_URL"] = f"sqlite:///{(_TMP / 'test.db').as_posix()}"
os.environ["LLM_API_KEY"] = ""
os.environ["SIM_ENABLED"] = "false"
os.environ["SIM_TIME_SCALE"] = "600"  # 1 simulated minute = 0.1s
os.environ["AUTH_RATE_LIMIT_PER_MINUTE"] = "100000"
os.environ["MCP_ALLOWED_HOSTS"] = "*"

from twiggy import db, seed  # noqa: E402
from twiggy.api.deps import limiter  # noqa: E402
from twiggy.genie import parser  # noqa: E402
from twiggy.services import simulator  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _database():
    db.init_engine()
    seed.create_schema()
    seed.seed_catalogue()
    yield


@pytest.fixture(autouse=True)
def _reset():
    limiter.reset()
    simulator.set_clock(lambda: __import__("datetime").datetime.now(__import__("datetime").timezone.utc))
    parser.reset_vocabulary_cache()
    yield


@pytest.fixture
def make_user():
    from twiggy.db import session_scope
    from twiggy.schemas import EvalTokenIn
    from twiggy.services import users

    def _make(diet="veg", allergens=(), city="Bengaluru", budget=500):
        with session_scope() as s:
            user, token = users.create_eval_user(s, EvalTokenIn(diet=diet, allergens=list(allergens), city=city, budget=budget))
            return user.id, token

    return _make
