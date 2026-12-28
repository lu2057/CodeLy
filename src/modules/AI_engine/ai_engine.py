"""Motore AI di Codely: genera le prove pratiche e spiega gli errori tramite AnythingLLM.

Requisiti coperti (27_Requisiti-Sistema, area AI):
    RS-F-AI-1.1   un unico indizio su codice, traccia ed errore          -> challenge_feedback
    RS-F-AI-1.2   risposte JSON validate con uno schema rigido            -> _validate_challenge
    RS-F-AI-1.3   suggerimento statico se l'AI non risponde o sbaglia     -> challenge["hint"], question["explanation"]
    RS-F-AI-2.1   prova giornaliera mirata sugli argomenti deboli         -> generate_daily_challenge
    RS-NF-AI-1.1  timeout di 6 s                                          -> _ask
    RS-NF-AI-1.2  nessun dato personale verso l'AI                        -> lo username non arriva mai qui
    RS-NF-AI-1.4  payload sotto i 32 KB                                   -> _ask
    RS-NF-AI-2.1  pattern Adapter per cambiare LLM                        -> AnythingLLM
    RS-NF-AI-2.2  storico delle ultime 10 prove per non ripeterle         -> _History
"""

from __future__ import annotations
import json
import re
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import date
from pathlib import Path
from typing import Any, Optional, Protocol

from src.shared.interfaces import IAIEngine
from src.shared.models import Challenge, ChallengeResult, Module, Question, TestCase

TIMEOUT_S = 6.0
MAX_PAYLOAD_BYTES = 32 * 1024
MAX_CODE_CHARS = 8000            # il codice utente si tronca prima di riempire i 32 KB
HISTORY_SIZE = 10
XP_MODULE, XP_DAILY = 100, 50
# data/ è già in .gitignore
HISTORY_FILE = Path(__file__).resolve().parents[3] / "data" / "ai_history.json"


# =============================================================================
# Adapter LLM : AnythingLLM
# =============================================================================

class AnythingLLM:
    """Unico punto in cui si usa il client del gruppo (anything_client.py, stessa cartella).
    Il client legge URL, workspace e API key dalle variabili ANYTHINGLLM_* (o dal .env)."""

    def __init__(self) -> None:
        from .anything_client import AnythingClient
        try:
            self._client = AnythingClient(timeout=TIMEOUT_S)
        except KeyError as ai_connection_error:
            # senza configurazione l'app deve partire lo stesso: l'AI risulta solo non disponibile
            self._client, self._missing = None, str(ai_connection_error)

    def ask(self, prompt: str) -> str:
        if self._client is None:
            raise RuntimeError(f"AI non configurata: manca la variabile {self._missing}")
        # una sessione nuova per ogni richiesta: in modalità chat AnythingLLM ricorda la
        # conversazione, e prove o indizi precedenti finirebbero nel contesto
        data = self._client.send_prompt(prompt, mode="chat", session_id=uuid.uuid4().hex)
        if data.get("error"):
            raise RuntimeError(str(data["error"]))
        return data.get("textResponse") or ""

    def ping(self) -> bool:
        return self._client is not None and self._client.get_connection()


# =============================================================================
# Prompts
# =============================================================================

_CHALLENGE_PROMPT = """Sei il generatore di esercizi di Codely, un'app per imparare a programmare.
Crea UNA prova pratica in {language} stile LeetCode, in italiano.

Argomenti da usare: {topics}
{focus}Livello dello studente: {level} (1 = principiante assoluto). Adatta la difficoltà: \
a livello 1-2 basta una funzione di poche righe, senza librerie.
Non ripetere prove simili a queste già proposte: {history}

Rispondi SOLO con un oggetto JSON, senza testo prima o dopo, con esattamente questi campi:
{{
  "title": "titolo breve",
  "statement": "testo dell'esercizio, con un esempio di input e output",
  "function_name": "nome_funzione",
  "starter_code": "def nome_funzione(parametri):\\n    pass\\n",
  "tests": [{{"args": [argomento1, ...], "expected": valore, "is_public": true}}],
  "required": ["costrutti obbligatori tra: for, while, def, if, return, recursion"],
  "hint": "un indizio che aiuta senza dare la soluzione"
}}
Regole per i test: da 4 a 8 test, almeno 2 pubblici e almeno 2 privati; "args" è la LISTA degli \
argomenti passati alla funzione; usa solo valori JSON (numeri, stringhe, booleani, liste, oggetti, null); \
verifica a mente che ogni "expected" sia corretto. Non scrivere la soluzione."""

