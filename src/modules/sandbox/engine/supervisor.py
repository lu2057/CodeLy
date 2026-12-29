"""Supervisore di processo, watchdog di esecuzione e valutatore fidato dei test.

Questo modulo orchestra l'intero ciclo di vita dell'esecuzione:
1. Valida gli input e applica l'analisi statica AST.
2. Mantiene la segretezza assoluta dei test attesi (expected values).
3. Avvia il processo worker in una scratch directory isolata con ambiente minimale.
4. Applica il watchdog temporale bloccando i processi che non terminano (proc.kill).
5. Effettua il confronto autoritativo tra i risultati prodotti e i risultati attesi.

Perché due processi
-------------------
Il codice dello studente non gira mai nel processo dell'applicazione. Il supervisore
(questo file, nel processo principale) avvia un processo figlio, il worker
(``python -m engine.worker``, oppure ``<eseguibile> --sandbox-worker`` dentro un
eseguibile PyInstaller: vedi _comando_worker()), e gli manda la richiesta su stdin. Se il worker si blocca,
va in crash o consuma troppo, il supervisore lo uccide con proc.kill() e l'applicazione
continua a funzionare.

Pool di worker
--------------
Avviare un worker costa: un nuovo processo Python, l'import di wasmtime e il caricamento
di python.cwasm. Per questo i worker che hanno finito bene vengono tenuti in un pool
(WorkerPool) e riusati per la richiesta successiva. Un worker ucciso dal watchdog o
terminato male viene scartato e sostituito alla richiesta seguente. Ogni test usa
comunque un'istanza WebAssembly nuova (vedi wasmtime_backend.py), quindi riusare il
worker non fa passare dati da un'esecuzione all'altra.
"""

import atexit
import concurrent.futures
import math
import os
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .exceptions import (
    InvalidRequestError,
    SecurityPolicyError,
)
from .limits import ExecutionLimits
from .models import (
    ExecutionResult,
    ExecutionStatus,
    ExerciseSpec,
    TestCaseResult,
)
from .policy import PolicyConfig, validate_source_policy
from .protocol import (
    WorkerRequest,
    WorkerTestInput,
    decode_worker_response,
    encode_worker_request,
)
from .logging_config import get_logger
from .paths import SecureScratchDirectory
from .serialization import sanitize_text, validate_json_value

logger = get_logger("supervisor")

# Semaforo globale per limitare il numero massimo di esecuzioni contemporanee sull'host.
# Ogni execute() lo acquisisce prima di usare un worker e lo rilascia alla fine (finally).
# Il valore è fisso a 32: non usa ExecutionLimits.max_concurrent_executions.
_CONCURRENCY_SEMAPHORE = threading.BoundedSemaphore(value=32)

#   _CARTELLA_MOTORE      = .../engine                 (la cartella di questo file)
#   _MODULO_WORKER        = "engine.worker"            (il modulo da avviare con -m)
#   _PERCORSO_PER_WORKER  = .../  (la cartella che CONTIENE engine/, da mettere in PYTHONPATH)
_CARTELLA_MOTORE = Path(__file__).resolve().parent
_MODULO_WORKER = f"{_CARTELLA_MOTORE.name}.worker"
_PERCORSO_PER_WORKER = str(_CARTELLA_MOTORE.parent)


# Argomento da riga di comando che chiede all'eseguibile di fare da worker invece di
# avviare l'app. Serve solo quando Codely è impacchettato con PyInstaller: vedi
# _comando_worker() qui sotto e avvia_worker_se_richiesto() in sandbox.py.
FLAG_WORKER = "--sandbox-worker"


def _comando_worker() -> List[str]:
    """Restituisce il comando con cui avviare un nuovo processo worker.

    Il comando dipende da come è stato avviato Codely:

    - Da sorgente (``python main.py``): sys.executable è l'interprete Python, quindi il
      comando è ``python -m engine.worker``, esattamente come prima della modifica.

    - Dentro un eseguibile PyInstaller (codely.exe, pacchetto .deb...): l'interprete è
      chiuso DENTRO l'eseguibile e sys.executable è l'eseguibile stesso. Lanciare
      ``codely.exe -m engine.worker`` aprirebbe una seconda copia dell'app (l'exe non
      capisce "-m"), quindi lo si lancia con FLAG_WORKER: ``codely.exe --sandbox-worker``.
      Sarà avvia_worker_se_richiesto(), chiamata in cima al main dell'app, a riconoscere
      l'argomento e a far partire il ciclo del worker al posto dell'interfaccia.

    Come si capisce in quale caso siamo: PyInstaller aggiunge l'attributo ``sys.frozen``
    (= True) solo dentro l'eseguibile; da sorgente non esiste. getattr(..., False) evita
    l'AttributeError nel caso normale.

    In entrambi i casi codice, argomenti e risultati NON passano dalla riga di comando:
    viaggiano su stdin/stdout del worker con il protocollo di protocol.py.
    """
    if getattr(sys, "frozen", False):
        return [sys.executable, FLAG_WORKER]
    return [sys.executable, "-m", _MODULO_WORKER]


