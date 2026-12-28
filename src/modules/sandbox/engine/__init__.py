"""Codely Sandbox: Motore sicuro di esecuzione Python basato su WebAssembly.

Fornisce un confine di isolamento rigido basato su Wasmtime e CPython WASI,
proteggendo l'applicazione desktop didattica dall'esecuzione di codice non attendibile.

Come è organizzato il motore (tutti i file stanno in questa cartella):

    api.py               execute_code(): l'unico punto di ingresso usato da ../sandbox.py
    supervisor.py        processo PRINCIPALE: valida, avvia il worker, watchdog, confronta i risultati
    worker.py            processo SEPARATO (python -m engine.worker): riceve la richiesta, esegue i test
    wasmtime_backend.py  dentro il worker: avvia CPython in WebAssembly ed esegue il codice dello studente
    backend_base.py      interfaccia astratta che wasmtime_backend implementa
    runtime_locator.py   trova python.wasm e la libreria standard in runtimes/
    policy.py            controllo AST interno del motore (più semplice di ../ast_checker.py)
    protocol.py          formato dei messaggi supervisore <-> worker (JSON con header LENGTH)
    serialization.py     controllo dei tipi JSON e pulizia dell'output
    models.py            dataclass di input e output (ExerciseSpec, ExecutionResult, ...)
    limits.py            limiti di risorse (ExecutionLimits)
    exceptions.py        eccezioni del motore
    paths.py             percorsi (cartella del runtime, cartelle temporanee)
    logging_config.py    configurazione dei log

Percorso di una richiesta:

    execute_code (api) -> ProcessSupervisor.execute (supervisor, processo principale)
        --stdin/stdout--> run_worker (worker, processo figlio)
            -> WasmtimeBackend.execute_test (una istanza WebAssembly NUOVA per ogni test)
        <--risposta JSON-- worker
    -> confronto con i valori attesi -> ExecutionResult

Questo file ri-esporta i nomi principali, così si può scrivere ``from engine import execute_code``.
L'adattatore ``sandbox.py`` invece importa direttamente dai singoli file (``from .engine.api import ...``).
"""


from .api import check_runtime_status, execute_code
from .exceptions import (
    ExecutionTimeoutError,
    FuelExhaustedError,
    InvalidRequestError,
    MemoryLimitExceededError,
    OutputLimitExceededError,
    ProtocolError,
    ResourceLimitError,
    RuntimeExecutionError,
    RuntimeUnavailableError,
    SandboxError,
    SecurityPolicyError,
    SerializationError,
)
from .limits import ExecutionLimits
from .models import (
    ExecutionResult,
    ExecutionStatus,
    ExerciseSpec,
    TestCase,
    TestCaseResult,
)
from .policy import PolicyConfig

__version__ = "0.1.0"

__all__ = [
    # Funzioni di ingresso pubbliche
    "execute_code",
    "check_runtime_status",
    # Modelli di dati
    "ExerciseSpec",
    "TestCase",
    "TestCaseResult",
    "ExecutionResult",
    "ExecutionStatus",
    "ExecutionLimits",
    "PolicyConfig",
    # Gerarchia delle eccezioni
    "SandboxError",
    "InvalidRequestError",
    "SecurityPolicyError",
    "ResourceLimitError",
    "ExecutionTimeoutError",
    "FuelExhaustedError",
    "MemoryLimitExceededError",
    "OutputLimitExceededError",
    "RuntimeUnavailableError",
    "RuntimeExecutionError",
    "ProtocolError",
    "SerializationError",
]
