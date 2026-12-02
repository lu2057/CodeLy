
import json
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


class Lessons(ILessons):
    """Implementazione del motore educativo per il modulo lessons."""

    def __init__(
        self,
        sandbox: ISandbox,
        courses_path: Optional[Path] = None,
        storage_dir: Optional[Path] = None,
    ) -> None:
        self._sandbox = sandbox
        base_dir = Path(__file__).resolve().parent
        self._courses_path = courses_path or (base_dir / "data" / "courses.json")
        self._storage_dir = storage_dir or (base_dir / "data")
        self._challenges_path = self._storage_dir / "challenges.json"
        self._drafts_path = self._storage_dir / "drafts.json"

        self._courses_data = self._load_json(self._courses_path, default={})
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
        with path.open("w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def get_languages(self) -> list[str]:
        return list(self._courses_data.get("languages", []))

    def get_modules(self, language: str, completed: list[str]) -> list[Module]:
        completed_set = set(completed)
        raw_modules = [
            m for m in self._courses_data.get("modules", [])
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
        raise NotImplementedError

    def get_challenge(self, challenge_id: str) -> Optional[Challenge]:
        raise NotImplementedError

    def add_challenge(self, challenge: Challenge) -> None:
        raise NotImplementedError

    def check_quiz(self, lesson_id: str, answers: list[int]) -> QuizResult:
        raise NotImplementedError

    def check_challenge(self, challenge_id: str, code: str) -> ChallengeResult:
        raise NotImplementedError

    def save_code(self, username: str, challenge_id: str, code: str) -> None:
        raise NotImplementedError

    def load_code(self, username: str, challenge_id: str) -> Optional[str]:
        raise NotImplementedError