_FEEDBACK_PROMPT = """Sei il tutor di Codely, un'app per imparare a programmare. Uno studente ha sbagliato questo esercizio in {language}.

Esercizio: {statement}

Codice dello studente:
{code}

Esito: {outcome}

Dai UN SOLO indizio, in italiano, di 2-3 frasi: spiega che cosa non va o su cosa ragionare, \
senza scrivere codice e senza dare la soluzione."""

_QUIZ_PROMPT = """Sei il tutor di Codely, un'app per imparare a programmare. Domanda di un quiz di programmazione: {text}
Opzioni: {options}
Lo studente ha scelto: "{chosen}". La risposta corretta è: "{correct}".

Spiega in italiano, in 2-3 frasi e senza codice, perché la scelta dello studente è sbagliata \
e quale concetto ripassare."""


# =============================================================================
# Storico delle prove generate
# =============================================================================

class _History:
    """Ultime HISTORY_SIZE prove generate, in un file JSON locale."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()      # pywebview chiama ogni metodo in un thread diverso

    def titles(self) -> list[str]:
        with self._lock:
            return [f"{c['title']} ({c['function_name']})" for c in self._load()]

    def add(self, challenge: Challenge) -> None:
        with self._lock:
            items = self._load()
            items.append({"title": challenge["title"], "function_name": challenge["function_name"]})
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(items[-HISTORY_SIZE:], ensure_ascii=False), encoding="utf-8")

    def _load(self) -> list[dict]:
        try:
            items = json.loads(self._path.read_text(encoding="utf-8"))
            return items if isinstance(items, list) else []
        except (OSError, ValueError):
            return []


# =============================================================================
# Validazione della prova generata 
# =============================================================================

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _extract_json(text: str) -> dict:
    """Il modello a volte racchiude il JSON in ```json ... ``` o aggiunge testo: si prende l'oggetto più esterno."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("nessun oggetto JSON nella risposta")
    data = json.loads(text[start:end + 1])
    if not isinstance(data, dict):
        raise ValueError("la risposta non è un oggetto JSON")
    return data


def _validate_challenge(data: dict, *, id: str, language: str, topics: list[str],
                        xp: int, is_daily: bool) -> Challenge:
    """Costruisce una Challenge solo se la risposta rispetta lo schema; altrimenti ValueError.
    id, language, topics, xp e is_daily li decide il motore, non il modello."""
    def text(key: str) -> str:
        v = data.get(key)
        if not isinstance(v, str) or not v.strip():
            raise ValueError(f"campo '{key}' mancante o vuoto")
        return v

    fn = text("function_name")
    if not _IDENT.match(fn):
        raise ValueError(f"function_name non valido: {fn!r}")
    starter = text("starter_code")
    if f"def {fn}(" not in starter:
        raise ValueError("starter_code non definisce function_name")

    raw_tests = data.get("tests")
    if not isinstance(raw_tests, list) or not raw_tests:
        raise ValueError("tests mancante o vuoto")
    tests: list[TestCase] = []
    for t in raw_tests:
        if not (isinstance(t, dict) and isinstance(t.get("args"), list)
                and "expected" in t and isinstance(t.get("is_public"), bool)):
            raise ValueError(f"test non valido: {t!r}")
        tests.append(TestCase(args=t["args"], expected=t["expected"], is_public=t["is_public"]))
    if not any(t["is_public"] for t in tests):
        raise ValueError("serve almeno un test pubblico")

    required = data.get("required", [])
    if not (isinstance(required, list) and all(isinstance(r, str) for r in required)):
        raise ValueError("required deve essere una lista di stringhe")
    # voci come "ciclo for" non sono riconosciute dalla sandbox e renderebbero la prova impossibile
    required = [r.strip() for r in required if r.strip().isidentifier()]

    return Challenge(id=id, language=language, title=text("title"), statement=text("statement"),
                     function_name=fn, tests=tests, starter_code=starter, required=required,
                     topics=list(topics), hint=text("hint"), xp=xp, is_daily=is_daily)


# =============================================================================
# Motore
# =============================================================================

