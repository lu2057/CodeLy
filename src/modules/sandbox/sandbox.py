"""Adattatore tra il motore sandbox (``engine/``) e l'interfaccia del progetto (``ISandbox``).

Il problema che risolve
-----------------------
Il motore e il progetto "parlano lingue diverse":

    Progetto (src/shared)                     Motore (engine/)
    ---------------------------------------   ------------------------------------------
    check(code, language, required)           validate_source_policy(...) -> si ferma al
      -> SafetyReport {safe, problems}          primo problema, non conosce "required"
    run(code, language, function_name, args)  execute_code(ExerciseSpec) -> ExecutionResult
      -> RunResult {ok, value, stdout,          (dataclass con status, test_results, ...)
                    error, error_line}
    Solo tipi JSON / TypedDict (pywebview)    dataclass ed Enum

Questa classe traduce le chiamate del progetto in chiamate al motore e i risultati
del motore nei TypedDict del progetto. È il classico pattern "Adapter".

Le due difese della sandbox
---------------------------
1. ANALISI AST (``ast_checker.py``): blocca subito il codice proibito facilmente
   riconoscibile (import os, open(), eval(), __class__, ...) e quello che non usa
   le parole chiave obbligatorie. È veloce (millisecondi) e NON esegue il codice.
2. WEBASSEMBLY (motore ``engine/``): esegue il codice dentro CPython compilato
   per WebAssembly, con memoria, istruzioni e tempo limitati. Anche se un codice
   dannoso sfugge all'AST, lì dentro non può toccare file, rete o processi dell'host.

``check()`` usa solo la difesa 1. ``run()`` le usa ENTRAMBE: ripete i controlli di
sicurezza AST prima di eseguire, così il codice proibito non parte mai, anche se
chi chiama ``run()`` si è dimenticato di chiamare prima ``check()``.

Come la usa il resto del progetto
---------------------------------
In ``src/main.py`` (vedi ARCHITETTURA.md):

    from src.modules.sandbox.sandbox import Sandbox
    self._sandbox = Sandbox()                  # al posto di FakeSandbox()
    self.lessons = Lessons(self._sandbox)      # lessons chiama check() e poi run()
"""

from __future__ import annotations

import logging
import sys
import threading
from typing import Any, Optional

from src.shared.interfaces import ISandbox
from src.shared.models import RunResult, SafetyReport

from . import ast_checker

# Il motore è il sotto-pacchetto engine/ di questo modulo: si importa con un import
# relativo ("from .engine..."), quindi funziona ovunque venga copiata la cartella,
# senza installare nulla con pip (a parte la libreria wasmtime) e senza toccare sys.path.
#   execute_code     esegue un ExerciseSpec nel worker WebAssembly e restituisce un ExecutionResult
#   ExecutionLimits  limiti di risorse (tempo, memoria, fuel, output, ...)
#   PolicyConfig     configurazione della policy AST interna del motore
#   ExerciseSpec, TestCase, ExecutionResult, ExecutionStatus: modelli del motore (dataclass),
#                    usati SOLO qui dentro e mai restituiti alla UI (pywebview vuole tipi JSON)
from .engine.api import execute_code
from .engine.limits import ExecutionLimits
from .engine.models import ExecutionResult, ExecutionStatus, ExerciseSpec, TestCase
from .engine.policy import PolicyConfig

# Logger del modulo: i messaggi finiscono nel log dell'applicazione, non allo studente.
_log = logging.getLogger("codely.adattatore_sandbox")

# =============================================================================
# Configurazione
# =============================================================================

# Linguaggi supportati. Il motore esegue solo Python (CPython compilato per WebAssembly).
LINGUAGGI_SUPPORTATI: frozenset[str] = frozenset({"python"})

# Memoria massima del codice dello studente: 128 MB (requisito RS-NF-SBX-1.2).
# È la "memoria lineare" WebAssembly: oltre questa soglia l'esecuzione viene fermata.
MEMORIA_MAX_BYTE: int = 128 * 1024 * 1024

