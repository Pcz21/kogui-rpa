from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import logging
import sqlite3
from threading import Lock

log = logging.getLogger(__name__)


def now():
    return datetime.now(timezone.utc)


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as con:
            con.executescript("""
            CREATE TABLE IF NOT EXISTS Execucao (
                IDExecucao INTEGER PRIMARY KEY, Origem TEXT NOT NULL,
                Status TEXT NOT NULL, IniciadoEm TEXT NOT NULL, FinalizadoEm TEXT,
                DuracaoSegundos REAL, TotalItens INTEGER NOT NULL DEFAULT 0,
                TotalSucesso INTEGER NOT NULL DEFAULT 0,
                TotalFalha INTEGER NOT NULL DEFAULT 0, MensagemErro TEXT
            );
            CREATE TABLE IF NOT EXISTS ExecucaoItem (
                IDExecucaoItem INTEGER PRIMARY KEY,
                IDExecucao INTEGER NOT NULL REFERENCES Execucao(IDExecucao),
                Ordem INTEGER NOT NULL, Paciente TEXT NOT NULL,
                Status TEXT NOT NULL, Tentativas INTEGER NOT NULL,
                MensagemErro TEXT, EvidenciaCaminho TEXT, ProcessadoEm TEXT NOT NULL
            );
            """)

    @contextmanager
    def connect(self):
        con = sqlite3.connect(self.path, timeout=10)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        try:
            with con:
                yield con
        finally:
            con.close()

    def start(self, orig, when):
        with self.connect() as con:
            return con.execute(
                "INSERT INTO Execucao (Origem,Status,IniciadoEm) VALUES (?,'EM_ANDAMENTO',?)",
                (orig, when.isoformat()),
            ).lastrowid

    def item(self, run, order, status, tries, error):
        with self.connect() as con:
            con.execute("""INSERT INTO ExecucaoItem
            (IDExecucao, Ordem, Paciente, Status, Tentativas, MensagemErro, ProcessadoEm)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
                        (run, order, f"Item {order}", status, tries, error, now().isoformat()))

    def finish(self, run, started, success, failure, error):
        ended = now()
        status = ("SUCESSO_PARCIAL" if success else "FALHA") if failure or error else "SUCESSO"
        with self.connect() as con:
            con.execute("""UPDATE Execucao SET Status=?, FinalizadoEm=?, DuracaoSegundos=?,
                TotalItens=?, TotalSucesso=?, TotalFalha=?, MensagemErro=? WHERE IDExecucao=?""",
                (status, ended.isoformat(), (ended-started).total_seconds(),
                 success+failure, success, failure, error, run))

    def list_runs(self):
        with self.connect() as con:
            return [dict(x) for x in con.execute("SELECT * FROM Execucao ORDER BY IDExecucao DESC")]

    def detail(self, run):
        with self.connect() as con:
            row = con.execute("SELECT * FROM Execucao WHERE IDExecucao=?", (run,)).fetchone()
            if row is None:
                return None
            items = con.execute("""SELECT * FROM ExecucaoItem
                WHERE IDExecucao=? ORDER BY IDExecucaoItem""", (run,))
            return {**dict(row), "Itens": [dict(x) for x in items]}

    def metrics(self, next_run):
        with self.connect() as con:
            row = con.execute("""SELECT COUNT(*) AS TotalExecucoes,
              COALESCE(SUM(TotalSucesso),0) AS TotalSucesso,
              COALESCE(SUM(TotalFalha),0) AS TotalFalha,
              COALESCE(AVG(DuracaoSegundos),0) AS DuracaoMediaSegundos,
              MAX(IniciadoEm) AS UltimaExecucao FROM Execucao""").fetchone()
        result = dict(row)
        total = result["TotalSucesso"] + result["TotalFalha"]
        result["TaxaSucesso"] = round(result["TotalSucesso"] / total * 100, 2) if total else 0.0
        result["ProximaExecucaoAgendada"] = next_run.isoformat() if next_run else None
        return result


class Service:
    def __init__(self, store, queue, browser_factory):
        self.store, self.queue, self.browser_factory = store, queue, browser_factory
        self.guard = Lock()
        self.pool = ThreadPoolExecutor(max_workers=1)

    def trigger(self, origin):
        if not self.guard.acquire(blocking=False):
            log.info("Disparo %s ignorado: execução em andamento", origin)
            return None
        started = now()
        try:
            run = self.store.start(origin, started)
            self.pool.submit(self.execute, run, started)
            return run
        except Exception:
            self.guard.release()
            raise

    def execute(self, run, started):
        successes = failures = 0
        main_error = None
        try:
            log.info("Execução %s iniciada", run)
            items = self.queue.pending()
            if items:
                with self.browser_factory() as browser:
                    for item in items:
                        order = item["Ordem"]
                        stage = "verificação na tela"
                        try:
                            seen = browser.confirmed(item)
                            if seen is None:
                                raise RuntimeError("Estado anterior incerto")
                            if not seen:
                                stage = "agendamento na tela"
                                browser.schedule(item)
                            stage = "baixa na fila"
                            self.queue.remove(order)
                        except Exception as exc:
                            failures += 1
                            # Não persistir mensagens brutas com nomes, URLs ou protocolo.
                            error = f"{stage}: {type(exc).__name__}"
                            if getattr(exc, "status", None):
                                error += f" HTTP {exc.status}"
                            self.store.item(run, order, "FALHA", 1, error)
                            log.warning("Execução %s item %s: %s", run, order, error)
                        else:
                            successes += 1
                            self.store.item(run, order, "SUCESSO", 1, None)
                            log.info("Execução %s item %s concluído", run, order)
        except Exception as exc:
            main_error = f"Falha geral: {type(exc).__name__}"
            if getattr(exc, "status", None):
                main_error += f" HTTP {exc.status}"
            log.error("Execução %s: %s", run, main_error)
        finally:
            try:
                self.store.finish(run, started, successes, failures, main_error)
            finally:
                self.guard.release()