class AIEngine(IAIEngine):
    """Da JS: window.pywebview.api.ai.<metodo>(...). In main.py: self.ai = AIEngine()."""

    def __init__(self, history_file: Path = HISTORY_FILE) -> None:
        self._adapter = AnythingLLM()
        self._history = _History(history_file)
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="ai")

    # ---- chiamata al modello, con limiti di tempo e dimensione ----------------

    def _ask(self, prompt: str) -> str:
        """Unico punto che parla con il modello. Solleva RuntimeError su timeout,
        errore di rete o payload troppo grande."""
        if len(prompt.encode("utf-8")) > MAX_PAYLOAD_BYTES:
            raise RuntimeError("richiesta all'AI oltre i 32 KB")
        future = self._pool.submit(self._adapter.ask, prompt)
        try:
            answer = future.result(timeout=TIMEOUT_S)
        except FutureTimeout:
            raise RuntimeError("l'AI non ha risposto entro 6 secondi") from None
        except Exception as e:
            raise RuntimeError(f"errore di comunicazione con l'AI: {e}") from e
        if not isinstance(answer, str) or len(answer.encode("utf-8")) > MAX_PAYLOAD_BYTES:
            raise RuntimeError("risposta dell'AI non valida o oltre i 32 KB")
        return answer

    def _generate(self, prompt: str, **fields: Any) -> Challenge:
        try:
            challenge = _validate_challenge(_extract_json(self._ask(prompt)), **fields)
        except ValueError as e:
            raise RuntimeError(f"risposta dell'AI non valida: {e}") from e
        self._history.add(challenge)
        return challenge

    # ---- IAIEngine -----------------------------------------------------------

    def is_available(self) -> bool:
        future = self._pool.submit(self._adapter.ping)
        try:
            return bool(future.result(timeout=3.0))
        except Exception:
            return False

    # Generazione challenge di fine modulo

    def generate_module_challenge(self, module: Module, level: int) -> Challenge:
        prompt = _CHALLENGE_PROMPT.format(
            language=module["language"], topics=", ".join(module["topics"]), focus="",
            level=level, history=self._history.titles() or "nessuna")
        return self._generate(prompt, id=module["final_challenge_id"], language=module["language"],
                              topics=module["topics"], xp=XP_MODULE, is_daily=False)

    # Generazione di challenge giornaliera

    def generate_daily_challenge(self, language: str, seen_topics: list[str],
                                 weak_topics: list[str], level: int) -> Challenge:
        if not seen_topics:
            raise RuntimeError("nessun argomento visto: completa almeno una lezione")
        focus = (f"Dai più peso a questi argomenti, in cui lo studente sbaglia di più: "
                 f"{', '.join(weak_topics)}\n") if weak_topics else ""
        prompt = _CHALLENGE_PROMPT.format(
            language=language, topics=", ".join(seen_topics), focus=focus,
            level=level, history=self._history.titles() or "nessuna")
        return self._generate(prompt, id=f"daily-{date.today().isoformat()}", language=language,
                              topics=seen_topics, xp=XP_DAILY, is_daily=True)

    # Generazione indizio per errore su prova di codice 

    def challenge_feedback(self, challenge: Challenge, code: str, result: ChallengeResult) -> str:
        try:
            prompt = _FEEDBACK_PROMPT.format(
                language=challenge["language"], statement=challenge["statement"],
                code=code[:MAX_CODE_CHARS], outcome=_describe_result(result))
            return _clean_hint(self._ask(prompt)) or challenge["hint"]
        except Exception:
            return challenge["hint"]

    # Generazione spiegazione risposta quiz sbagliata

    def quiz_feedback(self, question: Question, chosen_index: int) -> str:
        try:
            options = question["options"]
            prompt = _QUIZ_PROMPT.format(text=question["text"], options=options,
                                         chosen=options[chosen_index],
                                         correct=options[question["correct_index"]])
            return _clean_hint(self._ask(prompt)) or question["explanation"]
        except Exception:
            return question["explanation"]


def _describe_result(result: ChallengeResult) -> str:
    """Riassunto dell'esito per il prompt. I test privati hanno già args/expected/actual a None."""
    if result.get("error"):
        line = result.get("error_line")
        return f"codice rifiutato o errore bloccante{f' alla riga {line}' if line else ''}: {result['error']}"
    lines = []
    for i, t in enumerate(result.get("tests", []), 1):
        if t["passed"]:
            continue
        if not t["is_public"]:
            lines.append(f"test privato {i}: fallito")
        elif t["error"]:
            lines.append(f"test {i} con argomenti {t['args']}: errore {t['error']}")
        else:
            lines.append(f"test {i} con argomenti {t['args']}: atteso {t['expected']!r}, ottenuto {t['actual']!r}")
    return "\n".join(lines[:10]) or "nessun dettaglio"


def _clean_hint(text: str) -> str:
    """Scarta risposte che contengono codice esplicito: l'indizio non deve dare la soluzione (RU-AI-1)."""
    text = text.strip()
    if "```" in text or re.search(r"^\s*(def|for|while|if|else|return)\b", text, re.M):
        return ""
    return text
