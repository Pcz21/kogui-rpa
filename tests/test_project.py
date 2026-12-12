import time
from threading import Event

import pytest
from fastapi.testclient import TestClient

from rpa.adapters import Demo, HttpQueue
from rpa.api import make_app
from rpa.core import Service, Store


@pytest.fixture(autouse=True)
def enable_test_scheduler(monkeypatch):
    # Os testes usam serviços fictícios e não dependem do .env da plataforma.
    monkeypatch.setenv("RPA_ENABLE_SCHEDULER", "1")


def result(client, run):
    for _ in range(250):
        value = client.get(f"/execucoes/{run}").json()
        if value["Status"] != "EM_ANDAMENTO":
            return value
        time.sleep(0.01)
    raise AssertionError("Execução demorou demais")


def test_demo_end_to_end(tmp_path):
    demo = Demo()
    svc = Service(Store(tmp_path / "demo.db"), demo, demo.session)
    with TestClient(make_app(svc)) as client:
        assert client.get("/openapi.json").status_code == 200
        start = client.post("/execucoes")
        assert start.status_code == 202
        run = result(client, start.json()["IDExecucao"])
        assert (run["TotalSucesso"], run["Status"], run["Origem"]) == (10, "SUCESSO", "MANUAL")
        assert len(run["Itens"]) == 10
        assert demo.pending() == []
        assert len(demo.booked) == 10
        assert client.get("/execucoes").json()[0]["IDExecucao"] == run["IDExecucao"]
        metrics = client.get("/metricas").json()
        assert metrics["TaxaSucesso"] == 100
        assert metrics["ProximaExecucaoAgendada"]
        assert client.get("/execucoes/999").status_code == 404


def test_guard_manual_and_scheduled(tmp_path):
    entered, release = Event(), Event()

    class Slow(Demo):
        def schedule(self, item):
            entered.set()
            if not release.wait(3):
                raise TimeoutError
            super().schedule(item)

    demo = Slow(1)
    svc = Service(Store(tmp_path / "guard.db"), demo, demo.session)
    with TestClient(make_app(svc)) as client:
        first = client.post("/execucoes").json()["IDExecucao"]
        try:
            assert entered.wait(3)
            assert client.post("/execucoes").status_code == 409
            assert svc.trigger("AGENDADA") is None
        finally:
            release.set()
        assert result(client, first)["TotalSucesso"] == 1


def test_job_calls_scheduler(tmp_path):
    demo = Demo(1)
    svc = Service(Store(tmp_path / "job.db"), demo, demo.session)
    with TestClient(make_app(svc, interval_minutes=0.005)) as client:
        end = time.monotonic() + 2
        while time.monotonic() < end:
            runs = client.get("/execucoes").json()
            if runs and runs[-1]["Status"] == "SUCESSO":
                assert runs[-1]["Origem"] == "AGENDADA"
                assert runs[-1]["TotalSucesso"] == 1
                return
            time.sleep(0.02)
        raise AssertionError("O APScheduler não completou o disparo")


def test_failed_removal_does_not_duplicate_and_batch_continues(tmp_path):
    class FailRemoval(Demo):
        n = 0
        schedules = []

        def schedule(self, item):
            self.schedules.append(item["Ordem"])
            super().schedule(item)

        def remove(self, order):
            if order == 1 and self.n == 0:
                self.n += 1
                raise TimeoutError
            super().remove(order)

    demo = FailRemoval(2)
    svc = Service(Store(tmp_path / "retry.db"), demo, demo.session)
    with TestClient(make_app(svc)) as client:
        first = result(client, client.post("/execucoes").json()["IDExecucao"])
        assert first["Status"] == "SUCESSO_PARCIAL"
        assert demo.schedules == [1, 2]
        assert list(demo.items) == [1]
        second = result(client, client.post("/execucoes").json()["IDExecucao"])
        assert second["Status"] == "SUCESSO"
        assert demo.pending() == []
        assert demo.schedules == [1, 2]


def test_never_remove_after_unconfirmed_schedule(tmp_path):
    class Timeout(Demo):
        def schedule(self, item):
            if item["Ordem"] == 1:
                raise TimeoutError
            super().schedule(item)

    demo = Timeout(2)
    svc = Service(Store(tmp_path / "timeout.db"), demo, demo.session)
    with TestClient(make_app(svc)) as client:
        run = result(client, client.post("/execucoes").json()["IDExecucao"])
        assert run["TotalFalha"] == 1
        assert run["TotalSucesso"] == 1
        assert list(demo.items) == [1]


def test_queue_filters_removed_and_accepts_already_removed(monkeypatch):
    import httpx
    monkeypatch.setattr(httpx, "request", lambda verb, *args, **kwargs:
        httpx.Response(200, json={"Itens": [{"Ordem": 1, "Removido": False},
                                            {"Ordem": 2, "Removido": True}]})
        if verb == "GET" else httpx.Response(409))
    queue = HttpQueue("http://example.test", "demo", 1, 1)
    assert queue.pending()[0]["Ordem"] == 1
    assert len(queue.pending()) == 1
    queue.remove(1)
