"""M7 (OI-31): NVIDIA's free API as the first route, OpenRouter's free route second. Only verified free model ids;
the next route only when a route is unavailable; any reported cost refused. httpx is faked: no network."""
import copy
import json

import httpx
import pytest

from opdesk import checker


def fake(monkeypatch, answers):
    """answers: {provider host part: list of (status, json)}; records every call."""
    calls = []

    def post(url, timeout, headers, json):
        host = "nvidia" if "nvidia.com" in url else "openrouter"
        calls.append((host, json["model"], json["max_tokens"]))
        status, body = answers[host].pop(0)
        return httpx.Response(status, json=body)
    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setenv("NVIDIA_API_KEY", "dummy-nv")
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy-or")
    return calls


def ok(text, usage=None):
    return 200, {"choices": [{"finish_reason": "stop", "message": {"content": text}}], "usage": usage or {}}


def routes():
    return checker.FreeRoutes([checker.NvidiaFree(checker.NvidiaFree.FREE_MODELS[0]),
                               checker.OpenRouterFree("nvidia/nemotron-3.5-super-vl:free")])


def test_only_verified_free_model_ids():
    with pytest.raises(ValueError):
        checker.NvidiaFree("meta/llama-3.1-405b-instruct")
    with pytest.raises(ValueError):
        checker.OpenRouterFree("nvidia/nemotron-3.5-super-vl")
    with pytest.raises(ValueError):
        checker.FreeRoutes([checker.CodexCLI()])


def test_nvidia_answers_first(monkeypatch):
    calls = fake(monkeypatch, {"nvidia": [ok("hello")], "openrouter": []})
    a = routes().ask("p")
    assert a.text == "hello" and a.model.startswith("nvidia/") and a.cost_class == "free"
    assert [c[0] for c in calls] == ["nvidia"]


@pytest.mark.parametrize("status", [429, 503])
def test_unavailable_nvidia_falls_back_to_openrouter(monkeypatch, status):
    calls = fake(monkeypatch, {"nvidia": [(status, {"error": "busy"})], "openrouter": [ok("hi")]})
    a = routes().ask("p")
    assert a.model.startswith("openrouter/") and [c[0] for c in calls] == ["nvidia", "openrouter"]


def test_a_bad_answer_is_not_retried_on_another_route(monkeypatch):
    calls = fake(monkeypatch, {"nvidia": [ok("   ")], "openrouter": [ok("x")]})
    with pytest.raises(checker.Malformed):
        routes().ask("p")
    assert [c[0] for c in calls] == ["nvidia"]


def test_any_reported_cost_stops_at_once(monkeypatch):
    calls = fake(monkeypatch, {"nvidia": [ok("x", {"cost": 0.002})], "openrouter": [ok("x")]})
    with pytest.raises(checker.UnexpectedCharge):
        routes().ask("p")
    assert [c[0] for c in calls] == ["nvidia"]


def test_all_routes_down_is_an_error_not_a_guess(monkeypatch):
    fake(monkeypatch, {"nvidia": [(429, {})], "openrouter": [(429, {})]})
    with pytest.raises(checker.ClientError):
        routes().ask("p")


def test_a_larger_retry_never_changes_the_shared_client():
    r = routes()
    bigger, _ = checker.retry_request(r, checker.Truncated("cut"))
    assert bigger.max_tokens == 8000 and r.max_tokens == 4000
    assert all(x.max_tokens == 4000 for x in r.routes)


def test_the_interpreter_uses_nvidia_and_records_its_price_source(env, ag, monkeypatch):
    from opdesk.agents import interpreter
    answer = '{"intent":"interest","facts":[],"slot":null}'
    calls = fake(monkeypatch, {"nvidia": [ok(answer)], "openrouter": []})
    ag.ex.interpreter_client = interpreter.default_client()
    out = ag.mail("ines-vale", "tallowbrook", "Sounds interesting, tell me more.", eid="nv-1")
    assert out["intent"] == "interest" and calls[0][0] == "nvidia"
    row = env.c.execute("SELECT price_source, cost_class, reserved_usd FROM budget_reservations"
                        " WHERE purpose LIKE 'interpret%'").fetchone()
    assert row["cost_class"] == "free" and row["reserved_usd"] == 0 and "NVIDIA" in row["price_source"]
    step = env.c.execute("SELECT model FROM trace_steps WHERE action LIKE 'interpret_%'").fetchone()
    assert step["model"].startswith("nvidia/") and "+" not in step["model"]      # the route that answered
