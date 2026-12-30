"""Gerarchia delle eccezioni tipizzate di dominio per Codely Sandbox.

Fornisce classi di errore specifiche per categorizzare precisamente i problemi
riscontrati durante la validazione, la serializzazione o l'esecuzione WebAssembly.
"""

from typing import Optional


class SandboxError(Exception):
    """Eccezione base di dominio per tutti gli errori generati dalla sandbox Codely."""

    def __init__(self, message: str, details: Optional[dict] = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class InvalidRequestError(SandboxError):
    """Sollevata quando ExerciseSpec, TestCase o la configurazione sono malformati."""


class SecurityPolicyError(SandboxError):
    """Sollevata quando il codice sorgente viola la policy didattica o di sicurezza dell'AST."""


class ResourceLimitError(SandboxError):
    """Classe base per tutti gli errori legati all'esaurimento dei budget di risorse."""


class ExecutionTimeoutError(ResourceLimitError):
    """Sollevata quando un'esecuzione supera il timeout di tempo reale (wall-clock watchdog)."""


class FuelExhaustedError(ResourceLimitError):
    """Sollevata quando l'esecuzione WebAssembly consuma tutto il budget di istruzioni (Fuel)."""


class MemoryLimitExceededError(ResourceLimitError):
    """Sollevata quando la memoria lineare WebAssembly supera il tetto massimo di byte assegnato."""


class OutputLimitExceededError(ResourceLimitError):
    """Sollevata quando l'output prodotto su stdout o stderr supera il limite configurato."""


class RuntimeUnavailableError(SandboxError):
    """Sollevata quando il runtime WebAssembly (Wasmtime o binario CPython WASI) non è reperibile sul disco."""


class RuntimeExecutionError(SandboxError):
    """Sollevata quando il runtime WebAssembly incorre in un errore interno o in un trap non gestito."""


class WorkerCrashError(RuntimeExecutionError):
    """Sollevata quando il processo worker figlio termina inaspettatamente o viene terminato dal SO."""


class ProtocolError(SandboxError):
    """Sollevata quando la serializzazione o il protocollo IPC tra host e worker fallisce o è corrotto."""


class SerializationError(SandboxError):
    """Sollevata quando gli input o gli output non possono essere convertiti in modo sicuro in JSON."""
