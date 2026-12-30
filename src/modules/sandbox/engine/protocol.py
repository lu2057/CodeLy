"""Protocollo di comunicazione IPC tra supervisore host e processo worker isolato.

Questo modulo definisce la struttura dei pacchetti scambiati tramite stdin/stdout
e implementa un protocollo di framing basato su header di lunghezza (LENGTH:<bytes>).

GARANZIA DI SICUREZZA CONTRO LO SPOOFING DEI RISULTATI:
L'uso di un header di lunghezza esatta impedisce attacchi in cui il codice sorgente
o l'output dello studente contengano stringhe ingannevoli destinate a terminare
prematuramente il messaggio o a falsificare i blocchi JSON.

Formato di un messaggio (in entrambe le direzioni), due righe di testo:

    LENGTH:123\n
    {"request_id": "...", ...}\n        <- JSON su UNA riga, lungo esattamente 123 byte

Il JSON è sempre su una sola riga perché json.dumps (senza indent) trasforma gli
"a capo" contenuti nelle stringhe in "\\n": per questo chi legge può usare due readline().
Le dataclass qui sotto vengono convertite in dizionari a mano (encode_*) e ricostruite
dai dizionari (decode_*): così si controlla esattamente quali campi viaggiano.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .exceptions import ProtocolError
from .serialization import safe_dumps, safe_loads


@dataclass(frozen=True)
class WorkerTestInput:
    """Dati di input di un singolo caso di test inviati al processo worker.

    REQUISITO DI SICUREZZA FONDAMENTALE:
    Questa struttura contiene ESCLUSIVAMENTE gli argomenti di invocazione (args e kwargs).
    NON contiene MAI il risultato atteso ('expected'), garantendo la totale segretezza
    dei test di verifica rispetto al processo worker e all'ambiente WebAssembly.
    """

    test_index: int          # posizione del test nella lista di ExerciseSpec.test_cases
    args: List[Any]          # argomenti posizionali (solo tipi JSON)
    kwargs: Dict[str, Any]   # argomenti nominali (solo tipi JSON)


@dataclass(frozen=True)
class WorkerRequest:
    """Pacchetto di richiesta inviato dal supervisore al worker tramite stdin."""

    request_id: str                     # identificativo casuale della richiesta (per i log)
    source_code: str                    # codice dello studente
    function_name: str                  # funzione da chiamare per ogni test
    test_inputs: List[WorkerTestInput]  # argomenti dei test, SENZA i valori attesi
    limits: Dict[str, Any]              # campi di ExecutionLimits come dizionario


@dataclass(frozen=True)
class WorkerTestOutput:
    """Risultato generato per un singolo caso di test all'interno di WebAssembly."""

    test_index: int                      # a quale test si riferisce
    success: bool                        # True se la funzione è terminata senza eccezioni
    actual_value: Any = None             # valore restituito dalla funzione (tipo JSON)
    error_type: Optional[str] = None     # es. "ZeroDivisionError", oppure "FuelExhausted",
                                         # "MemoryLimitExceeded", "OutputLimitExceeded"
    error_message: Optional[str] = None  # messaggio dell'eccezione
    stdout: str = ""                     # print() dello studente durante la chiamata
    stderr: str = ""
    duration_seconds: float = 0.0        # durata misurata nel worker
    # [MODIFICA CODELY - riga errore] riga dell'errore nel codice dello studente (None se ignota)
    error_line: Optional[int] = None


@dataclass(frozen=True)
class WorkerResponse:
    """Pacchetto di risposta inviato dal worker al supervisore tramite stdout."""

    request_id: str                      # stesso id della richiesta ("unknown" se illeggibile)
    status: str                          # "OK", oppure "FATAL_ERROR" se il worker è fallito
    test_outputs: List[WorkerTestOutput] = field(default_factory=list)  # uno per test eseguito
    fuel_used: Optional[int] = None      # istruzioni WebAssembly consumate in totale
    diagnostics: Dict[str, Any] = field(default_factory=dict)


def encode_worker_request(req: WorkerRequest, max_bytes: int = 256 * 1024) -> str:
    """Serializza e incapsula una WorkerRequest con header di lunghezza 'LENGTH:<byte>\\n'."""
    payload = {
        "request_id": req.request_id,
        "source_code": req.source_code,
        "function_name": req.function_name,
        "test_inputs": [
            {"test_index": ti.test_index, "args": ti.args, "kwargs": ti.kwargs}
            for ti in req.test_inputs
        ],
        "limits": req.limits,
    }
    json_str = safe_dumps(payload, max_bytes=max_bytes)
    byte_len = len(json_str.encode("utf-8"))
    return f"LENGTH:{byte_len}\n{json_str}\n"


