"""Dati condivisi tra i moduli di Codely.
 
Cosa sono
---------
Ogni classe qui è un ``TypedDict``, cioè un normale dizionario Python di cui
sono documentati i campi e i loro tipi. Si usano dizionari, e non dataclass,
perché la UI chiama il backend tramite pywebview, che converte i valori con
``json.dumps``. I dizionari passano da Python a JS (e viceversa) senza
conversioni; le dataclass farebbero fallire la chiamata.
 
Come si usano
-------------
    lesson = Lesson(id="py-01-l1", module_id="py-01", title="Variabili", ...)
    lesson["title"]                 # lettura in Python
    lesson.title                    // lettura in JavaScript
 
Regole
------
- Vanno SEMPRE valorizzati tutti i campi (se un valore manca si usa None,
  una lista vuota o una stringa vuota, come indicato nel campo).
- Dentro ai campi solo tipi JSON: str, int, float, bool, None, list, dict.
- Chi riceve un dizionario da JS non deve fidarsi ciecamente: se un campo
  obbligatorio manca, sollevare un'eccezione chiara (es. KeyError/ValueError).
 
Chi li produce
--------------
    Question, Lesson, Module            -> lessons (dai file JSON dei contenuti)
    Challenge, TestCase                 -> AI_engine (generate_*_challenge)
    QuizResult, TestResult,
    ChallengeResult                     -> lessons (check_quiz, check_challenge)
    SafetyReport, RunResult             -> sandbox (check, run)
    UserProfile, Reward                 -> persistent_data (gamification)
"""
 
from __future__ import annotations
 
from typing import Any, Optional, TypedDict
 
 
# =============================================================================
# Motore educativo (lessons)
# La struttura di Challenge/TestCase è anche quella che il modulo AI deve
# rispettare quando genera una prova.
# =============================================================================
 
class Question(TypedDict):
    """Domanda a risposta multipla di un quiz.
 
    Esempio::
 
        Question(text="Cosa stampa print(2 + 3)?", options=["23", "5", "Errore"],
                 correct_index=1, explanation="La somma di due int è un int.")
    """
    text: str                       # testo della domanda
    options: list[str]              # risposte possibili, mostrate nell'ordine della lista
    correct_index: int              # indice (da 0) della risposta giusta in options
    explanation: str                # spiegazione mostrata dopo la risposta; fallback di ai.quiz_feedback
 
 
class Lesson(TypedDict):
    """Lezione teorica di un modulo, seguita dal suo quiz.
 
    La lezione è "superata" quando il quiz è superato: a quel punto la UI chiama
    gamification.complete(username, lesson["id"], lesson["xp"], lesson["topics"])
    e i suoi topics diventano argomenti "visti" (vedi ILessons.get_seen_topics).
    """
    id: str                         # univoco in tutto il corso, es. "py-01-l1"
    module_id: str                  # id del Module a cui appartiene
    title: str                      # titolo mostrato nella UI
    content: str                    # testo della lezione (markdown/HTML)
    topics: list[str]               # argomenti trattati, es. ["cicli"]: diventano "visti" quando la lezione è superata
    quiz: list[Question]            # domande del quiz finale della lezione (può essere vuota)
    xp: int                         # XP assegnati al primo superamento
 
 
class TestCase(TypedDict):
    """Caso di test di una prova: la funzione dell'utente viene chiamata come
    ``function_name(*args)`` e il risultato confrontato con ``expected``.
 
    Esempio: per ``somma(numeri)`` con input [1, 2, 3] ->
    ``TestCase(args=[[1, 2, 3]], expected=6, is_public=True)``
    (args è la LISTA degli argomenti, quindi una lista dentro una lista).
    """
    args: list[Any]                 # argomenti passati alla funzione dell'utente
    expected: Any                   # valore di ritorno atteso (tipo JSON)
    is_public: bool                 # i test privati non si mostrano all'utente
 
 
class Challenge(TypedDict):
    """Prova pratica stile LeetCode, generata SEMPRE dal modulo AI:
    finale di modulo (id = module["final_challenge_id"]) o giornaliera (is_daily=True).
 
    Ciclo di vita: AI la genera -> lessons.add_challenge la salva ->
    la UI la mostra -> lessons.check_challenge la corregge.
    """
    id: str                         # finale: module["final_challenge_id"]; giornaliera: "daily-AAAA-MM-GG"
    language: str                   # es. "python"
    title: str                      # titolo breve mostrato nella UI
    statement: str                  # testo dell'esercizio
    function_name: str              # funzione che l'utente deve scrivere
    tests: list[TestCase]           # almeno un test pubblico; gli altri possono essere privati
    starter_code: str               # codice iniziale nell'editor, es. "def somma(numeri):\n    pass\n"
    required: list[str]             # costrutti obbligatori, es. ["for", "def"]
    topics: list[str]               # es. ["cicli", "liste"]
    hint: str                       # indizio di riserva se l'AI non risponde
    xp: int                         # XP assegnati al primo superamento
    is_daily: bool                  # True per la prova giornaliera, False per la finale di modulo
 
 
