"""演示 API：网关约定（X-Chemq-User）和公网演示的每日提问上限。不调模型。"""
from datetime import date
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from chemq import api  # noqa: E402
from chemq.schemas import Answer  # noqa: E402


@pytest.fixture
def client(monkeypatch):
    calls = []

    def fake_answer(question, as_of=None, scope=None):
        calls.append(question)
        return Answer(trace_id="t", answer="ok", intent="metric_query")

    monkeypatch.setattr(api, "answer", fake_answer)
    monkeypatch.setattr(api, "limit", api.DailyLimit(2))
    return NS(http=TestClient(api.app), calls=calls)


def ask(client, user="demo"):
    headers = {"X-Chemq-User": user} if user else {}
    return client.http.post("/ask", json={"question": "q"}, headers=headers)


def test_request_without_user_is_rejected_before_counting(client):
    assert ask(client, user=None).status_code == 401
    assert ask(client).status_code == 200 and ask(client).status_code == 200   # 401 没占用名额


def test_daily_limit_returns_429_and_does_not_call_the_model(client):
    assert [ask(client).status_code for _ in range(3)] == [200, 200, 429]
    assert len(client.calls) == 2


def test_limit_resets_on_a_new_utc_day():
    limit = api.DailyLimit(1)
    assert limit.take(date(2026, 11, 22)) and not limit.take(date(2026, 11, 22))
    assert limit.take(date(2026, 11, 23))


def test_zero_means_no_limit():
    limit = api.DailyLimit(0)
    assert all(limit.take(date(2026, 11, 22)) for _ in range(1000))