def decode_worker_request(raw_data: str, max_bytes: int = 256 * 1024) -> WorkerRequest:
    """Decodifica una WorkerRequest estraendo i byte esatti specificati dall'header LENGTH.

    Solleva ProtocolError se l'header manca o è malformato, SerializationError se il
    JSON non è valido o contiene tipi non ammessi.
    """
    lines = raw_data.split("\n", 1)
    if len(lines) < 2 or not lines[0].startswith("LENGTH:"):
        raise ProtocolError("Busta di richiesta malformata: header 'LENGTH:' mancante")

    try:
        content_len = int(lines[0].split(":", 1)[1].strip())
    except ValueError as e:
        raise ProtocolError(f"Valore dell'header LENGTH non valido: {e}") from e

    # Legge esattamente il numero di byte dichiarato, ignorando eventuali stringhe successive
    raw_content = lines[1].encode("utf-8", errors="replace")[:content_len].decode("utf-8", errors="replace")
    payload = safe_loads(raw_content, max_bytes=max_bytes)

    test_inputs = [
        WorkerTestInput(
            test_index=item["test_index"],
            args=item["args"],
            kwargs=item["kwargs"],
        )
        for item in payload.get("test_inputs", [])
    ]

    return WorkerRequest(
        request_id=payload["request_id"],
        source_code=payload["source_code"],
        function_name=payload["function_name"],
        test_inputs=test_inputs,
        limits=payload.get("limits", {}),
    )


def encode_worker_response(resp: WorkerResponse, max_bytes: int = 256 * 1024) -> str:
    """Serializza e incapsula una WorkerResponse con header di lunghezza 'LENGTH:<byte>\\n'."""
    payload = {
        "request_id": resp.request_id,
        "status": resp.status,
        "fuel_used": resp.fuel_used,
        "diagnostics": resp.diagnostics,
        "test_outputs": [
            {
                "test_index": to.test_index,
                "success": to.success,
                "actual_value": to.actual_value,
                "error_type": to.error_type,
                "error_message": to.error_message,
                "stdout": to.stdout,
                "stderr": to.stderr,
                "duration_seconds": to.duration_seconds,
                # [MODIFICA CODELY - riga errore] il campo viaggia nel JSON tra worker e supervisore
                "error_line": to.error_line,
            }
            for to in resp.test_outputs
        ],
    }
    json_str = safe_dumps(payload, max_bytes=max_bytes)
    byte_len = len(json_str.encode("utf-8"))
    return f"LENGTH:{byte_len}\n{json_str}\n"


def decode_worker_response(raw_data: str, max_bytes: int = 256 * 1024) -> WorkerResponse:
    """Decodifica una WorkerResponse leggendo solo i byte dichiarati dall'header LENGTH."""
    lines = raw_data.split("\n", 1)
    if len(lines) < 2 or not lines[0].startswith("LENGTH:"):
        raise ProtocolError("Busta di risposta malformata: header 'LENGTH:' mancante")

    try:
        content_len = int(lines[0].split(":", 1)[1].strip())
    except ValueError as e:
        raise ProtocolError(f"Valore dell'header LENGTH non valido: {e}") from e

    raw_content = lines[1].encode("utf-8", errors="replace")[:content_len].decode("utf-8", errors="replace")
    payload = safe_loads(raw_content, max_bytes=max_bytes)

    test_outputs = [
        WorkerTestOutput(
            test_index=to["test_index"],
            success=to["success"],
            actual_value=to.get("actual_value"),
            error_type=to.get("error_type"),
            error_message=to.get("error_message"),
            stdout=to.get("stdout", ""),
            stderr=to.get("stderr", ""),
            duration_seconds=to.get("duration_seconds", 0.0),
            # [MODIFICA CODELY - riga errore] .get(): un worker vecchio che non lo invia produce None
            error_line=to.get("error_line"),
        )
        for to in payload.get("test_outputs", [])
    ]

    return WorkerResponse(
        request_id=payload["request_id"],
        status=payload["status"],
        fuel_used=payload.get("fuel_used"),
        diagnostics=payload.get("diagnostics", {}),
        test_outputs=test_outputs,
    )
