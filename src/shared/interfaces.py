"""Interfacce di Codely: una per ogni modulo di backend.
 
Come si implementa un'interfaccia
---------------------------------
Ogni modulo crea una classe che eredita dalla sua interfaccia e ne scrive TUTTI
i metodi (se ne manca uno, Python non permette di creare l'oggetto):
 
    # src/modules/sandbox/sandbox.py
    from src.shared.interfaces import ISandbox
 
    class Sandbox(ISandbox):
        def check(self, code, language, required): ...
        def run(self, code, language, function_name, args): ...
 
Nessun modulo importa le classi vere di un altro: riceve ciò che gli serve nel
costruttore (vedi src/main.py). Finché un modulo non è pronto si usa il suo
Fake (src/shared/fakes.py), che ha gli stessi metodi.
 
Come la UI chiama il backend
----------------------------
La UI chiama questi metodi direttamente da JavaScript tramite pywebview:
 
    const moduli = await window.pywebview.api.lessons.get_modules("python", profilo.completed);
 
Ogni chiamata JS restituisce una Promise; i parametri si passano nello stesso
ordine della firma Python.
 
Regole che valgono per TUTTI i moduli, proprio perché la UI li chiama direttamente
-----------------------------------------------------------------------------------
1. Parametri e valori restituiti solo di tipo JSON: str, int, float, bool, None,
   list, dict e i TypedDict di models.py (che sono dizionari).
2. Gli attributi interni iniziano con "_" (es. self._sandbox, self._db):
   pywebview espone a JS tutto ciò che è pubblico, anche gli oggetti annidati.
3. pywebview esegue ogni chiamata in un thread diverso: per SQLite aprite la
   connessione dentro ogni metodo (o usate check_same_thread=False con un Lock).
4. Un'eccezione in Python diventa una Promise rifiutata in JS (la UI usa try/catch).
 
Schema delle dipendenze
-----------------------
    UI (JS) -> lessons -------> sandbox
            -> gamification
            -> ai ------------> AnythingLLM (Cloudflare Tunnel)
 
Tutte le prove pratiche le genera il modulo AI; lessons le conserva e le corregge.
"""
 
from __future__ import annotations
 
from abc import ABC, abstractmethod
from typing import Any, Optional
 
from .models import (
    Activity, Challenge, ChallengeResult, Lesson, Module, Question, QuizResult, Reward, RunResult,
    SafetyReport, UserProfile,
)
 
 
# =============================================================================
# SANDBOX - src/modules/sandbox
# =============================================================================
 
class ISandbox(ABC):
    """src/modules/sandbox - sicurezza del codice utente (analisi AST + WebAssembly).
    Non sa nulla di test o esercizi: controlla il codice e lo esegue isolato.
 
    Usata solo da lessons (non è visibile dalla UI). Ordine di utilizzo:
    prima check(); se safe è True, run() una volta per ogni TestCase.
    """
 
    @abstractmethod
    def check(self, code: str, language: str, required: list[str]) -> SafetyReport:
        """Analisi AST: rifiuta rete, file, sistema operativo e segnala i costrutti
        obbligatori mancanti (es. "for").
 
        Il codice NON viene eseguito.
 
        Args:
            code: codice scritto dall'utente.
            language: linguaggio del codice, es. "python".
            required: costrutti che devono comparire (Challenge["required"]), es. ["for", "def"].
 
        Returns:
            SafetyReport con safe=False e un messaggio per ogni problema trovato
            (import vietati, chiamate pericolose, costrutti mancanti, errori di sintassi).
        """
 
    @abstractmethod
    def run(self, code: str, language: str, function_name: str, args: list[Any]) -> RunResult:
        """Esegue function_name(*args) dentro WebAssembly (limiti di 5 s e 128 MB).
        Non solleva eccezioni: gli errori del codice utente finiscono in RunResult.
 
        Args:
            code: codice dell'utente, già approvato da check().
            language: linguaggio del codice, es. "python".
            function_name: nome della funzione da chiamare (Challenge["function_name"]).
            args: argomenti della chiamata (TestCase["args"]).
 
        Returns:
            RunResult con il valore restituito e lo stdout, oppure ok=False con
            il messaggio e la riga dell'errore (anche per timeout e memoria).
        """
 
 