def _values_match(actual: Any, expected: Any) -> bool:
    """Confronta il valore calcolato dal guest con il valore atteso conservato dall'host.

    Regole di equivalenza:
    1. Distinzione rigorosa tra booleani e interi: in Python True == 1, ma nei test didattici
       un booleano True NON deve essere considerato equivalente al numero intero 1.
    2. Tolleranza floating point: per i numeri decimali viene utilizzata math.isclose()
       per gestire gli inevitabili errori di arrotondamento della rappresentazione IEEE 754.
    3. Uguaglianza strutturale per liste, stringhe e dizionari.
    """
    if type(actual) is not type(expected):
        # Impedisce che True venga confuso con 1 o False con 0
        if isinstance(actual, bool) or isinstance(expected, bool):
            return actual is expected
        # Confronto ibrido tra int e float (es. 5 == 5.0) con tolleranza
        if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
            return math.isclose(float(actual), float(expected), rel_tol=1e-9, abs_tol=1e-12)
        return False

    # Confronto tra numeri float puri con epsilon di tolleranza
    if isinstance(actual, float) and isinstance(expected, float):
        return math.isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-12)

    return bool(actual == expected)


class PooledWorker:
    """Rappresenta un singolo processo worker gestito all'interno del pool riutilizzabile.

    Tiene insieme il processo (proc, con stdin/stdout collegati al supervisore) e la sua
    cartella scratch (cartella di lavoro del processo), che va cancellata quando il
    worker viene chiuso.
    """

    def __init__(self, proc: subprocess.Popen, scratch_dir: SecureScratchDirectory) -> None:
        self.proc = proc
        self.scratch_dir = scratch_dir
        self.created_at = time.perf_counter()

    def is_alive(self) -> bool:
        """Verifica se il processo worker è ancora in esecuzione."""
        return self.proc.poll() is None

    def close(self) -> None:
        """Termina il processo worker e rimuove in modo sicuro la sua cartella scratch."""
        try:
            if self.is_alive():
                # Invia il comando di terminazione ordinata: il worker legge "QUIT"
                # come riga di intestazione ed esce dal suo ciclo (vedi worker.py).
                # Se entro 0,3 s non è uscito, viene ucciso.
                try:
                    if self.proc.stdin:
                        self.proc.stdin.write("QUIT\n")
                        self.proc.stdin.flush()
                    self.proc.wait(timeout=0.3)
                except Exception:
                    pass
                if self.is_alive():
                    self.proc.kill()
                    self.proc.wait(timeout=0.3)
        except Exception:
            pass
        finally:
            self.scratch_dir.cleanup()


