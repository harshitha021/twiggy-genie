"""What the README promises to graders: exact endpoints, exact tool names, working test logins, documented settings."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from twiggy import seed
from twiggy.config import Settings
from twiggy.main import create_app
from twiggy.tools import TOOLS

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def client():
    with TestClient(create_app(run_simulator=False)) as c:
        yield c


def test_tool_names_are_exactly_the_contract():
    assert list(TOOLS) == ["search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order", "place_order", "track_order", "cancel_order"]


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg", "everything"])
def test_eval_token_contract(client, diet):
    body = {"diet": diet, "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
    r = client.post("/api/eval/token", json=body)
    assert r.is_success and list(r.json()) == ["token"]
    me = client.get("/api/me", headers={"Authorization": "Bearer " + r.json()["token"]}).json()
    assert {k: me[k] for k in body} == body


def test_mcp_endpoint_needs_a_token(client):
    assert client.post("/mcp", json={}).status_code == 401


def test_readme_logins_work_and_reseeding_is_safe(client):
    assert seed.seed_demo_users() == 0  # already created at start-up
    for email, name, diet, *_ in seed.DEMO_USERS:
        assert f"`{email}`" in README and seed.DEMO_PASSWORD in README
        r = client.post("/api/auth/login", json={"email": email, "password": seed.DEMO_PASSWORD})
        assert r.status_code == 200 and (r.json()["profile"]["name"], r.json()["profile"]["diet"]) == (name, diet)


def test_env_example_has_only_real_settings_and_no_secret():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    names = re.findall(r"^([A-Z_]+)=", text, re.M)
    assert names and {n.lower() for n in names} <= set(Settings.model_fields)
    assert re.search(r"^LLM_API_KEY=[ \t]*$", text, re.M)


@pytest.mark.parametrize("heading", ["## Setup", "## Test logins", "## Feature status", "## AI usage log"])
def test_readme_has_the_required_sections(heading):
    assert heading in README