# =============================================================================
# LESSONS (motore educativo) - src/modules/lessons
# =============================================================================
 
class ILessons(ABC):
    """src/modules/lessons - motore educativo: contenuti (JSON), correzione di quiz
    e prove, salvataggio del codice scritto.
 
    Il costruttore riceve la sandbox già creata (la crea src/main.py):
 
        class Lessons(ILessons):
            def __init__(self, sandbox: ISandbox) -> None:
                self._sandbox = sandbox      # poi: self._sandbox.check(...), self._sandbox.run(...)
 
    Così lessons non importa mai src.modules.sandbox e funziona uguale con FakeSandbox.
 
    Da JS: window.pywebview.api.lessons.<metodo>(...)
    """
 
    @abstractmethod
    def get_languages(self) -> list[str]:
        """Linguaggi disponibili, es. ["python"].
 
        Usato dalla UI per la schermata di scelta del linguaggio.
        """
 
    @abstractmethod
    def get_modules(self, language: str, completed: list[str]) -> list[Module]:
        """Moduli del linguaggio in ordine, con status calcolato da completed: un modulo
        è sbloccato se è il primo o se la prova finale del precedente è in completed.
 
        Args:
            language: es. "python".
            completed: UserProfile["completed"] dell'utente corrente.
 
        Returns:
            Moduli ordinati per "order". status vale "completed" se la prova finale
            del modulo è in completed, "unlocked" se il modulo è accessibile,
            altrimenti "locked".
        """
 
    @abstractmethod
    def get_lesson(self, lesson_id: str) -> Lesson:
        """Lezione completa, compreso il quiz.
 
        Attenzione: il quiz contiene correct_index ed explanation; la UI non deve
        mostrarli prima che l'utente risponda.
 
        Raises:
            KeyError: se la lezione non esiste.
        """
 
    @abstractmethod
    def get_seen_topics(self, language: str, completed: list[str]) -> list[str]:
        """Argomenti visti dall'utente: unione dei topics delle lezioni in completed, senza doppioni.
 
        Args:
            language: considera solo le lezioni di questo linguaggio.
            completed: UserProfile["completed"] dell'utente corrente.
 
        Returns:
            Lista di argomenti, usata come seen_topics in ai.generate_daily_challenge.
        """
 
    @abstractmethod
    def get_challenge(self, challenge_id: str) -> Optional[Challenge]:
        """Prova già salvata (finale di modulo o giornaliera), o None se non è
        ancora stata generata: in quel caso la UI la chiede all'AI e la passa a add_challenge.
 
        Contiene anche i test privati: la UI deve mostrare solo quelli con is_public=True.
        """
 
    @abstractmethod
    def add_challenge(self, challenge: Challenge) -> None:
        """Salva su file una prova generata dall'AI, così resta uguale tra un avvio e l'altro
        e si corregge con check_challenge come tutte le altre.
 
        Se esiste già una prova con lo stesso id viene sostituita.
 
        Raises:
            ValueError: se il dizionario non ha la struttura di Challenge.
        """
 
    @abstractmethod
    def check_quiz(self, lesson_id: str, answers: list[int]) -> QuizResult:
        """answers[i] = indice scelto per la domanda i. Superato con almeno il 75%.
 
        Non assegna XP: se passed è True è la UI a chiamare gamification.complete.
 
        Raises:
            KeyError: se la lezione non esiste.
        """
 
    @abstractmethod
    def check_challenge(self, challenge_id: str, code: str) -> ChallengeResult:
        """Chiede alla sandbox check() e poi run() per ogni test e confronta i risultati.
        Superata solo se passano tutti i test.
 
        Se check() rifiuta il codice, restituisce passed=False con error valorizzato
        e nessun test eseguito. Per i test privati args/expected/actual sono None.
        Non assegna XP: lo fa la UI con gamification.complete o record_failure.
 
        Raises:
            KeyError: se la prova non è stata salvata con add_challenge.
        """
 
    @abstractmethod
    def save_code(self, username: str, challenge_id: str, code: str) -> None:
        """Salva il codice della prova (la UI lo chiama ogni 10 s): serve in caso di crash.
 
        Sovrascrive il salvataggio precedente della stessa coppia (username, challenge_id).
        """
 
    @abstractmethod
    def load_code(self, username: str, challenge_id: str) -> Optional[str]:
        """Ultimo codice salvato, o None.
 
        La UI lo usa all'apertura di una prova; se è None mostra Challenge["starter_code"].
        """
    
    @abstractmethod
    def delete_codes(self, username: str) -> None:
        """Cancella il codice salvato dell'utente (la UI lo chiama quando elimina il profilo)."""
 
 