class WorkerPool:
    """Pool gestito e thread-safe di processi worker per eliminare l'overhead di bootstrap su Linux e Windows.

    Mantiene un insieme di processi worker caldi pronti ad eseguire le richieste.
    Se un worker va in crash o supera il timeout watchdog (kill), viene automaticamente
    eliminato dal pool e sostituito con uno nuovo alla successiva richiesta.
    """

    def __init__(self, max_idle: int = 4) -> None:
        # max_idle: quanti worker inattivi tenere al massimo; quelli in più vengono chiusi.
        # _lock protegge la lista: execute() può essere chiamato da thread diversi.
        self._max_idle = max_idle
        self._idle_workers: List[PooledWorker] = []
        self._lock = threading.Lock()
        self._closed = False

    def acquire(self, minimal_env: Dict[str, str]) -> PooledWorker:
        """Acquisisce un worker disponibile dal pool oppure ne avvia uno nuovo se il pool è vuoto."""
        with self._lock:
            while self._idle_workers:
                worker = self._idle_workers.pop()
                if worker.is_alive():
                    return worker
                else:
                    worker.close()

        # Nessun worker pronto nel pool: avvia un nuovo processo worker isolato
        scratch = SecureScratchDirectory(prefix="codely_pool_worker_")
        scratch_path = scratch.__enter__()
        proc = subprocess.Popen(
            _comando_worker(),  # [MODIFICA CODELY - struttura piatta, eseguibile] vedi _comando_worker()
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(scratch_path),
            env=minimal_env,
            text=True,
            encoding="utf-8",
        )
        return PooledWorker(proc=proc, scratch_dir=scratch)

    def release(self, worker: PooledWorker) -> None:
        """Restituisce un worker al pool se ancora integro e se la capienza massima non è superata."""
        with self._lock:
            if not self._closed and worker.is_alive() and len(self._idle_workers) < self._max_idle:
                self._idle_workers.append(worker)
                return
        worker.close()

    def discard(self, worker: PooledWorker) -> None:
        """Elimina definitivamente un worker non più valido (es. terminato o ucciso dal watchdog)."""
        worker.close()

    def shutdown(self) -> None:
        """Chiude tutti i worker attivi nel pool al termine dell'applicazione."""
        with self._lock:
            self._closed = True
            workers = list(self._idle_workers)
            self._idle_workers.clear()
        for w in workers:
            w.close()


# Pool globale di worker caldi e thread pool per il monitoraggio watchdog.
# Sono globali (uno per tutto il programma) così ogni execute() condivide gli stessi worker.
# Il watchdog funziona così: la lettura della risposta del worker (bloccante) avviene in
# un thread di _WATCHDOG_EXECUTOR; il thread principale aspetta il risultato al massimo
# wall_timeout_seconds e, se non arriva, uccide il worker.
# atexit: alla chiusura dell'applicazione i worker rimasti vengono terminati.
_GLOBAL_WORKER_POOL = WorkerPool(max_idle=4)
_WATCHDOG_EXECUTOR = concurrent.futures.ThreadPoolExecutor(max_workers=32, thread_name_prefix="codely_watchdog")
atexit.register(_GLOBAL_WORKER_POOL.shutdown)
atexit.register(_WATCHDOG_EXECUTOR.shutdown, wait=False)


def reset_worker_pool() -> None:
    """Funzione di utilità per resettare o chiudere il pool di worker (es. durante test specifici)."""
    _GLOBAL_WORKER_POOL.shutdown()
    with _GLOBAL_WORKER_POOL._lock:
        _GLOBAL_WORKER_POOL._closed = False