# Tempo massimo di ogni esecuzione, in secondi (requisito RS-NF-SBX-1.1: 5 s).
# Il cronometro del motore (watchdog) misura il tempo REALE di tutta la richiesta,
# che comprende anche l'avvio dell'interprete Python dentro WebAssembly (circa
# mezzo secondo) e, se il pool è vuoto, l'avvio del processo worker.
# Per lasciare 5 s pieni al codice dello studente aggiungiamo 1 s di margine
# (misurato: con il motore già avviato una run() completa dura circa 0,1 s).
TEMPO_STUDENTE_SECONDI: float = 5.0
MARGINE_AVVIO_SECONDI: float = 1.0
TIMEOUT_SECONDI: float = TEMPO_STUDENTE_SECONDI + MARGINE_AVVIO_SECONDI

# Budget di istruzioni WebAssembly ("fuel") per ogni esecuzione.
# Il motore conta le istruzioni eseguite e ferma il codice quando il budget finisce.
# A differenza del tempo, il conteggio è DETERMINISTICO: lo stesso codice consuma
# lo stesso fuel su ogni computer e sistema operativo (requisito RS-NF-SBX-1.5).
# Il default del motore (2 miliardi) fermava un ciclo infinito dopo circa 0,5 s,
# lasciando al codice molto meno dei 5 s richiesti. Misure fatte durante lo sviluppo:
#   - avvio dell'interprete Python in WebAssembly: circa 0,27 miliardi di istruzioni;
#   - velocità: dipende dal computer. Misurata con test/misura_tempi.py:
#     circa 7 miliardi di istruzioni al secondo in un ambiente cloud e circa
#     9,5 miliardi al secondo su un PC desktop recente.
# Con il valore precedente (30 miliardi) sul PC più veloce un ciclo infinito
# veniva fermato dopo circa 3,3 s: meno dei 5 s promessi allo studente.
# Con 50 miliardi:
#   - sui PC veloci il budget finisce dopo circa 5-5,5 s (sotto il timeout di 6 s);
#   - sui PC più lenti finisce prima il tempo e interviene TIMEOUT_SECONDI.
# In entrambi i casi lo studente ha almeno circa 5 s e riceve lo stesso messaggio "Timeout".
ISTRUZIONI_MAX: int = 50_000_000_000

# Tempo concesso al preriscaldamento (vedi Sandbox._preriscalda). La primissima
# esecuzione su un computer compila python.wasm (circa 3 s) e salva la cache
# python.cwasm: serve più tempo di una normale esecuzione.
TIMEOUT_PRERISCALDAMENTO_SECONDI: float = 30.0

# Messaggi di errore restituiti in RunResult["error"]. Iniziano con il nome
# "tecnico" dell'errore (come "Timeout" nell'esempio di models.py), seguito da
# una spiegazione per lo studente.
MSG_TIMEOUT = f"Timeout: il codice ha superato il limite di {TEMPO_STUDENTE_SECONDI:g} secondi (forse un ciclo infinito?)"
MSG_MEMORIA = f"MemoryError: il codice ha superato il limite di {MEMORIA_MAX_BYTE // (1024 * 1024)} MB di memoria"
MSG_OUTPUT = "OutputLimitExceeded: il codice ha stampato troppo testo"