# =============================================================================
# GAMIFICATION - src/modules/persistent_data
# =============================================================================
 
class IGamification(ABC):
    """src/modules/persistent_data - utenti locali (SQLite), XP, livelli, streak.
 
    Tutto è salvato in locale; ogni utente è identificato dallo username.
    Da JS: window.pywebview.api.gamification.<metodo>(...)
    """
 
    @abstractmethod
    def list_users(self) -> list[str]:
        """Username di tutti gli utenti locali, per la schermata di scelta profilo."""
 
    @abstractmethod
    def create_user(self, username: str) -> UserProfile:
        """Solleva ValueError se lo username esiste già.
 
        Returns:
            Il nuovo profilo: xp=0, level=1, streak=0, completed=[].
        """
 
    @abstractmethod
    def login(self, username: str) -> UserProfile:
        """Carica il profilo e azzera la streak se ieri non ha completato nulla.
 
        Da chiamare una volta all'apertura dell'app, dopo la scelta del profilo.
 
        Raises:
            KeyError: se l'utente non esiste.
        """
 
    @abstractmethod
    def get_profile(self, username: str) -> UserProfile:
        """Profilo aggiornato (XP, livello, streak, completati), senza modificarlo.
 
        Raises:
            KeyError: se l'utente non esiste.
        """
 
    @abstractmethod
    def complete(self, username: str, item_id: str, xp: int, topics: list[str]) -> Reward:
        """Segna come superata una lezione o una prova. XP solo la prima volta,
        aggiorna streak e livello (calcolato con level_for_xp).
 
        Args:
            username: utente corrente.
            item_id: id della Lesson o della Challenge superata.
            xp: XP da assegnare (Lesson["xp"] o Challenge["xp"]).
            topics: argomenti dell'elemento, per le statistiche sugli argomenti.
 
        Returns:
            Reward con xp_gained=0 se item_id era già in completed.
        """
 
    @abstractmethod
    def record_failure(self, username: str, item_id: str, topics: list[str]) -> None:
        """Registra un tentativo fallito: serve a capire gli argomenti deboli.
 
        Args:
            username: utente corrente.
            item_id: id della Challenge (o Lesson) non superata.
            topics: argomenti dell'elemento: a ognuno si aggiunge un errore.
        """
 
    @abstractmethod
    def get_weak_topics(self, username: str, n: int = 3) -> list[str]:
        """Gli n argomenti con più errori.
 
        Returns:
            Al massimo n argomenti, dal più debole; lista vuota se non ci sono errori.
            Usata come weak_topics in ai.generate_daily_challenge.
        """
 
    @abstractmethod
    def level_for_xp(self, xp: int) -> int:
        """Livello in funzione dell'esperienza, es. int((xp / 100) ** 0.5) + 1.
 
        Deve essere crescente e restituire 1 per xp=0.
        """
        
    @abstractmethod
    def get_activity(self, username: str, year: int, month: int) -> Activity:
        """Giorni del mese in cui l'utente ha superato almeno una lezione o prova."""
        
    @abstractmethod
    def delete_user(self, username: str) -> None:
        """Cancella l'utente e tutti i suoi dati. Solleva KeyError se l'utente non esiste."""

    @abstractmethod
    def save_quiz_score(self, username: str, lesson_id: str, correct: int, total: int) -> None:
        """Salva il punteggio del quiz di una lezione, solo se è migliore di quello già salvato."""

    @abstractmethod
    def get_quiz_scores(self, username: str) -> dict[str, dict[str, int]]:
        """Punteggio migliore di ogni lezione provata, es. {"py-01-l1": {"correct": 4, "total": 5}}."""

    @abstractmethod
    def xp_for_next_level(self, level: int) -> int:
        """XP necessari per passare da level a level + 1.""" 

 