class ProcessSupervisor:
    """Coordina l'esecuzione del processo worker, gestisce il timeout ed esegue la verifica.

    Args del costruttore:
        limits: limiti di risorse (default: ExecutionLimits()).
        policy: policy AST del motore (default: PolicyConfig()).
        use_worker_pool: True = riusa i worker del pool globale (default, più veloce);
            False = avvia un worker nuovo per ogni richiesta e lo chiude alla fine.
    """

    def __init__(
        self,
        limits: Optional[ExecutionLimits] = None,
        policy: Optional[PolicyConfig] = None,
        use_worker_pool: bool = True,
    ) -> None:
        self.limits = limits or ExecutionLimits()
        self.policy = policy or PolicyConfig()
        self.use_worker_pool = use_worker_pool

    def execute(self, exercise: ExerciseSpec) -> ExecutionResult:
        """Esegue e verifica la sottomissione di un esercizio Python.

        Garantisce:
        - Validazione preventiva degli input e della policy AST prima dell'avvio WASM.
        - Segretezza dei test: 'expected' non lascia mai questo metodo.
        - Watchdog con terminazione garantita del worker in caso di loop infinito.
        - Risultato categorizzato privo di stack trace dell'host o segreti di sistema.
        """
        request_id = secrets.token_hex(8)
        start_time = time.perf_counter()
        logger.info(f"Avvio richiesta di esecuzione {request_id} per la funzione '{exercise.function_name}'")

        # ---------------------------------------------------------------------
        # FASE 1: Convalida della richiesta e conformità dei tipi JSON
        # ---------------------------------------------------------------------
        if not isinstance(exercise, ExerciseSpec):
            return ExecutionResult(
                status=ExecutionStatus.INVALID_REQUEST,
                success=False,
                error_message="La richiesta deve essere un'istanza di ExerciseSpec",
                request_id=request_id,
            )

        if not exercise.function_name or not exercise.function_name.isidentifier():
            return ExecutionResult(
                status=ExecutionStatus.INVALID_REQUEST,
                success=False,
                error_message=f"Nome di funzione mancante o non valido: '{exercise.function_name}'",
                request_id=request_id,
            )

        if len(exercise.test_cases) > self.limits.max_test_cases:
            return ExecutionResult(
                status=ExecutionStatus.INVALID_REQUEST,
                success=False,
                error_message=f"Il numero di casi di test ({len(exercise.test_cases)}) supera il limite di {self.limits.max_test_cases}",
                request_id=request_id,
            )

        # Convalida ricorsiva che argomenti e risultati attesi rispettino la whitelist JSON
        for idx, tc in enumerate(exercise.test_cases):
            try:
                for arg in tc.args:
                    validate_json_value(arg, max_depth=self.limits.max_nesting_depth)
                for k, v in tc.kwargs.items():
                    if not isinstance(k, str):
                        raise InvalidRequestError("Le chiavi dei kwargs devono essere stringhe")
                    validate_json_value(v, max_depth=self.limits.max_nesting_depth)
                validate_json_value(tc.expected, max_depth=self.limits.max_nesting_depth)
            except Exception as e:
                return ExecutionResult(
                    status=ExecutionStatus.INVALID_REQUEST,
                    success=False,
                    error_message=f"Il caso di test #{idx} contiene dati non conformi: {e}",
                    request_id=request_id,
                )

        # ---------------------------------------------------------------------
        # FASE 2: Analisi statica AST pre-flight (Sintassi e Policy didattica)
        # ---------------------------------------------------------------------
        try:
            validate_source_policy(
                source_code=exercise.source_code,
                function_name=exercise.function_name,
                config=self.policy,
                max_source_bytes=self.limits.max_source_bytes,
            )
        except InvalidRequestError as e:
            return ExecutionResult(
                status=ExecutionStatus.SYNTAX_ERROR,
                success=False,
                error_message=str(e),
                request_id=request_id,
                diagnostics={"details": e.details},
            )
        except SecurityPolicyError as e:
            return ExecutionResult(
                status=ExecutionStatus.SECURITY_POLICY_REJECTED,
                success=False,
                error_message=str(e),
                request_id=request_id,
            )

        # ---------------------------------------------------------------------
        # FASE 3: Preparazione del payload worker (ESCLUSIONE dei valori attesi)
        # ---------------------------------------------------------------------
        worker_inputs = [
            WorkerTestInput(test_index=idx, args=tc.args, kwargs=tc.kwargs)
            for idx, tc in enumerate(exercise.test_cases)
        ]

        worker_req = WorkerRequest(
            request_id=request_id,
            source_code=exercise.source_code,
            function_name=exercise.function_name,
            test_inputs=worker_inputs,
            limits={
                "wall_timeout_seconds": self.limits.wall_timeout_seconds,
                "fuel_limit": self.limits.fuel_limit,
                "max_guest_memory_bytes": self.limits.max_guest_memory_bytes,
                "max_source_bytes": self.limits.max_source_bytes,
                "max_input_bytes": self.limits.max_input_bytes,
                "max_stdout_bytes": self.limits.max_stdout_bytes,
                "max_stderr_bytes": self.limits.max_stderr_bytes,
                "max_result_bytes": self.limits.max_result_bytes,
                "max_test_cases": self.limits.max_test_cases,
                "max_nesting_depth": self.limits.max_nesting_depth,
                "max_scratch_bytes": self.limits.max_scratch_bytes,
                "max_concurrent_executions": self.limits.max_concurrent_executions,
            },
        )
        encoded_request = encode_worker_request(worker_req, max_bytes=self.limits.max_input_bytes)

        # ---------------------------------------------------------------------
        # FASE 4: Controllo di concorrenza sull'host
        # ---------------------------------------------------------------------
        acquired = _CONCURRENCY_SEMAPHORE.acquire(timeout=5.0)
        if not acquired:
            return ExecutionResult(
                status=ExecutionStatus.RUNTIME_FAILURE,
                success=False,
                error_message="Raggiunto il limite di concorrenza massimo dell'host. Richiesta rifiutata.",
                request_id=request_id,
            )

        try:
            # -----------------------------------------------------------------
            # FASE 5: Avvio o acquisizione del processo worker riutilizzabile
            # -----------------------------------------------------------------
            # Ambiente minimale ed igienizzato: rimossi token, chiavi API o credenziali personali
            minimal_env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                # [MODIFICA CODELY - struttura piatta]
                # Prima: str(get_project_root() / "src"). Ora la cartella che contiene
                # engine/, così il worker trova il pacchetto "engine" (vedi _MODULO_WORKER).
                "PYTHONPATH": _PERCORSO_PER_WORKER,
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
                "LANG": "C.UTF-8",
                "LC_ALL": "C.UTF-8",
            }
            # Variabili indispensabili per l'esecuzione del processo Python su Windows
            for win_var in (
                "SYSTEMROOT",
                "SystemRoot",
                "WINDIR",
                "windir",
                "PATHEXT",
                "TEMP",
                "TMP",
                "LOCALAPPDATA",
                "USERPROFILE",
                "HOMEDRIVE",
                "HOMEPATH",
                "PROCESSOR_ARCHITECTURE",
                "PROCESSOR_ARCHITEW6432",
                "PROCESSOR_IDENTIFIER",
                "PROCESSOR_LEVEL",
                "PROCESSOR_REVISION",
                "NUMBER_OF_PROCESSORS",
                "SYSTEMDRIVE",
            ):
                if win_var in os.environ:
                    minimal_env[win_var] = os.environ[win_var]

            if sys.platform == "win32" and "PROCESSOR_ARCHITECTURE" not in minimal_env:
                import platform
                arch = platform.machine()
                if arch:
                    minimal_env["PROCESSOR_ARCHITECTURE"] = arch

            # Propaga la posizione del runtime WASI se specificata
            if "CODELY_WASI_RUNTIME_DIR" in os.environ:
                minimal_env["CODELY_WASI_RUNTIME_DIR"] = os.environ["CODELY_WASI_RUNTIME_DIR"]
            elif "CODELINGO_WASI_RUNTIME_DIR" in os.environ:
                minimal_env["CODELY_WASI_RUNTIME_DIR"] = os.environ["CODELINGO_WASI_RUNTIME_DIR"]

            # Ottimizzazione Worker Recycling: acquisizione dal pool riutilizzabile o avvio isolato
            worker: Optional[PooledWorker] = None
            proc: subprocess.Popen
            temp_scratch: Optional[SecureScratchDirectory] = None

            if self.use_worker_pool:
                worker = _GLOBAL_WORKER_POOL.acquire(minimal_env)
                proc = worker.proc
            else:
                temp_scratch = SecureScratchDirectory(prefix=f"codely_run_{request_id}_")
                scratch_path = temp_scratch.__enter__()
                proc = subprocess.Popen(
                    _comando_worker(),  # [MODIFICA CODELY - struttura piatta, eseguibile] vedi _comando_worker()
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    cwd=str(scratch_path),
                    env=minimal_env,
                    text=True,
                    encoding="utf-8",
                )

            try:
                assert proc.stdin is not None
                proc.stdin.write(encoded_request)
                proc.stdin.flush()
            except Exception as e:
                logger.error(f"Errore di invio dati al worker: {e}")
                if worker:
                    _GLOBAL_WORKER_POOL.discard(worker)
                elif temp_scratch:
                    temp_scratch.cleanup()
                total_duration = time.perf_counter() - start_time
                return ExecutionResult(
                    status=ExecutionStatus.RUNTIME_FAILURE,
                    success=False,
                    total_tests=len(exercise.test_cases),
                    failed_tests=len(exercise.test_cases),
                    duration_seconds=total_duration,
                    error_message=f"Errore di comunicazione con il worker: {e}",
                    request_id=request_id,
                )

            def _read_worker_output(p: subprocess.Popen) -> str:
                """Legge la risposta del worker: riga "LENGTH:n" + riga con il JSON.

                Gira in un thread del watchdog, perché readline() resta bloccata finché
                il worker non scrive: se il codice dello studente non termina, è il
                thread principale (future.result con timeout) a smettere di aspettare.
                Stringa vuota = il worker ha chiuso stdout (è terminato).
                """
                assert p.stdout is not None
                hdr = p.stdout.readline()
                if not hdr:
                    return ""
                body = p.stdout.readline()
                return f"{hdr}{body}"

            raw_stdout = ""
            future = _WATCHDOG_EXECUTOR.submit(_read_worker_output, proc)
            try:
                raw_stdout = future.result(timeout=self.limits.wall_timeout_seconds)
            except concurrent.futures.TimeoutError:
                # WATCHDOG HARD: Interrompe forzatamente il worker se non risponde nel tempo limite
                logger.warning(
                    f"La richiesta {request_id} ha superato il timeout ({self.limits.wall_timeout_seconds}s); arresto forzato del worker"
                )
                try:
                    proc.kill()
                except Exception:
                    pass
                if worker:
                    _GLOBAL_WORKER_POOL.discard(worker)
                elif temp_scratch:
                    temp_scratch.cleanup()

                total_duration = time.perf_counter() - start_time
                return ExecutionResult(
                    status=ExecutionStatus.TIMEOUT,
                    success=False,
                    total_tests=len(exercise.test_cases),
                    failed_tests=len(exercise.test_cases),
                    duration_seconds=total_duration,
                    error_message=f"Tempo limite superato: l'esecuzione ha oltrepassato {self.limits.wall_timeout_seconds} secondi",
                    timed_out=True,
                    resource_exhausted=True,
                    request_id=request_id,
                )

            # Verifica codice di terminazione o anomalia del worker:
            # nessuna risposta oppure processo già uscito con codice diverso da 0.
            if not raw_stdout or (proc.poll() is not None and proc.poll() != 0):
                raw_stderr = ""
                try:
                    if proc.stderr:
                        raw_stderr = proc.stderr.read()
                except Exception:
                    pass
                if worker:
                    _GLOBAL_WORKER_POOL.discard(worker)
                elif temp_scratch:
                    temp_scratch.cleanup()

                exit_code = proc.poll() if proc.poll() is not None else -1
                logger.error(f"Processo worker terminato in modo anomalo (codice: {exit_code}). Stderr: {raw_stderr}")
                total_duration = time.perf_counter() - start_time
                return ExecutionResult(
                    status=ExecutionStatus.RUNTIME_FAILURE,
                    success=False,
                    total_tests=len(exercise.test_cases),
                    failed_tests=len(exercise.test_cases),
                    duration_seconds=total_duration,
                    stdout=sanitize_text(raw_stdout, self.limits.max_stdout_bytes),
                    stderr=sanitize_text(raw_stderr, self.limits.max_stderr_bytes),
                    error_message=f"Il processo worker è terminato in modo anomalo (codice di uscita: {exit_code})",
                    request_id=request_id,
                )

            # -----------------------------------------------------------------
            # FASE 6: Decodifica della risposta del worker
            # -----------------------------------------------------------------
            try:
                response = decode_worker_response(raw_stdout, max_bytes=self.limits.max_result_bytes * 2)
                # Restituisce il worker integro al pool per le successive esecuzioni
                if worker and response.status == "FATAL_ERROR":
                    _GLOBAL_WORKER_POOL.discard(worker)
                elif worker:
                    _GLOBAL_WORKER_POOL.release(worker)
                elif temp_scratch:
                    temp_scratch.cleanup()
            except Exception as e:
                if worker:
                    _GLOBAL_WORKER_POOL.discard(worker)
                elif temp_scratch:
                    temp_scratch.cleanup()
                total_duration = time.perf_counter() - start_time
                return ExecutionResult(
                    status=ExecutionStatus.INTERNAL_ERROR,
                    success=False,
                    total_tests=len(exercise.test_cases),
                    failed_tests=len(exercise.test_cases),
                    duration_seconds=total_duration,
                    error_message=f"Impossibile decodificare la risposta del processo worker: {e}",
                    request_id=request_id,
                )

            # -----------------------------------------------------------------
            # FASE 7: Valutazione autoritativa dei test rispetto ai valori attesi
            # -----------------------------------------------------------------
            total_duration = time.perf_counter() - start_time
            test_results: List[TestCaseResult] = []
            passed_count = 0
            failed_count = 0
            accumulated_stdout = []
            accumulated_stderr = []
            dominant_error_status: Optional[ExecutionStatus] = None
            dominant_error_message: Optional[str] = None
            resource_exhausted = False

            # Il worker può aver eseguito solo una parte dei test (si ferma al primo
            # esaurimento di risorse): si indicizzano le risposte per numero di test.
            output_by_index = {to.test_index: to for to in response.test_outputs}

            for idx, tc in enumerate(exercise.test_cases):
                to = output_by_index.get(idx)
                if to is None:
                    # Test non eseguito (ad esempio per esaurimento risorse in un test precedente,
                    # oppure risposta "FATAL_ERROR" del worker, che non contiene test_outputs).
                    # In Codely c'è un solo test: l'adattatore riconosce questo caso perché
                    # error_message è valorizzato e lo restituisce come errore.
                    test_results.append(
                        TestCaseResult(
                            test_index=idx,
                            passed=False,
                            expected=tc.expected,
                            error_message="Test ignorato a causa del fallimento dell'esecuzione precedente",
                        )
                    )
                    failed_count += 1
                    continue

                if to.stdout:
                    accumulated_stdout.append(to.stdout)
                if to.stderr:
                    accumulated_stderr.append(to.stderr)

                if to.error_type:
                    err_type = to.error_type
                    # Classifica la tipologia di errore di risorsa o runtime
                    if err_type == "FuelExhausted":
                        dominant_error_status = ExecutionStatus.FUEL_EXHAUSTED
                        dominant_error_message = to.error_message
                        resource_exhausted = True
                    elif err_type in ("MemoryLimitExceeded", "MemoryError"):
                        dominant_error_status = ExecutionStatus.MEMORY_LIMIT_EXCEEDED
                        dominant_error_message = to.error_message
                        resource_exhausted = True
                    elif err_type == "OutputLimitExceeded":
                        dominant_error_status = ExecutionStatus.OUTPUT_LIMIT_EXCEEDED
                        dominant_error_message = to.error_message
                        resource_exhausted = True
                    elif not dominant_error_status:
                        dominant_error_status = ExecutionStatus.RUNTIME_ERROR
                        dominant_error_message = f"{err_type}: {to.error_message}"

                    test_results.append(
                        TestCaseResult(
                            test_index=idx,
                            passed=False,
                            actual=None,
                            expected=tc.expected,
                            error_message=f"{to.error_type}: {to.error_message}",
                            # [MODIFICA CODELY - riga errore] riga dell'errore ricevuta dal worker
                            error_line=to.error_line,
                            stdout=to.stdout,
                            stderr=to.stderr,
                            duration_seconds=to.duration_seconds,
                        )
                    )
                    failed_count += 1
                else:
                    # VERIFICA AUTORITATIVA DELL'HOST: Confronta actual del guest con expected dell'host.
                    # In Codely expected è None, quindi il test risulta quasi sempre "fallito"
                    # (stato TEST_FAILURE): l'adattatore lo ignora e usa solo actual.
                    is_match = _values_match(to.actual_value, tc.expected)
                    if is_match:
                        passed_count += 1
                    else:
                        failed_count += 1

                    test_results.append(
                        TestCaseResult(
                            test_index=idx,
                            passed=is_match,
                            actual=to.actual_value,
                            expected=tc.expected,
                            stdout=to.stdout,
                            stderr=to.stderr,
                            duration_seconds=to.duration_seconds,
                        )
                    )

            # Determinazione dello stato finale complessivo
            if dominant_error_status:
                final_status = dominant_error_status
                final_success = False
                final_msg = dominant_error_message
            elif failed_count > 0:
                final_status = ExecutionStatus.TEST_FAILURE
                final_success = False
                final_msg = f"{failed_count} su {len(exercise.test_cases)} casi di test sono falliti"
            else:
                final_status = ExecutionStatus.SUCCESS
                final_success = True
                final_msg = None

            return ExecutionResult(
                status=final_status,
                success=final_success,
                total_tests=len(exercise.test_cases),
                passed_tests=passed_count,
                failed_tests=failed_count,
                test_results=test_results,
                duration_seconds=total_duration,
                stdout=sanitize_text("\n".join(accumulated_stdout), self.limits.max_stdout_bytes),
                stderr=sanitize_text("\n".join(accumulated_stderr), self.limits.max_stderr_bytes),
                error_message=final_msg,
                resource_exhausted=resource_exhausted,
                request_id=request_id,
                diagnostics={
                    "fuel_used": response.fuel_used,
                    "backend": response.diagnostics.get("backend", "wasmtime"),
                },
            )

        finally:
            _CONCURRENCY_SEMAPHORE.release()