class Sandbox(ISandbox):
    """Implementazione reale di ``ISandbox``: analisi AST + esecuzione in WebAssembly.

    Regole del progetto rispettate (vedi interfaces.py):
    - parametri e valori restituiti sono solo tipi JSON e TypedDict (SafetyReport, RunResult);
    - tutti gli attributi interni iniziano con "_" (pywebview non li espone a JS);
    - è thread-safe: pywebview può chiamare i metodi da thread diversi. L'adattatore
      non ha stato modificabile e il motore protegge le sue parti condivise
      (pool di worker, semaforo) con dei lock.
    """

    def __init__(self, preriscalda: bool = True) -> None:
        """Prepara i limiti e, se richiesto, avvia il preriscaldamento del motore.

        Args:
            preriscalda: se True (default) esegue in background un programma vuoto
                per preparare il motore (vedi ``_preriscalda``). Nei test si può
                mettere False per non avviare processi.
        """
        # Limiti applicati a ogni run(). ExecutionLimits è immutabile (frozen) e
        # controlla da solo che i valori siano sensati, sollevando un errore se no.
        # Gli altri limiti (dimensione output, numero di test, ...) restano quelli di default del motore.
        self._limiti = ExecutionLimits(
            wall_timeout_seconds=TIMEOUT_SECONDI,
            max_guest_memory_bytes=MEMORIA_MAX_BYTE,
            fuel_limit=ISTRUZIONI_MAX,
        )

        # Policy AST del motore, usata dentro execute_code(). È la policy di default:
        # stessi moduli ammessi di ast_checker; ast_checker però vieta più built-in e
        # anche gli attributi dunder, quindi è più severo (vedi engine/policy.py).
        # Lasciamo attivo require_function_definition: se la funzione richiesta
        # non è definita il motore lo dice subito, senza avviare WebAssembly.
        self._policy = PolicyConfig()

        if preriscalda:
            # daemon=True: il thread non impedisce la chiusura dell'applicazione.
            threading.Thread(target=self._preriscalda, name="codely-sandbox-warmup", daemon=True).start()

    # =========================================================================
    # check(): solo analisi statica, il codice NON viene eseguito
    # =========================================================================

    def check(self, code: str, language: str, required: list[str]) -> SafetyReport:
        """Analisi AST del codice (vedi ``ISandbox.check``).

        Restituisce ``safe=False`` con un messaggio per ogni problema: errori di
        sintassi, import vietati, chiamate pericolose, parole chiave obbligatorie mancanti.
        """
        # Linguaggio non supportato: non sappiamo analizzarlo, quindi non è sicuro.
        if not self._linguaggio_supportato(language):
            return SafetyReport(safe=False, problems=[self._msg_linguaggio(language)])

        # required arriva da Challenge["required"]: se manca (None) equivale a lista vuota.
        problemi = ast_checker.analizza_codice(code, required or [])

        # SafetyReport è un TypedDict, cioè un normale dizionario: va bene per pywebview.
        return SafetyReport(safe=not problemi, problems=[p.testo() for p in problemi])

    # =========================================================================
    # run(): controllo AST di sicurezza + esecuzione in WebAssembly
    # =========================================================================

    def run(self, code: str, language: str, function_name: str, args: list[Any]) -> RunResult:
        """Esegue ``function_name(*args)`` dentro WebAssembly (vedi ``ISandbox.run``).

        Non solleva MAI eccezioni (lo chiede l'interfaccia): qualunque errore,
        anche interno, viene restituito come ``RunResult`` con ``ok=False``.
        """
        try:
            return self._run(code, language, function_name, args)
        except Exception as errore:  # rete di sicurezza: nessuna eccezione deve uscire
            _log.exception("Errore inatteso nella sandbox")
            return self._errore(f"Errore interno della sandbox: {errore}")

    def _run(self, code: str, language: str, function_name: str, args: list[Any]) -> RunResult:
        """Corpo vero di run(), separato così che run() possa intercettare ogni eccezione."""
        # --- 1. Controllo dei parametri ----------------------------------------
        if not self._linguaggio_supportato(language):
            return self._errore(self._msg_linguaggio(language))
        if not isinstance(function_name, str) or not function_name.isidentifier():
            return self._errore(f"Nome di funzione non valido: {function_name!r}")
        if not isinstance(args, list):
            # args è la LISTA degli argomenti (TestCase["args"]); da JS può arrivare di tutto.
            return self._errore("Gli argomenti del test devono essere una lista")

        # --- 2. Prima difesa: analisi AST di sicurezza ---------------------------
        # Si passa required=None: le parole chiave obbligatorie sono già state
        # controllate da check(); qui interessa solo non eseguire codice proibito.
        problemi = ast_checker.analizza_codice(code, None)
        if problemi:
            primo = problemi[0]
            return self._errore(primo.testo(), riga=primo.riga)

        # --- 3. Seconda difesa: esecuzione nel motore WebAssembly ----------------
        # Il motore è pensato per correggere esercizi con più test e confrontare il
        # risultato con "expected". L'interfaccia del progetto invece vuole UNA sola
        # chiamata e il valore restituito (il confronto lo fa lessons).
        # Quindi creiamo un esercizio con un solo test e expected=None: il valore
        # "actual" calcolato dal motore è proprio ciò che serve a noi.
        esercizio = ExerciseSpec(
            source_code=code,
            function_name=function_name,
            test_cases=[TestCase(args=list(args), expected=None)],
        )
        risultato = execute_code(esercizio, limits=self._limiti, policy=self._policy)

        # --- 4. Traduzione del risultato del motore in RunResult -----------------
        return self._traduci(risultato)

    # =========================================================================
    # Traduzione ExecutionResult (motore) -> RunResult (progetto)
    # =========================================================================

    def _traduci(self, risultato: ExecutionResult) -> RunResult:
        """Converte il risultato del motore nel formato dell'interfaccia.

        ``risultato.status`` dice COME è andata l'esecuzione; ``risultato.test_results[0]``
        contiene i dettagli dell'unico test (valore, stdout, errore, riga).
        """
        stato = risultato.status
        # Dettaglio dell'unico test, se il motore è arrivato a eseguirlo.
        test = risultato.test_results[0] if risultato.test_results else None
        # Stdout: quello del test se c'è, altrimenti quello complessivo.
        stdout = test.stdout if test is not None else risultato.stdout

        # SUCCESS / TEST_FAILURE: la funzione è terminata normalmente.
        # TEST_FAILURE vuol dire solo che il valore è diverso da expected=None,
        # cosa che per noi non conta: il confronto vero lo fa lessons.
        if stato in (ExecutionStatus.SUCCESS, ExecutionStatus.TEST_FAILURE) and test is not None:
            if test.error_message:
                # Caso raro: il test non è stato eseguito, per esempio perché il worker
                # ha risposto con un errore fatale (vedi supervisor.py, "Test ignorato").
                return self._errore(test.error_message, stdout=stdout)
            # test.actual è già un tipo JSON: il valore è passato da json.dumps dentro
            # WebAssembly (una tupla restituita dallo studente arriva come lista).
            return RunResult(ok=True, value=test.actual, stdout=stdout, error=None, error_line=None)

        # Eccezione sollevata dal codice dello studente (ZeroDivisionError, IndexError, ...).
        # Il messaggio del motore ha già la forma "TipoErrore: messaggio".
        if stato == ExecutionStatus.RUNTIME_ERROR:
            messaggio = (test.error_message if test else None) or risultato.error_message or "Errore di esecuzione"
            # getattr: se il motore non avesse la modifica "riga errore", error_line non
            # esisterebbe e otterremmo None invece di un errore.
            riga = getattr(test, "error_line", None) if test else None
            return self._errore(messaggio, riga=riga, stdout=stdout)

        # Limiti di risorse. FUEL_EXHAUSTED = finito il budget di istruzioni
        # WebAssembly; per lo studente è come un timeout (ciclo troppo lungo o infinito).
        if stato in (ExecutionStatus.TIMEOUT, ExecutionStatus.FUEL_EXHAUSTED):
            return self._errore(MSG_TIMEOUT, stdout=stdout)
        if stato == ExecutionStatus.MEMORY_LIMIT_EXCEEDED:
            return self._errore(MSG_MEMORIA, stdout=stdout)
        if stato == ExecutionStatus.OUTPUT_LIMIT_EXCEEDED:
            return self._errore(MSG_OUTPUT)

        # Errore di sintassi o richiesta non valida (es. funzione non definita):
        # il motore mette la riga in diagnostics["details"]["lineno"] se la conosce.
        if stato == ExecutionStatus.SYNTAX_ERROR:
            dettagli = risultato.diagnostics.get("details") or {}
            riga = dettagli.get("lineno") if isinstance(dettagli, dict) else None
            return self._errore(risultato.error_message or "Errore di sintassi", riga=riga)

        # Codice rifiutato dalla policy AST del motore. Di solito non succede, perché
        # ast_checker è più severo e lo ha già bloccato al passo 2.
        if stato == ExecutionStatus.SECURITY_POLICY_REJECTED:
            return self._errore(risultato.error_message or "Codice non consentito")

        # Tutti gli altri casi sono problemi del motore, non dello studente:
        # RUNTIME_UNAVAILABLE (manca python.wasm), RUNTIME_FAILURE (worker crashato),
        # INVALID_REQUEST, INTERNAL_ERROR. Li registriamo nel log per chi sviluppa.
        _log.error("Sandbox: esecuzione fallita con stato %s: %s", stato.value, risultato.error_message)
        return self._errore(f"Errore della sandbox ({stato.value}): {risultato.error_message or 'sconosciuto'}")

    # =========================================================================
    # Funzioni di supporto
    # =========================================================================

    @staticmethod
    def _errore(messaggio: str, riga: Optional[int] = None, stdout: str = "") -> RunResult:
        """Costruisce un RunResult di errore. Tutti i campi sono sempre valorizzati (regola di models.py)."""
        return RunResult(ok=False, value=None, stdout=stdout or "", error=messaggio, error_line=riga)

    @staticmethod
    def _linguaggio_supportato(language: Any) -> bool:
        """True se il linguaggio è gestito dal motore ("python", senza distinguere maiuscole)."""
        return isinstance(language, str) and language.strip().lower() in LINGUAGGI_SUPPORTATI

    @staticmethod
    def _msg_linguaggio(language: Any) -> str:
        """Messaggio per un linguaggio non supportato."""
        return f"linguaggio {language!r} non supportato (supportati: {', '.join(sorted(LINGUAGGI_SUPPORTATI))})"

    def _preriscalda(self) -> None:
        """Esegue un programma vuoto per "scaldare" il motore. Gira in un thread in background.

        Perché serve:
        - la prima volta in assoluto il motore compila python.wasm (circa 3 s) e salva
          la versione compilata python.cwasm; le volte successive la carica in ~30 ms;
        - il motore tiene un pool di processi worker già avviati: dopo questa
          esecuzione c'è un worker pronto e la prima run() dello studente è più veloce.
        Così il costo dell'avvio lo paga l'apertura dell'app e non il primo "Esegui".
        Se qualcosa va storto non è grave: lo registriamo e la prima run() sarà solo più lenta.
        """
        try:
            limiti_lunghi = ExecutionLimits(
                wall_timeout_seconds=TIMEOUT_PRERISCALDAMENTO_SECONDI,
                max_guest_memory_bytes=MEMORIA_MAX_BYTE,
            )
            esito = execute_code(
                ExerciseSpec(
                    source_code="def preriscalda():\n    return 0\n",
                    function_name="preriscalda",
                    test_cases=[TestCase(args=[], expected=0)],
                ),
                limits=limiti_lunghi,
                policy=self._policy,
            )
            if not esito.success:
                _log.warning("Preriscaldamento della sandbox non riuscito: %s", esito.error_message)
        except Exception:
            _log.exception("Preriscaldamento della sandbox non riuscito")


