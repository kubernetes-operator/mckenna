"""Phase 5 AI gateway: mock provider, fact check, schema/length rules, anthropic path via a fake SDK client."""
import json
import sys
import types

import pytest

from makenna.ai import gateway as ai
from tests.integration.test_reports import H, SUMMARY, c, create  # noqa: F401  (fixtures/helpers)


def suggest(c, rid, key):
    r = c.post(f"/api/v1/admin/reports/{rid}/ai-suggest", headers=H["editor"], json={"block_key": key})
    assert r.status_code == 200, r.text
    return r.json()


def test_mock_suggestion_uses_facts_only_and_is_recorded(c, monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    rep = create(c)
    out = suggest(c, rep["id"], "topic")
    assert out["provider"] == "mock" and out["status"] == "ok", out
    assert ai.SUMMARY_MIN <= len(out["output"]["summary"]) <= ai.SUMMARY_MAX
    assert "9.2.1" in out["output"]["summary"] or "9.20.2" in out["output"]["summary"]
    note = suggest(c, rep["id"], "security")
    assert note["apply_to"] == "note" and note["status"] == "ok"
    # suggestion is not applied: the report is unchanged
    rv = c.get(f"/api/v1/admin/reports/{rep['id']}", headers=H["editor"]).json()
    assert rv["revision_no"] == 1 and rv["manifest"]["blocks"][0]["summary"] == rep["manifest"]["blocks"][0]["summary"]
    st = c.get("/api/v1/admin/ai/status", headers=H["editor"]).json()
    assert st["provider"] == "mock" and len(st["recent"]) == 2
    assert c.post(f"/api/v1/admin/reports/{rep['id']}/ai-suggest", headers=H["editor"],
                  json={"block_key": "foot"}).status_code == 422


def test_fact_check_rejects_invented_values():
    facts = {"tables": [{"heading": "x", "columns": ["제품", "버전"], "rows": [["Kubernetes", "9.2.1"]]}], "target": {}}
    ok = ai.check("topic", {"title": "Kubernetes 9.2.1", "summary": "가" * 100}, facts)
    assert ok == []
    bad = ai.check("topic", {"title": "Kubernetes 9.3.0 출시", "summary": "CVE-2099-7777 대응 필요 " + "가" * 90}, facts)
    assert any("9.3.0" in p and "cve-2099-7777" in p for p in bad)
    assert ai.check("topic", {"title": "t", "summary": "짧음"}, facts)[0].startswith("100자평 길이")


class FakeResp:
    def __init__(self, parsed, stop="end_turn"):
        self.parsed_output, self.stop_reason, self.model = parsed, stop, "claude-opus-5-5"
        self.usage = types.SimpleNamespace(input_tokens=120, output_tokens=40)
        self._request_id = "req_fixture"


def fake_sdk(monkeypatch, resp, calls):
    import anthropic

    class Client:
        def __init__(self, **kw):
            calls.append(("init", kw))
            self.beta = types.SimpleNamespace(messages=types.SimpleNamespace(parse=self._parse))

        def _parse(self, **kw):
            calls.append(("parse", kw))
            if isinstance(resp, Exception):
                raise resp
            return resp
    monkeypatch.setattr(anthropic, "Anthropic", Client)


def test_anthropic_provider_request_shape_and_results(c, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    rep = create(c)
    assert "LLM_API_KEY" in suggest(c, rep["id"], "topic")["problems"][0]  # not configured -> clear message
    monkeypatch.setenv("LLM_API_KEY", "x" * 24)
    calls = []
    fake_sdk(monkeypatch, FakeResp(ai.TopicOut(title="Kubernetes 9.2.1 정리", summary=SUMMARY)), calls)
    out = suggest(c, rep["id"], "topic")
    assert out["status"] == "ok" and out["provider"] == "anthropic" and out["model"] == "claude-opus-5-5"
    kw = calls[-1][1]
    assert kw["model"] == "claude-opus-5-5" and kw["output_format"] is ai.TopicOut and kw["fallbacks"] == "default"
    assert kw["betas"] == ["server-side-fallback-2026-07-01"] and "thinking" not in kw
    facts = json.loads(kw["messages"][0]["content"].split("<facts>")[1].split("</facts>")[0])
    assert all("source_url" not in json.dumps(t) for t in facts["tables"])  # only cells of included rows
    assert "x" * 24 not in json.dumps(c.get("/api/v1/admin/ai/status", headers=H["editor"]).json())
    # invented version -> rejected; refusal -> refused
    fake_sdk(monkeypatch, FakeResp(ai.TopicOut(title="Kubernetes 9.9.9", summary=SUMMARY)), calls)
    assert suggest(c, rep["id"], "topic")["status"] == "rejected"
    fake_sdk(monkeypatch, FakeResp(None, stop="refusal"), calls)
    assert suggest(c, rep["id"], "topic")["status"] == "refused"
