import json
import math
import os
import tempfile
import threading
from pathlib import Path
from typing import Any, Optional

from src.shared.interfaces import ILessons, ISandbox
from src.shared.models import (
    Challenge,
    ChallengeResult,
    Lesson,
    Module,
    QuizResult,
    TestResult,
)


def _uguali(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b or math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(_uguali, a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_uguali(a[k], b[k]) for k in a)
    return a == b


class Lessons(ILessons):
    def __init__(
        self,
        sandbox: ISandbox,
        courses_path: Optional[Path] = None,
        storage_dir: Optional[Path] = None,
    ) -> None:
        self._sandbox = sandbox
        self._io_lock = threading.Lock()
        base_dir = Path(__file__).resolve().parent
        self._courses_path = (
            Path(courses_path)
            if courses_path is not None
            else (base_dir / "content" / "courses.json")
        )
        self._storage_dir = (
            Path(storage_dir)
            if storage_dir is not None
            else (base_dir.parents[2] / "data")
        )
        self._challenges_path = self._storage_dir / "challenges.json"
        self._drafts_path = self._storage_dir / "drafts.json"

        if not self._courses_path.exists():
            raise FileNotFoundError(f"Catalogo corsi non trovato: {self._courses_path}")
        try:
            with self._courses_path.open("r", encoding="utf-8") as f:
                courses_data = json.load(f)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"Catalogo corsi non valido ({self._courses_path}): {exc}"
            ) from exc

        if not isinstance(courses_data, dict):
            raise ValueError(
                f"Catalogo corsi deve essere un oggetto JSON: {self._courses_path}"
            )

        self._courses_data: dict[str, Any] = courses_data
        self._challenges: dict[str, Challenge] = self._load_json(
            self._challenges_path, default={}
        )
        self._drafts: dict[str, str] = self._load_json(
            self._drafts_path, default={}
        )

    def _load_json(self, path: Path, default: Any) -> Any:
        if not path.exists():
            return default
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)

    def _save_json(self, path: Path, data: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(data, ensure_ascii=False, indent=2)
        tmp_path: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
                delete=False,
            ) as tmp_file:
                tmp_path = Path(tmp_file.name)
                tmp_file.write(payload)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            os.replace(tmp_path, path)
        except Exception:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise

    def get_languages(self) -> list[str]:
        return list(self._courses_data.get("languages", []))

    def get_modules(self, language: str, completed: list[str]) -> list[Module]:
        completed_set = set(completed)
        raw_modules = [
            m
            for m in self._courses_data.get("modules", [])
            if isinstance(m, dict) and m.get("language") == language
        ]
        ordered_modules = sorted(raw_modules, key=lambda m: m.get("order", 0))

        result: list[Module] = []
        previous_final_challenge_id: Optional[str] = None

        for idx, mod in enumerate(ordered_modules):
            final_challenge_id = mod["final_challenge_id"]

            if final_challenge_id in completed_set:
                status = "completed"
            elif idx == 0 or (
                previous_final_challenge_id is not None
                and previous_final_challenge_id in completed_set
            ):
                status = "unlocked"
            else:
                status = "locked"

            result.append(
                Module(
                    id=mod["id"],
                    language=mod["language"],
                    title=mod["title"],
                    order=mod["order"],
                    lesson_ids=list(mod.get("lesson_ids", [])),
                    final_challenge_id=final_challenge_id,
                    topics=list(mod.get("topics", [])),
                    status=status,
                )
            )
            previous_final_challenge_id = final_challenge_id

        return result

    def get_lesson(self, lesson_id: str) -> Lesson:
        for item in self._courses_data.get("lessons", []):
            if isinstance(item, dict) and item.get("id") == lesson_id:
                quiz = [
                    {
                        "text": q["text"],
                        "options": list(q.get("options", [])),
                        "correct_index": q["correct_index"],
                        "explanation": q["explanation"],
                    }
                    for q in item.get("quiz", [])
                    if isinstance(q, dict)
                ]
                return Lesson(
                    id=item["id"],
                    module_id=item["module_id"],
                    title=item["title"],
                    content=item["content"],
                    topics=list(item.get("topics", [])),
                    quiz=quiz,
                    xp=item["xp"],
                )

        raise KeyError(f"Lezione non trovata: {lesson_id}")

    def get_seen_topics(self, language: str, completed: list[str]) -> list[str]:
        seen: list[str] = []
        seen_set: set[str] = set()

        def _add_topics(raw_topics: Any) -> None:
            if not isinstance(raw_topics, list):
                return
            for topic in raw_topics:
                if isinstance(topic, str) and topic not in seen_set:
                    seen_set.add(topic)
                    seen.append(topic)

        lessons_by_id: dict[str, dict[str, Any]] = {}
        for item in self._courses_data.get("lessons", []):
            if isinstance(item, dict) and isinstance(item.get("id"), str):
                lessons_by_id[item["id"]] = item

        modules_for_lang = [
            m
            for m in self._courses_data.get("modules", [])
            if isinstance(m, dict) and m.get("language") == language
        ]
        modules_by_id: dict[str, dict[str, Any]] = {
            m["id"]: m for m in modules_for_lang if isinstance(m.get("id"), str)
        }

        for item_id in completed:
            lesson = lessons_by_id.get(item_id)
            if lesson is None:
                continue
            mod_id = lesson.get("module_id")
            if isinstance(mod_id, str) and mod_id in modules_by_id:
                _add_topics(lesson.get("topics", []))

        return seen

    def get_challenge(self, challenge_id: str) -> Optional[Challenge]:
        with self._io_lock:
            challenge = self._challenges.get(challenge_id)
            if challenge is None:
                return None
            return dict(challenge)

    def add_challenge(self, challenge: Challenge) -> None:
        if not isinstance(challenge, dict):
            raise ValueError("Challenge deve essere un dizionario.")

        required_fields = (
            "id",
            "language",
            "title",
            "statement",
            "function_name",
            "tests",
            "starter_code",
            "required",
            "topics",
            "hint",
            "xp",
            "is_daily",
        )

        missing = [
            field
            for field in required_fields
            if field not in challenge or challenge[field] is None
        ]
        if missing:
            raise ValueError(
                f"Campi mancanti o nulli in Challenge: {', '.join(missing)}"
            )

        if not isinstance(challenge["id"], str) or not challenge["id"].strip():
            raise ValueError(
                "Il campo 'id' di Challenge deve essere una stringa non vuota."
            )

        tests = challenge["tests"]
        if not isinstance(tests, list) or len(tests) == 0:
            raise ValueError(
                "Il campo 'tests' di Challenge deve essere una lista non vuota."
            )

        has_public = False
        for idx, test in enumerate(tests):
            if not isinstance(test, dict):
                raise ValueError(f"tests[{idx}] deve essere un dizionario.")
            missing_test_fields = [
                k for k in ("args", "expected", "is_public") if k not in test
            ]
            if missing_test_fields:
                raise ValueError(
                    f"tests[{idx}] manca dei campi: {', '.join(missing_test_fields)}"
                )
            if bool(test.get("is_public")):
                has_public = True

        if not has_public:
            raise ValueError(
                "Challenge deve avere almeno un test pubblico (is_public=True)."
            )

        with self._io_lock:
            self._challenges[challenge["id"]] = dict(challenge)
            self._save_json(self._challenges_path, self._challenges)

    def check_quiz(self, lesson_id: str, answers: list[int]) -> QuizResult:
        lesson = self.get_lesson(lesson_id)
        questions = lesson["quiz"]
        total = len(questions)

        if not isinstance(answers, list):
            raise ValueError("answers deve essere una lista di indici interi.")

        correct = 0
        explanations: list[str] = []

        for idx, question in enumerate(questions):
            given = answers[idx] if idx < len(answers) else None
            if (
                isinstance(given, int)
                and not isinstance(given, bool)
                and given == question["correct_index"]
            ):
                correct += 1
            explanations.append(question.get("explanation", ""))

        passed = total > 0 and (correct / total) >= 0.75

        return QuizResult(
            correct=correct,
            total=total,
            passed=passed,
            explanations=explanations,
        )

    def check_challenge(self, challenge_id: str, code: str) -> ChallengeResult:
        challenge = self.get_challenge(challenge_id)
        if challenge is None:
            raise KeyError(f"Prova non trovata: {challenge_id}")

        report = self._sandbox.check(
            code, challenge["language"], challenge["required"]
        )
        if not report["safe"]:
            return ChallengeResult(
                passed=False,
                tests=[],
                error="; ".join(report["problems"]) or "Codice rifiutato dalla sandbox",
                error_line=None,
            )

        tests = challenge["tests"]
        test_results: list[TestResult] = []
        all_passed = len(tests) > 0
        top_error: Optional[str] = None
        top_error_line: Optional[int] = None

        for test in tests:
            run_res = self._sandbox.run(
                code,
                challenge["language"],
                challenge["function_name"],
                test["args"],
            )
            is_pub = test["is_public"]
            test_passed = run_res["ok"] and _uguali(run_res["value"], test["expected"])

            if not test_passed:
                all_passed = False

            if not run_res["ok"] and top_error is None:
                top_error = run_res["error"]
                raw_line = run_res.get("error_line")
                if (
                    isinstance(raw_line, int)
                    and not isinstance(raw_line, bool)
                    and raw_line > 0
                ):
                    top_error_line = raw_line

            test_results.append(
                TestResult(
                    passed=test_passed,
                    is_public=is_pub,
                    args=test["args"] if is_pub else None,
                    expected=test["expected"] if is_pub else None,
                    actual=(run_res["value"] if run_res["ok"] else None)
                    if is_pub
                    else None,
                    error=run_res["error"] if not run_res["ok"] else None,
                )
            )

            if not run_res["ok"] and str(run_res["error"]).startswith("Timeout"):
                break

        return ChallengeResult(
            passed=all_passed,
            tests=test_results,
            error=top_error,
            error_line=top_error_line,
        )

    def save_code(self, username: str, challenge_id: str, code: str) -> None:
        key = f"{username}/{challenge_id}"
        with self._io_lock:
            self._drafts[key] = code
            self._save_json(self._drafts_path, self._drafts)

    def load_code(self, username: str, challenge_id: str) -> Optional[str]:
        key = f"{username}/{challenge_id}"
        with self._io_lock:
            return self._drafts.get(key)

    def delete_codes(self, username: str) -> None:
        with self._io_lock:
            self._drafts = {
                k: v for k, v in self._drafts.items() if k.rpartition("/")[0] != username
            }
            self._save_json(self._drafts_path, self._drafts)