# =============================================================================
# Avvio come eseguibile (PyInstaller)          
# =============================================================================


def avvia_worker_se_richiesto() -> None:
    """Se l'eseguibile è stato avviato come worker della sandbox, fa il worker e termina.

    Va chiamata come PRIMA istruzione del main dell'app (src/main.py), prima di creare
    finestre o altro:

        from src.modules.sandbox.sandbox import avvia_worker_se_richiesto
        avvia_worker_se_richiesto()

    Perché serve
    ------------
    Il codice dello studente gira in un processo separato, il worker (vedi
    engine/supervisor.py). Da sorgente il supervisore lo avvia con
    ``python -m engine.worker``. Dentro un eseguibile PyInstaller non esiste un "python"
    separato: l'unico programma che si può lanciare è l'eseguibile stesso. Per questo il
    supervisore lo lancia con un argomento speciale, ``codely.exe --sandbox-worker``
    (vedi _comando_worker() in engine/supervisor.py). Questa funzione è l'altra metà del
    meccanismo: si accorge dell'argomento e, invece di aprire l'interfaccia, esegue il
    ciclo del worker (run_worker), che legge le richieste da stdin e scrive le risposte
    su stdout esattamente come quando è avviato con "python -m".

    Cosa fa nei vari casi
    ---------------------
    - avvio da sorgente (``python main.py``): sys.frozen non esiste, non fa nulla;
    - eseguibile avviato dall'utente (doppio clic): non c'è l'argomento, non fa nulla
      e il main prosegue con l'app;
    - eseguibile avviato dal supervisore con ``--sandbox-worker``: esegue il worker e
      chiude il processo con sys.exit(), quindi il resto del main non viene mai eseguito.

    Controllare anche sys.frozen (e non solo l'argomento) evita che, avviando da
    sorgente, qualcuno faccia partire per sbaglio il worker passando quell'argomento.
    """
    # Import dentro la funzione: servono solo nel caso raro in cui facciamo da worker.
    from .engine.supervisor import FLAG_WORKER

    if not getattr(sys, "frozen", False):
        return
    # sys.argv[0] è il percorso dell'eseguibile; l'argomento, se c'è, è sys.argv[1].
    if len(sys.argv) < 2 or sys.argv[1] != FLAG_WORKER:
        return

    from .engine.worker import run_worker

    # run_worker() restituisce il codice di uscita (0 = chiusura normale, 1 = errore);
    # sys.exit lo passa al sistema operativo e soprattutto impedisce al main di continuare.
    sys.exit(run_worker())
