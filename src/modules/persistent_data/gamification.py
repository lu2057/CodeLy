"""
src/modules/persistent_data/gamification.py

Implementazione SQLite di IGamification: utenti locali, XP, livelli,
streak, argomenti deboli, sblocco moduli, export/import JSON.

Requisiti: RS-F-GM-1.1/1.2 (streak), 2.1 (XP solo la prima volta), 2.2 (sblocco
modulo successivo), 3.1 (heatmap), 3.2 (tasso di successo per modulo); RS-NF-GM-1.1 (transazioni + WAL), 1.2
(salvataggio veloce), 1.3 (backup all'avvio), 3.1 (export/import JSON).
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import TypedDict

# --- Interfaccia condivisa -----------------------------------------------------
try:
    from src.shared.interfaces import IGamification
    from src.shared.models import UserProfile, Reward, Activity
except ImportError:  # permette di usare/testare il modulo anche da solo
    from abc import ABC as IGamification  # type: ignore

    class UserProfile(TypedDict):
        username: str
        xp: int
        level: int
        streak: int
        completed: list[str]

    class Reward(TypedDict):
        xp_gained: int
        xp: int
        level: int
        level_up: bool
        streak: int
        unlocked_module: str | None

    class Activity(TypedDict):
        active_days: list[str]   # giorni attivi del mese richiesto, "AAAA-MM-GG", in ordine


# --- Struttura del corso (fornita da ED) -----------------------------------------
class ModuleInfo(TypedDict):
    module_id: str
    required_items: list[str]   # id da superare per sbloccare il modulo successivo


Course = list[ModuleInfo]        # lista ORDINATA: l'ordine dei moduli è quello della lista

BACKUPS_TO_KEEP = 7
EXPORT_FORMAT = "codely-profile"
EXPORT_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS user (
    username        TEXT    PRIMARY KEY,
    xp              INTEGER NOT NULL DEFAULT 0,
    streak          INTEGER NOT NULL DEFAULT 0,
    best_streak     INTEGER NOT NULL DEFAULT 0,
    last_active_day TEXT,                    -- 'AAAA-MM-GG', giorno locale dell'ultimo completamento
    created_at      TEXT    NOT NULL
);

-- Elementi superati: la PK garantisce gli XP una sola volta (RS-F-GM-2.1)
CREATE TABLE IF NOT EXISTS completion (
    username     TEXT    NOT NULL REFERENCES user(username) ON DELETE CASCADE,
    item_id      TEXT    NOT NULL,
    xp_awarded   INTEGER NOT NULL,
    completed_at TEXT    NOT NULL,           -- ISO 8601 UTC
    PRIMARY KEY (username, item_id)
);

-- Log di tutti i tentativi (superati e falliti): storico e heatmap
CREATE TABLE IF NOT EXISTS attempt (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    username  TEXT    NOT NULL REFERENCES user(username) ON DELETE CASCADE,
    item_id   TEXT    NOT NULL,
    passed    INTEGER NOT NULL CHECK (passed IN (0, 1)),
    at        TEXT    NOT NULL,              -- ISO 8601 UTC
    local_day TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attempt_user_day ON attempt(username, local_day);

-- Errori e successi per argomento (get_weak_topics)
CREATE TABLE IF NOT EXISTS topic_stats (
    username  TEXT    NOT NULL REFERENCES user(username) ON DELETE CASCADE,
    topic     TEXT    NOT NULL,
    failures  INTEGER NOT NULL DEFAULT 0,
    successes INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (username, topic)
);
-- Miglior punteggio del quiz di ogni lezione (padronanza)
CREATE TABLE IF NOT EXISTS quiz_score (
    username  TEXT    NOT NULL REFERENCES user(username) ON DELETE CASCADE,
    lesson_id TEXT    NOT NULL,
    correct   INTEGER NOT NULL,
    total INTEGER NOT NULL CHECK (TOTAL > 0),
    PRIMARY KEY (username, lesson_id)
);

-- Moduli sbloccati per utente (RS-F-GM-2.2); il primo modulo del corso è sempre sbloccato
CREATE TABLE IF NOT EXISTS module_unlock (
    username    TEXT NOT NULL REFERENCES user(username) ON DELETE CASCADE,
    module_id   TEXT NOT NULL,
    unlocked_at TEXT NOT NULL,
    PRIMARY KEY (username, module_id)
);
"""