# =============================================================================
# AI ENGINE - src/modules/AI_engine
# =============================================================================
 
class IAIEngine(ABC):
    """src/modules/AI_engine - generazione prove e feedback tramite AnythingLLM.
    Indirizzo del tunnel e API key si leggono da variabili d'ambiente o da un file
    di configurazione locale, mai scritti nel codice o su git.
 
    Le richieste all'AI non devono contenere lo username o altri dati personali.
    Da JS: window.pywebview.api.ai.<metodo>(...)
    """
 
    @abstractmethod
    def is_available(self) -> bool:
        """True se il server AnythingLLM risponde (la UI può nascondere i pulsanti AI).
 
        Deve rispondere in fretta (pochi secondi) e non sollevare eccezioni.
        """
 
    @abstractmethod
    def generate_module_challenge(self, module: Module, level: int) -> Challenge:
        """Prova finale del modulo, basata su module["topics"].
        L'id deve essere module["final_challenge_id"], con is_daily=False.
        Solleva RuntimeError se l'AI non risponde o la risposta non è valida.
 
        Args:
            module: il Module così come restituito da lessons.get_modules.
            level: UserProfile["level"], per calibrare la difficoltà.
 
        Returns:
            Challenge completa e valida (tutti i campi, almeno un test pubblico),
            pronta per lessons.add_challenge.
        """
 
    @abstractmethod
    def generate_daily_challenge(self, language: str, seen_topics: list[str],
                                 weak_topics: list[str], level: int) -> Challenge:
        """Prova giornaliera su tutti gli argomenti visti dall'utente (seen_topics), dando
        più peso a quelli in cui è debole (weak_topics). is_daily=True, id "daily-AAAA-MM-GG".
        Solleva RuntimeError se l'AI non risponde o la risposta non è valida.
 
        Args:
            language: linguaggio della prova, es. "python".
            seen_topics: da lessons.get_seen_topics.
            weak_topics: da gamification.get_weak_topics.
            level: UserProfile["level"], per calibrare la difficoltà.
 
        Returns:
            Challenge completa e valida, pronta per lessons.add_challenge.
        """
 
    @abstractmethod
    def challenge_feedback(self, challenge: Challenge, code: str, result: ChallengeResult) -> str:
        """Spiega l'errore senza dare la soluzione. Se l'AI non risponde (6 s)
        restituisce challenge["hint"].
 
        Args:
            challenge: la prova svolta.
            code: codice inviato dall'utente.
            result: esito di lessons.check_challenge su quel codice.
 
        Returns:
            Un unico suggerimento in testo semplice. Non solleva eccezioni.
        """
 
    @abstractmethod
    def quiz_feedback(self, question: Question, chosen_index: int) -> str:
        """Spiega perché la risposta è sbagliata. Se l'AI non risponde
        restituisce question["explanation"].
 
        Args:
            question: la domanda del quiz.
            chosen_index: indice della risposta scelta dall'utente.
 
        Returns:
            Spiegazione in testo semplice. Non solleva eccezioni.
        """
 