class Module(TypedDict):
    """Modulo didattico: una serie di lezioni che termina con una prova finale.
 
    ``status`` non è salvato nei file JSON: lo calcola lessons.get_modules in
    base alla lista ``completed`` dell'utente.
    """
    id: str                         # es. "py-01"
    language: str                   # linguaggio del modulo, es. "python"
    title: str                      # titolo mostrato nella roadmap
    order: int                      # posizione nella roadmap (1 = primo)
    lesson_ids: list[str]           # id delle Lesson, nell'ordine in cui vanno svolte
    final_challenge_id: str         # id fisso della prova finale (la genera l'AI la prima volta)
    topics: list[str]               # argomenti del modulo, usati dall'AI per la prova finale
    status: str                     # "locked" | "unlocked" | "completed"
 
 
class QuizResult(TypedDict):
    """Esito di lessons.check_quiz."""
    correct: int                    # numero di risposte giuste
    total: int                      # numero di domande
    passed: bool                    # almeno il 75% di risposte giuste
    explanations: list[str]         # explanation di ogni domanda, nello stesso ordine del quiz
 
 
class TestResult(TypedDict):
    """Esito di un singolo TestCase dentro un ChallengeResult."""
    passed: bool                    # True se il valore ottenuto è uguale a quello atteso
    is_public: bool                 # copiato dal TestCase
    args: Optional[list[Any]]       # args/expected/actual solo per i test pubblici, altrimenti None
    expected: Any                   # valore atteso (None se test privato)
    actual: Any                     # valore ottenuto (None se test privato o in caso di errore)
    error: Optional[str]            # errore durante questo test (es. "ZeroDivisionError: ..."), altrimenti None
 
 
class ChallengeResult(TypedDict):
    """Esito di lessons.check_challenge. Viene passato anche ad ai.challenge_feedback."""
    passed: bool                    # True solo se tutti i test sono superati
    tests: list[TestResult]         # un risultato per ogni test (vuota se il codice è stato rifiutato)
    error: Optional[str]            # codice rifiutato dalla sandbox o errore bloccante
    error_line: Optional[int]       # riga dell'errore bloccante, se nota
 
 
# =============================================================================
# Sandbox
# =============================================================================
 
class SafetyReport(TypedDict):
    """Esito di sandbox.check (analisi AST, senza eseguire il codice)."""
    safe: bool                      # True se il codice si può eseguire
    problems: list[str]             # es. "riga 1: import di 'os' non consentito"; vuota se safe
 
 
class RunResult(TypedDict):
    """Esito di sandbox.run (una singola chiamata alla funzione dell'utente)."""
    ok: bool                        # False se errore, timeout (5 s) o memoria (128 MB)
    value: Any                      # valore restituito dalla funzione
    stdout: str                     # tutto ciò che il codice ha stampato con print
    error: Optional[str]            # es. "NameError: name 'x' is not defined", "Timeout"; None se ok
    error_line: Optional[int]       # riga del codice utente in cui è avvenuto l'errore, se nota
 
 
# =============================================================================
# Gamification (persistent_data)
# =============================================================================
 
class UserProfile(TypedDict):
    """Profilo locale di un utente, salvato in SQLite."""
    username: str                   # univoco, scelto alla creazione
    xp: int                         # esperienza totale
    level: int                      # sempre uguale a level_for_xp(xp)
    streak: int                     # giorni consecutivi con almeno un'attività superata
    completed: list[str]            # id di lezioni e prove superate
 
 
class Reward(TypedDict):
    """Esito di gamification.complete, usato dalla UI per animazioni e notifiche."""
    xp_gained: int                  # 0 se l'elemento era già stato superato
    level_up: bool                  # True se con questi XP l'utente è salito di livello
    profile: UserProfile            # profilo aggiornato dopo l'assegnazione
 
class Activity(TypedDict):
    """Giorni attivi di un mese, per il calendario della serie."""
    active_days: list[str]          # "AAAA-MM-GG", in ordine