"""Modelli di dati tipizzati per le richieste di esecuzione, i casi di test e i risultati.

Questo modulo definisce i contratti di dati scambiati tra chi usa il motore
(in Codely: l'adattatore ``sandbox.py``) e il motore di sandboxing.

Sono dataclass ed Enum: restano DENTRO il modulo sandbox. Verso il resto del progetto
l'adattatore li traduce nei TypedDict condivisi (RunResult), perché pywebview
accetta solo tipi JSON.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class ExecutionStatus(str, Enum):
    """Esiti categorizzati dell'esecuzione di un esercizio.

    Permette alla GUI di mostrare messaggi e icone appropriate in base
    alla tipologia esatta di fallimento o successo.
    """

    SUCCESS = "SUCCESS"                                    # Tutti i test hanno prodotto il risultato atteso
    TEST_FAILURE = "TEST_FAILURE"                          # Codice valido ma uno o più test hanno prodotto output errato
    SYNTAX_ERROR = "SYNTAX_ERROR"                          # Errore di sintassi Python rilevato prima dell'avvio WASM
    RUNTIME_ERROR = "RUNTIME_ERROR"                        # Eccezione Python sollevata a runtime (es. ZeroDivisionError, IndexError)
    TIMEOUT = "TIMEOUT"                                    # Superato il limite di tempo reale (wall-clock timeout watchdog)
    FUEL_EXHAUSTED = "FUEL_EXHAUSTED"                      # Esaurito il budget di istruzioni WebAssembly (loop infinito bloccato)
    MEMORY_LIMIT_EXCEEDED = "MEMORY_LIMIT_EXCEEDED"        # Superato il tetto di memoria lineare WebAssembly (max_guest_memory_bytes)
    OUTPUT_LIMIT_EXCEEDED = "OUTPUT_LIMIT_EXCEEDED"        # Troppo testo prodotto su stdout o stderr (> max_stdout_bytes)
    SECURITY_POLICY_REJECTED = "SECURITY_POLICY_REJECTED"  # Violazione della policy didattica AST (es. import os, eval)
    INVALID_REQUEST = "INVALID_REQUEST"                    # Richiesta malformata o argomenti non conformi a JSON
    RUNTIME_UNAVAILABLE = "RUNTIME_UNAVAILABLE"            # Runtime WASI o binario python.wasm non presente sul disco
    RUNTIME_FAILURE = "RUNTIME_FAILURE"                    # Crash anomalo del processo worker o del backend
    INTERNAL_ERROR = "INTERNAL_ERROR"                      # Errore inaspettato nel protocollo o nel supervisore host


@dataclass(frozen=True)
class TestCase:
    """Specifica di un singolo caso di test per una funzione Python.

    NOTA CRUCIALE SULLA SICUREZZA DEI TEST NASCOSTI:
    Il campo 'expected' è confidenziale: rimane esclusivamente sul supervisore host
    e non viene MAI trasmesso all'interprete WebAssembly guest, impedendo che codice
    studente o malevolo possa leggerlo a runtime o manometterlo.
    """

    __test__ = False  # Indica a pytest che questa è una classe dati e non una test suite di pytest

    # Argomenti posizionali da passare alla funzione (devono essere tipi JSON ammessi)
    args: List[Any] = field(default_factory=list)

    # Argomenti nominali (chiave-valore) da passare alla funzione
    kwargs: Dict[str, Any] = field(default_factory=dict)

    # Risultato atteso confidenziale (custodito solo dall'host per il confronto finale).
    # In Codely vale sempre None: il confronto con il valore atteso lo fa il modulo
    # lessons, non la sandbox (vedi Sandbox._run in sandbox.py).
    expected: Any = None

    # Descrizione opzionale mostrata allo studente nella UI (es. 'Test numeri negativi')
    description: Optional[str] = None


@dataclass(frozen=True)
class ExerciseSpec:
    """Specifica completa di un esercizio sottomesso per la valutazione.

    Rappresenta l'input principale passato all'API pubblica della sandbox.
    """

    # Codice sorgente Python scritto dallo studente
    source_code: str

    # Nome della funzione da invocare per i test (es. 'somma')
    function_name: str

    # Lista di casi di test (visibili e nascosti) da eseguire
    test_cases: List[TestCase] = field(default_factory=list)


@dataclass
class TestCaseResult:
    """Esito valutato di un singolo caso di test."""

    # Indice numerico del test (0, 1, 2...)
    test_index: int

    # True se il valore calcolato dal guest è identico al valore atteso sul supervisore
    passed: bool

    # Valore effettivo restituito dalla funzione nel guest (None in caso di eccezione)
    actual: Any = None

    # Valore atteso conservato dall'host
    expected: Any = None

    # Messaggio di errore categorizzato se la funzione ha sollevato un'eccezione
    error_message: Optional[str] = None

    # [MODIFICA CODELY - riga errore]
    # Riga del codice dello studente in cui e' avvenuto l'errore (None se ignota,
    # per esempio per timeout, memoria esaurita o test superato).
    error_line: Optional[int] = None

    # Output stampato su stdout specificamente durante questo caso di test
    stdout: str = ""

    # Output stampato su stderr specificamente durante questo caso di test
    stderr: str = ""

    # Durata di esecuzione del test misurata dall'host in secondi
    duration_seconds: float = 0.0


@dataclass
class ExecutionResult:
    """Risultato complessivo strutturato restituito da execute_code().

    Contiene statistiche sui test, output sicuro privo di codici ANSI e diagnostica.
    In Codely non arriva alla UI così com'è: Sandbox._traduci (sandbox.py) lo converte
    nel TypedDict RunResult del progetto.
    """

    # Stato complessivo categorizzato
    status: ExecutionStatus

    # Indicatore booleano di successo: True SOLO se lo stato è SUCCESS e tutti i test sono superati
    success: bool

    # Conteggi aggregati per feedback rapido
    total_tests: int = 0
    passed_tests: int = 0
    failed_tests: int = 0

    # Dettaglio per ciascun caso di test eseguito
    test_results: List[TestCaseResult] = field(default_factory=list)

    # Durata complessiva misurata dall'host (comprensiva di avvio worker e test)
    duration_seconds: float = 0.0

    # Stdout complessivo limitato e sanitizzato (senza sequenze ANSI o caratteri di controllo)
    stdout: str = ""

    # Stderr complessivo limitato e sanitizzato
    stderr: str = ""

    # Messaggio di errore generale ad alto livello per l'utente
    error_message: Optional[str] = None

    # Flag rapido: True se l'esecuzione è stata interrotta dal timeout watchdog
    timed_out: bool = False

    # Flag rapido: True se è stato superato un limite di risorse (fuel, memoria, output)
    resource_exhausted: bool = False

    # Identificativo casuale univoco della richiesta (privo di dati personali)
    request_id: str = ""

    # Metadati diagnostici sicuri per il debugging (versione backend, fuel consumato, ecc.).
    # Per SYNTAX_ERROR contiene {"details": {"lineno": ..., "offset": ..., "text": ...}},
    # da cui l'adattatore ricava la riga dell'errore.
    diagnostics: Dict[str, Any] = field(default_factory=dict)
