"""AI client: model choice and automatic fallback, using a simulated service."""
import json

import httpx

from workmate.llm.client import LLMClient, LLMConfig, candidate_models


def service(behaviour: dict, seen: list):
    """behaviour: model -> 'ok' | 'retired' | 'busy'."""
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": f"models/{m}"} for m in behaviour]})
        body = json.loads(req.content)
        m = body["model"]
        seen.append(m)
        b = behaviour[m]
        if b == "retired":
            return httpx.Response(404, json={"error": {"message": f"models/{m} is no longer available"}})
        if b == "busy":
            return httpx.Response(503, json={"error": {"message": "high demand"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": f"hi from {m}"}}]})
    return httpx.MockTransport(handler)


def client(behaviour, seen):
    return LLMClient(LLMConfig(base_url="https://x.invalid/v1/", max_retries=1), api_key="k",
                     transport=service(behaviour, seen))


def test_candidates_order_and_filtering():
    avail = ["models/gemini-2.5-flash", "models/gemini-3.5-flash", "models/gemini-3.5-flash-lite",
             "models/gemini-2.5-flash-preview-tts", "models/gemini-3.5-transcribe", "models/text-embedding-004"]
    c = candidate_models(avail)
    assert c[0] == "gemini-3.5-flash" and "gemini-2.5-flash-preview-tts" not in c
    assert "gemini-3.5-transcribe" not in c


def test_retired_model_is_skipped_for_good(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    seen = []
    c = client({"gemini-3.5-flash": "retired", "gemini-3-flash-preview": "ok"}, seen)
    assert c.text([{"role": "user", "content": "x"}]) == "hi from gemini-3-flash-preview"
    assert c.text([{"role": "user", "content": "x"}]) == "hi from gemini-3-flash-preview"
    assert seen.count("gemini-3.5-flash") == 1


def test_busy_model_falls_back(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    seen = []
    c = client({"gemini-3.5-flash": "busy", "gemini-3.5-flash-lite": "ok"}, seen)
    assert c.text([{"role": "user", "content": "x"}]) == "hi from gemini-3.5-flash-lite"
    assert c.model == "gemini-3.5-flash-lite"


def test_pinned_model_is_used(monkeypatch):
    seen = []
    c = client({"gemini-3.5-flash": "ok", "gemini-3.5-flash-lite": "ok"}, seen)
    c.set_model("gemini-3.5-flash-lite")
    c.text([{"role": "user", "content": "x"}])
    assert seen == ["gemini-3.5-flash-lite"]
