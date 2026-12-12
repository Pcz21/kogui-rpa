from contextlib import asynccontextmanager
from datetime import timezone
from functools import partial
import logging
import os
from uuid import UUID

from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException

from .adapters import Demo, HttpQueue, SeleniumSite
from .core import Service, Store


def make_app(service=None, interval_minutes=30):
    @asynccontextmanager
    async def life(app):
        load_dotenv()
        logging.basicConfig(level=logging.INFO,
                            format="%(asctime)s %(levelname)s %(name)s %(message)s")
        # httpx informa a URL da chamada por padrão; aqui a URL contém protocolo.
        logging.getLogger("httpx").setLevel(logging.WARNING)
        job_service = service or from_env()
        scheduler = BackgroundScheduler(timezone=timezone.utc)
        if os.getenv("RPA_ENABLE_SCHEDULER", "1") == "1":
            scheduler.add_job(job_service.trigger, "interval", minutes=interval_minutes,
                              id="rpa", args=["AGENDADA"], coalesce=True, max_instances=1)
        app.state.service = job_service
        app.state.scheduler = scheduler
        scheduler.start()
        try:
            yield
        finally:
            scheduler.shutdown(wait=True)
            job_service.pool.shutdown(wait=True)

    app = FastAPI(title="Kogui RPA — Agendamentos", lifespan=life)

    @app.post("/execucoes", status_code=202)
    def start():
        run = app.state.service.trigger("MANUAL")
        if run is None:
            raise HTTPException(status_code=409, detail="Já existe uma execução em andamento")
        return {"IDExecucao": run}

    @app.get("/execucoes")
    def runs():
        return app.state.service.store.list_runs()

    @app.get("/execucoes/{IDExecucao}")
    def run_detail(IDExecucao: int):
        result = app.state.service.store.detail(IDExecucao)
        if result is None:
            raise HTTPException(status_code=404, detail="Execução não encontrada")
        return result

    @app.get("/metricas")
    def metrics():
        job = app.state.scheduler.get_job("rpa")
        return app.state.service.store.metrics(job.next_run_time if job else None)

    return app


def from_env():
    mode = os.getenv("RPA_MODE", "demo")
    database = os.getenv("RPA_DB", f"data/{mode}.sqlite3")
    store = Store(database)
    if mode == "demo":
        demo = Demo()
        return Service(store, demo, demo.session)
    if mode != "kogui":
        raise ValueError("RPA_MODE deve ser demo ou kogui")
    base = os.getenv("RPA_BASE_URL", "https://hexasaude.kogui.com.br").rstrip("/")
    protocol = os.getenv("RPA_PROTOCOL", "")
    try:
        protocol = str(UUID(protocol))
    except ValueError:
        raise ValueError("Configure o GUID recebido por e-mail em RPA_PROTOCOL") from None
    timeout = int(os.getenv("RPA_TIMEOUT", "12"))
    headless = os.getenv("RPA_HEADLESS", "1") == "1"
    attempts = max(1, int(os.getenv("RPA_RETRY", "2")))
    queue = HttpQueue(base, protocol, timeout, attempts, int(os.getenv("RPA_MAX_ITEMS", "0")))
    browser = partial(SeleniumSite.session, base, protocol, timeout, headless)
    return Service(store, queue, browser)


app = make_app()