class SQLiteGamification(IGamification):
    """Da JS: window.pywebview.api.gamification.<metodo>(...)

    pywebview chiama i metodi da thread diversi: una sola connessione condivisa,
    protetta da un lock.
    """

    XP_BASE = 100      # XP per passare dal livello 1 al 2
    XP_MAX = 1000      # tetto: nessun livello costa più di così
    XP_RATIO = 0.9     # più è vicino a 1, più lentamente si arriva al tetto

    def __init__(self, db_path: str | Path = "codely.db", course: Course | None = None,
                 backup: bool = True):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        # RS-NF-GM-1.1: se il file è danneggiato, si ripristina l'ultimo backup valido.
        # Il controllo va PRIMA del backup, per non salvare come backup un file rotto.
        self.recovered_from: Path | None = None
        if self.db_path.exists() and not _is_healthy(self.db_path):
            self.recovered_from = self._restore_latest_backup()
        if backup and self.db_path.exists():
            self._backup()                                   # RS-NF-GM-1.3
        self._course: Course = course or []
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.db_path, isolation_level=None,
                                     check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")        # RS-NF-GM-1.1
        self._conn.execute("PRAGMA synchronous=FULL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(SCHEMA)

    # ------------------------------------------------------------------ utenti
    def list_users(self) -> list[str]:
        with self._lock:
            rows = self._conn.execute("SELECT username FROM user ORDER BY username")
            return [r[0] for r in rows]

    def create_user(self, username: str) -> UserProfile:
        username = username.strip()
        if not username:
            raise ValueError("Lo username non può essere vuoto")
        with self._lock, self._tx():
            try:
                self._conn.execute(
                    "INSERT INTO user (username, created_at) VALUES (?, ?)",
                    (username, _now_utc()))
            except sqlite3.IntegrityError:
                raise ValueError(f"L'utente '{username}' esiste già") from None
        return self.get_profile(username)

    def login(self, username: str) -> UserProfile:
        """Azzera la streak se l'ultimo completamento è più vecchio di ieri (RS-F-GM-1.2).

        Raises:
            KeyError: se l'utente non esiste.
        """
        with self._lock, self._tx():
            row = self._get_user_row(username)
            if row["last_active_day"] and \
                    date.fromisoformat(row["last_active_day"]) < _today() - timedelta(days=1):
                self._conn.execute("UPDATE user SET streak = 0 WHERE username = ?", (username,))
        return self.get_profile(username)

    def get_profile(self, username: str) -> UserProfile:
        with self._lock:
            row = self._get_user_row(username)
            completed = [r[0] for r in self._conn.execute(
                "SELECT item_id FROM completion WHERE username = ? ORDER BY rowid",
                (username,))]
        return UserProfile(username=row["username"], xp=row["xp"],
                           level=self.level_for_xp(row["xp"]), streak=row["streak"],
                           completed=completed)

    def delete_user(self, username: str) -> None:
        """Cancella l'utente e tutti i suoi dati (XP, serie, completati, statistiche, quiz).

        Le altre tabelle si svuotano da sole grazie a ON DELETE CASCADE.

        Raises:
            KeyError: se l'utente non esiste, come login.
        """
        with self._lock, self._tx():
            self._get_user_row(username)
            self._conn.execute("DELETE FROM user WHERE username = ?", (username,))

    # --------------------------------------------------------------- progressi
    def complete(self, username: str, item_id: str, xp: int, topics: list[str]) -> Reward:
        """Una sola transazione: log, XP (solo la prima volta), streak, argomenti, sblocco."""
        now, today = _now_utc(), _today()
        with self._lock, self._tx():
            row = self._get_user_row(username)
            old_xp = row["xp"]

            first_time = self._conn.execute(
                "INSERT OR IGNORE INTO completion (username, item_id, xp_awarded, completed_at) "
                "VALUES (?, ?, ?, ?)", (username, item_id, max(xp, 0), now)).rowcount == 1
            xp_gained = max(xp, 0) if first_time else 0

            # DOPO l'insert in completion, così l'elemento appena superato viene contato
            unlocked = self._unlock_next_if_done(username, item_id)   # RS-F-GM-2.2

            streak = _next_streak(row["streak"], row["last_active_day"], today)   # RS-F-GM-1.1
            last_day = max(filter(None, [row["last_active_day"], today.isoformat()]))
            self._conn.execute(
                "UPDATE user SET xp = xp + ?, streak = ?, best_streak = MAX(best_streak, ?), "
                "last_active_day = ? WHERE username = ?",
                (xp_gained, streak, streak, last_day, username))

            self._log_attempt(username, item_id, True, now, today)
            for t in set(topics):
                self._conn.execute(
                    "INSERT INTO topic_stats (username, topic, successes) VALUES (?, ?, 1) "
                    "ON CONFLICT(username, topic) DO UPDATE SET successes = successes + 1",
                    (username, t))

        new_xp = old_xp + xp_gained
        return Reward(xp_gained=xp_gained, xp=new_xp, level=self.level_for_xp(new_xp),
                      level_up=self.level_for_xp(new_xp) > self.level_for_xp(old_xp),
                      streak=streak, unlocked_module=unlocked,
                      profile=self.get_profile(username))

    def record_failure(self, username: str, item_id: str, topics: list[str]) -> None:
        now = _now_utc()
        with self._lock, self._tx():
            self._get_user_row(username)
            self._log_attempt(username, item_id, False, now, _today())
            for t in set(topics):
                self._conn.execute(
                    "INSERT INTO topic_stats (username, topic, failures) VALUES (?, ?, 1) "
                    "ON CONFLICT(username, topic) DO UPDATE SET failures = failures + 1",
                    (username, t))

    def get_weak_topics(self, username: str, n: int = 3) -> list[str]:
        """A parità di errori, prima l'argomento con meno successi, poi ordine alfabetico."""
        with self._lock:
            self._get_user_row(username)
            rows = self._conn.execute(
                "SELECT topic FROM topic_stats WHERE username = ? AND failures > 0 "
                "ORDER BY failures DESC, successes ASC, topic ASC LIMIT ?",
                (username, max(n, 0)))
            return [r[0] for r in rows]

    def save_quiz_score(self, username: str, lesson_id: str, correct: int, total: int) -> None:
        """Salva il punteggio del quiz di una lezione, solo se è migliore di quello già salvato.

        Lo chiama la pagina della lezione dopo ogni check_quiz (superato o no).
        Un quiz con total <= 0 viene ignorato.

        Raises:
            KeyError: se l'utente non esiste.
        """
        if total <= 0:
            return
        with self._lock, self._tx():
            self._get_user_row(username)
            # confronto tra frazioni senza divisioni: correct/total > c/t  <=>  correct*t > c*total
            self._conn.execute(
                "INSERT INTO quiz_score (username, lesson_id, correct, total) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(username, lesson_id) DO UPDATE SET "
                "correct = excluded.correct, total = excluded.total "
                "WHERE excluded.correct * quiz_score.total > quiz_score.correct * excluded.total",
                (username, lesson_id, correct, total))

    def get_quiz_scores(self, username: str) -> dict[str, dict[str, int]]:
        """Il punteggio migliore di ogni lezione provata dall'utente ({} se nessuna).

        Es.: {"py-01-l1": {"correct": 4, "total": 5}}
        """
        with self._lock:
            self._get_user_row(username)
            rows = self._conn.execute(
                "SELECT lesson_id, correct, total FROM quiz_score WHERE username = ?", (username,))
            return {r["lesson_id"]: {"correct": r["correct"], "total": r["total"]} for r in rows}

    # ------------------------------------------------------------- curva XP
    def xp_for_next_level(self, level: int) -> int:
        """XP necessari per passare da `level` a `level + 1`."""
        return round(self.XP_MAX - (self.XP_MAX - self.XP_BASE) * self.XP_RATIO ** (level - 1))

    def level_for_xp(self, xp: int) -> int:
        """Livello corrispondente agli XP: 1 per xp=0, sempre crescente."""
        level, threshold = 1, 0
        xp = max(xp, 0)
        while xp >= threshold + self.xp_for_next_level(level):
            threshold += self.xp_for_next_level(level)
            level += 1
        return level

    # ------------------------------------------------------- sblocco moduli
    def get_unlocked_modules(self, username: str) -> list[str]:
        """Moduli accessibili all'utente, nell'ordine del corso (per la roadmap della UI)."""
        with self._lock:
            self._get_user_row(username)
            return self._unlocked(username)

    def is_module_unlocked(self, username: str, module_id: str) -> bool:
        return module_id in self.get_unlocked_modules(username)

    # ---------------------------------------------- export/import (RS-NF-GM-3.1)
    def export_profile(self, username: str, path: str | Path) -> None:
        """Esporta in JSON profilo e storico completo."""
        with self._lock:
            u = self._get_user_row(username)
            q = lambda sql: [dict(r) for r in self._conn.execute(sql, (username,))]
            data = {
                "format": EXPORT_FORMAT,
                "version": EXPORT_VERSION,
                "exported_at": _now_utc(),
                "user": {k: u[k] for k in ("username", "xp", "streak", "best_streak",
                                           "last_active_day", "created_at")},
                "completions": q("SELECT item_id, xp_awarded, completed_at FROM completion "
                                 "WHERE username = ? ORDER BY rowid"),
                "attempts": q("SELECT item_id, passed, at, local_day FROM attempt "
                              "WHERE username = ? ORDER BY id"),
                "topic_stats": q("SELECT topic, failures, successes FROM topic_stats "
                                 "WHERE username = ?"),
                "unlocked_modules": q("SELECT module_id, unlocked_at FROM module_unlock "
                                      "WHERE username = ?"),
            }
        Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def import_profile(self, path: str | Path) -> UserProfile:
        """Importa un profilo esportato.

        Raises:
            ValueError: file non valido o utente già esistente.
        """
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            if data.get("format") != EXPORT_FORMAT:
                raise ValueError
            if data.get("version", 0) > EXPORT_VERSION:
                raise ValueError("Versione del file più recente di quella supportata")
            u = data["user"]
            username = str(u["username"]).strip()
        except (OSError, ValueError, KeyError, TypeError) as e:
            raise ValueError(str(e) or "File di profilo non valido") from None

        with self._lock, self._tx():
            if self._conn.execute("SELECT 1 FROM user WHERE username = ?",
                                  (username,)).fetchone():
                raise ValueError(f"L'utente '{username}' esiste già")
            try:
                self._conn.execute(
                    "INSERT INTO user (username, xp, streak, best_streak, "
                    "last_active_day, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (username, int(u["xp"]), int(u["streak"]),
                     int(u["best_streak"]), u["last_active_day"], u["created_at"]))
                c = self._conn.executemany
                c("INSERT INTO completion (username, item_id, xp_awarded, completed_at) "
                  "VALUES (?, ?, ?, ?)",
                  [(username, r["item_id"], r["xp_awarded"], r["completed_at"])
                   for r in data["completions"]])
                c("INSERT INTO attempt (username, item_id, passed, at, local_day) "
                  "VALUES (?, ?, ?, ?, ?)",
                  [(username, r["item_id"], r["passed"], r["at"], r["local_day"])
                   for r in data["attempts"]])
                c("INSERT INTO topic_stats (username, topic, failures, successes) "
                  "VALUES (?, ?, ?, ?)",
                  [(username, r["topic"], r["failures"], r["successes"])
                   for r in data["topic_stats"]])
                c("INSERT INTO module_unlock (username, module_id, unlocked_at) VALUES (?, ?, ?)",
                  [(username, r["module_id"], r["unlocked_at"])
                   for r in data["unlocked_modules"]])
            except (KeyError, TypeError, sqlite3.Error) as e:
                raise ValueError(f"File di profilo non valido: {e}") from None
        return self.get_profile(username)

    # ---------------------------------------------- extra (fuori interfaccia)
    def get_heatmap(self, username: str, year: int) -> list[dict]:
        """Esercizi svolti per ogni giorno dell'anno (RS-F-GM-3.1)."""
        with self._lock:
            counts = dict(self._conn.execute(
                "SELECT local_day, COUNT(*) FROM attempt WHERE username = ? AND local_day LIKE ? "
                "GROUP BY local_day", (username, f"{year}-%")).fetchall())
        d, out = date(year, 1, 1), []
        while d.year == year:
            out.append({"day": d.isoformat(), "count": counts.get(d.isoformat(), 0)})
            d += timedelta(days=1)
        return out

    def get_activity(self, username: str, year: int, month: int) -> Activity:
        """Giorni del mese in cui l'utente ha superato almeno un elemento (calendario della serie).

        Stessa regola della streak: conta ogni complete(), anche se non dà XP.
        Usa il log `attempt` (passed = 1), che complete() scrive a ogni chiamata.
        """
        with self._lock:
            self._get_user_row(username)
            rows = self._conn.execute(
                "SELECT DISTINCT local_day FROM attempt "
                "WHERE username = ? AND passed = 1 AND local_day LIKE ? ORDER BY local_day",
                (username, f"{year:04d}-{month:02d}-%"))
            return Activity(active_days=[r[0] for r in rows])

    def get_success_rates(self, username: str) -> dict[str, float | None]:
        """% di tentativi superati per modulo (RS-F-GM-3.2); None = nessun tentativo.

        Un item appartiene al modulo se il suo id inizia con "<module_id>-"
        (es. "py-01-quiz1" -> "py-01"): convenzione da rispettare negli id di ED.
        """
        with self._lock:
            self._get_user_row(username)
            rows = self._conn.execute(
                "SELECT item_id, passed FROM attempt WHERE username = ?", (username,)).fetchall()
        rates: dict[str, float | None] = {}
        for m in self._course:
            mine = [r["passed"] for r in rows if r["item_id"].startswith(m["module_id"] + "-")]
            rates[m["module_id"]] = round(100 * sum(mine) / len(mine), 1) if mine else None
        return rates

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ---------------------------------------------------------------- interni
    def _get_user_row(self, username: str) -> sqlite3.Row:
        row = self._conn.execute("SELECT * FROM user WHERE username = ?", (username,)).fetchone()
        if row is None:
            raise KeyError(username)
        return row

    def _log_attempt(self, username, item_id, passed, now, today) -> None:
        self._conn.execute(
            "INSERT INTO attempt (username, item_id, passed, at, local_day) VALUES (?, ?, ?, ?, ?)",
            (username, item_id, int(passed), now, today.isoformat()))

    def _unlocked(self, username: str) -> list[str]:
        stored = {r[0] for r in self._conn.execute(
            "SELECT module_id FROM module_unlock WHERE username = ?", (username,))}
        return [m["module_id"] for i, m in enumerate(self._course)
                if i == 0 or m["module_id"] in stored]

    def _unlock_next_if_done(self, username: str, item_id: str) -> str | None:
        """RS-F-GM-2.2. Da chiamare DENTRO la transazione di complete."""
        idx = next((i for i, m in enumerate(self._course)
                    if item_id in m["required_items"]), None)
        if idx is None or idx + 1 >= len(self._course):
            return None                    # elemento non decisivo, o ultimo modulo
        completed = {r[0] for r in self._conn.execute(
            "SELECT item_id FROM completion WHERE username = ?", (username,))}
        if not set(self._course[idx]["required_items"]) <= completed:
            return None                    # manca ancora qualcosa
        nxt = self._course[idx + 1]["module_id"]
        added = self._conn.execute(
            "INSERT OR IGNORE INTO module_unlock (username, module_id, unlocked_at) "
            "VALUES (?, ?, ?)", (username, nxt, _now_utc())).rowcount
        return nxt if added else None      # None se era già sbloccato

    def _restore_latest_backup(self) -> Path | None:
        """Sposta da parte il file danneggiato e rimette l'ultimo backup integro.

        Returns:
            Il backup usato, oppure None se non ce n'era uno valido (si riparte da zero).
        """
        stamp = f"{datetime.now():%Y%m%d-%H%M%S}"
        self.db_path.replace(self.db_path.with_name(f"{self.db_path.stem}-corrotto-{stamp}.db"))
        for suffix in ("-wal", "-shm"):                      # file WAL del database rotto
            Path(f"{self.db_path}{suffix}").unlink(missing_ok=True)
        folder = self.db_path.parent / "backups"
        for candidate in sorted(folder.glob(f"{self.db_path.stem}-*.db"), reverse=True):
            if _is_healthy(candidate):
                shutil.copy2(candidate, self.db_path)
                return candidate
        return None

    def _tx(self):
        return _Transaction(self._conn)

    def _backup(self) -> None:
        folder = self.db_path.parent / "backups"
        folder.mkdir(exist_ok=True)
        dest = folder / f"{self.db_path.stem}-{datetime.now():%Y%m%d-%H%M%S}.db"
        src, dst = sqlite3.connect(self.db_path), sqlite3.connect(dest)
        with dst:
            src.backup(dst)
        src.close(); dst.close()
        for old in sorted(folder.glob(f"{self.db_path.stem}-*.db"))[:-BACKUPS_TO_KEEP]:
            old.unlink()


class _Transaction:
    """BEGIN IMMEDIATE ... COMMIT; ROLLBACK se c'è un'eccezione."""

    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        self.conn.execute("BEGIN IMMEDIATE")

    def __exit__(self, exc_type, *_):
        self.conn.execute("ROLLBACK" if exc_type else "COMMIT")
        return False


def _is_healthy(path: Path) -> bool:
    """True se SQLite riesce ad aprire il file e PRAGMA quick_check risponde 'ok'."""
    try:
        conn = sqlite3.connect(path)
        try:
            return conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        finally:
            conn.close()
    except sqlite3.DatabaseError:
        return False


def _next_streak(current: int, last_day: str | None, today: date) -> int:
    if last_day is None:
        return 1
    last = date.fromisoformat(last_day)
    if today <= last:                       # già attivo oggi (o orologio indietro)
        return max(current, 1)
    if today == last + timedelta(days=1):
        return current + 1
    return 1                                # almeno un giorno saltato


# Sovrascrivibili nei test
def _today() -> date:
    return date.today()


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
