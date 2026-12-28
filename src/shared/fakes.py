"""Versioni FINTE dei moduli, con dati fissi.
 
Servono a lavorare in parallelo: chi dipende da un modulo non ancora pronto usa
il suo Fake (la UI può far girare tutta l'app con i Fake dal primo giorno).
Si modificano solo con un branch shared/, insieme alle interfacce.
"""
 
from __future__ import annotations
 
from datetime import date
from typing import Any, Optional
 
from .interfaces import IAIEngine, IGamification, ILessons, ISandbox
from .models import (
    Activity, Challenge, ChallengeResult, Lesson, Module, Question, QuizResult, Reward, RunResult,
    SafetyReport, TestCase, TestResult, UserProfile,
)
 
 
def _challenge(id: str, title: str, statement: str, fn: str, tests: list[TestCase],
               topics: list[str], hint: str, is_daily: bool = False) -> Challenge:
    return Challenge(id=id, language="python", title=title, statement=statement, function_name=fn,
                     tests=tests, starter_code=f"def {fn}(numeri):\n    pass\n", required=["for"],
                     topics=topics, hint=hint, xp=50, is_daily=is_daily)
 
 
class FakeSandbox(ISandbox):
    def check(self, code: str, language: str, required: list[str]) -> SafetyReport:
        if "import os" in code:
            return SafetyReport(safe=False, problems=["riga 1: import di 'os' non consentito"])
        return SafetyReport(safe=True, problems=[])
 
    def run(self, code: str, language: str, function_name: str, args: list[Any]) -> RunResult:
        return RunResult(ok=True, value=6, stdout="", error=None, error_line=None)
 
 
class FakeLessons(ILessons):
    def __init__(self, sandbox: ISandbox) -> None:
        self._sandbox = sandbox
        self._code: dict[str, str] = {}
        self._lesson = Lesson(
            id="py-01-l1", module_id="py-01", title="Variabili", xp=10,
            content="Una variabile è un nome che punta a un valore: x = 5", topics=["variabili"],
            quiz=[Question(text="Cosa stampa print(2 + 3)?", options=["23", "5", "Errore"],
                           correct_index=1, explanation="La somma di due int è un int.")])
        self._challenges: dict[str, Challenge] = {}   # all'inizio vuoto: le prove le genera l'AI
 
    def get_languages(self) -> list[str]:
        return ["python"]
 
    def get_modules(self, language: str, completed: list[str]) -> list[Module]:
        done = "py-01-final" in completed
        return [
            Module(id="py-01", language="python", title="Basi di Python", order=1, lesson_ids=["py-01-l1"],
                   final_challenge_id="py-01-final", topics=["variabili", "cicli", "liste"],
                   status="completed" if done else "unlocked"),
            Module(id="py-02", language="python", title="Funzioni", order=2, lesson_ids=[],
                   final_challenge_id="py-02-final", topics=["funzioni"],
                   status="unlocked" if done else "locked"),
        ]
 
    def get_lesson(self, lesson_id: str) -> Lesson:
        return self._lesson
 
    def get_seen_topics(self, language: str, completed: list[str]) -> list[str]:
        return list(self._lesson["topics"]) if self._lesson["id"] in completed else []
 
    def get_challenge(self, challenge_id: str) -> Optional[Challenge]:
        return self._challenges.get(challenge_id)
 
    def add_challenge(self, challenge: Challenge) -> None:
        self._challenges[challenge["id"]] = challenge
 
    def check_quiz(self, lesson_id: str, answers: list[int]) -> QuizResult:
        quiz = self._lesson["quiz"]
        correct = sum(a == q["correct_index"] for a, q in zip(answers, quiz))
        return QuizResult(correct=correct, total=len(quiz), passed=correct / len(quiz) >= 0.75,
                          explanations=[q["explanation"] for q in quiz])
 
    def check_challenge(self, challenge_id: str, code: str) -> ChallengeResult:
        challenge = self._challenges.get(challenge_id)
        if challenge is None:
            raise KeyError(f"Prova {challenge_id} non ancora generata: chiamare prima add_challenge")
        report = self._sandbox.check(code, challenge["language"], challenge["required"])
        if not report["safe"]:
            return ChallengeResult(passed=False, tests=[], error=report["problems"][0], error_line=1)
        tests = [TestResult(passed=True, is_public=t["is_public"],
                            args=t["args"] if t["is_public"] else None,
                            expected=t["expected"] if t["is_public"] else None,
                            actual=t["expected"] if t["is_public"] else None, error=None)
                 for t in challenge["tests"]]
        return ChallengeResult(passed=True, tests=tests, error=None, error_line=None)
 
    def save_code(self, username: str, challenge_id: str, code: str) -> None:
        self._code[f"{username}/{challenge_id}"] = code
 
    def load_code(self, username: str, challenge_id: str) -> Optional[str]:
        return self._code.get(f"{username}/{challenge_id}")
 
 
