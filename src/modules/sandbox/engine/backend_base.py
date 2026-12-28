"""Contratto astratto e modelli di base per i backend di esecuzione WebAssembly.

Questo modulo definisce la classe base astratta WasmRuntimeBackend, che consente
di disaccoppiare il resto dell'applicazione dai dettagli specifici del motore
di esecuzione (es. Wasmtime, WasmEdge, Wasmer).

In Codely esiste una sola implementazione, WasmtimeBackend (wasmtime_backend.py).
Prima della struttura piatta questo file si chiamava runtime/base.py.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from .limits import ExecutionLimits


@dataclass
class GuestExecutionOutput:
    """Output grezzo restituito dall'esecuzione di un singolo test all'interno del guest WebAssembly."""

    # Indica se l'esecuzione all'interno del guest è terminata senza errori non gestiti
    success: bool

    # Valore restituito dalla funzione invocata (se terminata con successo)
    return_value: Any = None

    # Tipologia di eccezione (es. 'ZeroDivisionError', 'ValueError') se sollevata
    error_type: Optional[str] = None

    # Messaggio testuale dell'errore
    error_message: Optional[str] = None

    # [MODIFICA CODELY - riga errore]
    # Riga del codice dello studente in cui e' avvenuto l'errore (None se ignota).
    # Ha un valore di default, quindi il codice esistente continua a funzionare.
    error_line: Optional[int] = None

    # Output catturato su standard output durante il singolo test
    stdout: str = ""

    # Output catturato su standard error durante il singolo test
    stderr: str = ""

    # Numero di istruzioni WebAssembly consumate (se il fuel metering è attivo)
    fuel_consumed: Optional[int] = None

    # Durata misurata dall'host per il singolo test in secondi
    duration_seconds: float = 0.0


class WasmRuntimeBackend(ABC):
    """Interfaccia astratta che ogni motore di esecuzione WebAssembly deve implementare."""

    @abstractmethod
    def is_available(self) -> bool:
        """Verifica se il runtime WebAssembly e i binari compilati sono operativi sul sistema."""
        pass

    @abstractmethod
    def get_version_info(self) -> Dict[str, Any]:
        """Restituisce dettagli e versioni del backend a scopo diagnostico."""
        pass

    @abstractmethod
    def execute_test(
        self,
        source_code: str,
        function_name: str,
        args: List[Any],
        kwargs: Dict[str, Any],
        limits: ExecutionLimits,
        scratch_dir: Optional[str] = None,
    ) -> GuestExecutionOutput:
        """Esegue una singola invocazione di test all'interno di un'istanza WebAssembly isolata."""
        pass

    @abstractmethod
    def cleanup(self) -> None:
        """Rilascia eventuali risorse persistenti, descrittori o file temporanei."""
        pass