class FakeGamification(IGamification):
    def __init__(self) -> None:
        self._users: dict[str, UserProfile] = {}
        self.create_user("demo")
 
    def list_users(self) -> list[str]:
        return list(self._users)
 
    def create_user(self, username: str) -> UserProfile:
        if username in self._users:
            raise ValueError("Username già esistente")
        self._users[username] = UserProfile(username=username, xp=0, level=1, streak=0, completed=[])
        return self._users[username]
 
    def login(self, username: str) -> UserProfile:
        return self._users[username]
 
    def get_profile(self, username: str) -> UserProfile:
        return self._users[username]
 
    def complete(self, username: str, item_id: str, xp: int, topics: list[str]) -> Reward:
        p = self._users[username]
        if item_id in p["completed"]:
            return Reward(xp_gained=0, level_up=False, profile=p)
        old_level = p["level"]
        p["completed"].append(item_id)
        p["xp"] += xp
        p["streak"] = max(p["streak"], 1)
        p["level"] = self.level_for_xp(p["xp"])
        return Reward(xp_gained=xp, level_up=p["level"] > old_level, profile=p)
 
    def record_failure(self, username: str, item_id: str, topics: list[str]) -> None:
        pass
 
    def get_weak_topics(self, username: str, n: int = 3) -> list[str]:
        return ["cicli"]
 
    def level_for_xp(self, xp: int) -> int:
        return int((xp / 100) ** 0.5) + 1
    
    def get_activity(self, username: str, year: int, month: int) -> Activity:
        return Activity(active_days=[])
 
 
class FakeAIEngine(IAIEngine):
    def is_available(self) -> bool:
        return True
 
    def generate_module_challenge(self, module: Module, level: int) -> Challenge:
        return _challenge(
            module["final_challenge_id"], "Somma di una lista",
            "Scrivi somma(numeri) che restituisce la somma degli elementi usando un ciclo for.", "somma",
            [TestCase(args=[[1, 2, 3]], expected=6, is_public=True),
             TestCase(args=[[-1, 5]], expected=4, is_public=False)],
            module["topics"], "Parti da un totale uguale a 0 e aggiungi ogni elemento.")
 
    def generate_daily_challenge(self, language: str, seen_topics: list[str],
                                 weak_topics: list[str], level: int) -> Challenge:
        return _challenge(f"daily-{date.today().isoformat()}", "Conta i pari",
                          "Scrivi pari(numeri) che conta i numeri pari.", "pari",
                          [TestCase(args=[[1, 2, 4]], expected=2, is_public=True)],
                          seen_topics, "Usa l'operatore %.", is_daily=True)
 
    def challenge_feedback(self, challenge: Challenge, code: str, result: ChallengeResult) -> str:
        return challenge["hint"]
 
    def quiz_feedback(self, question: Question, chosen_index: int) -> str:
        return question["explanation"]
 