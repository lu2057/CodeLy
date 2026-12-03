from __future__ import annotations

import sqlite3
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import TypedDict

# --- Interfaccia condivisa -----------------------------------------------------
# Sostituire con l'import reale del progetto, es.:
#   from src.interfaces import IGamification, UserProfile, Reward
try:
    from src.interfaces import IGamification, UserProfile, Reward  # type: ignore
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


BACKUPS_TO_KEEP = 7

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
"""


class SQLiteGamification(IGamification):
    """Da JS: window.pywebview.api.gamification.<metodo>(...)

    pywebview chiama i metodi da thread diversi: una sola connessione condivisa,
    protetta da un lock.
    """

    def __init__(self, db_path: str | Path = "codely.db", backup: bool = True):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        if backup and self.db_path.exists():
            self._backup()                                   # RS-NF-GM-1.3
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
                self._conn.execute("INSERT INTO user (username, created_at) VALUES (?,?)",
                                   (username, _now_utc()))
            except sqlite3.IntegrityError:
                raise ValueError(f"L'utente '{username}' esiste già") from None
        return self.get_profile(username)

    def login(self, username: str) -> UserProfile:
        """azzera la streak se l'ultimo completamento è più vecchio di ieri (RS-F-GM-1.2)."""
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

    
# QUESTA PARTE VA ANCORA REVISIONATA / MODIFICATA SE NECESSARIO
    # --------------------------------------------------------------- progressi
  #  def complete(self, username: str, item_id: str, xp: int, topics: list[str]) -> Reward:
        """Una sola transazione: log, XP (solo la prima volta), streak, argomenti."""
        now, today = _now_utc(), _today()
        with self._lock, self._tx():
            row = self._get_user_row(username)
            old_xp = row["xp"]

            first_time = self._conn.execute(
                "INSERT OR IGNORE INTO completion (username, item_id, xp_awarded, completed_at) "
                "VALUES (?, ?, ?, ?)", (username, item_id, max(xp, 0), now)).rowcount == 1
            xp_gained = max(xp, 0) if first_time else 0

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
                      streak=streak)

   # def record_failure(self, username: str, item_id: str, topics: list[str]) -> None:
        now = _now_utc()
        with self._lock, self._tx():
            self._get_user_row(username)
            self._log_attempt(username, item_id, False, now, _today())
            for t in set(topics):
                self._conn.execute(
                    "INSERT INTO topic_stats (username, topic, failures) VALUES (?, ?, 1) "
                    "ON CONFLICT(username, topic) DO UPDATE SET failures = failures + 1",
                    (username, t))

  #  def get_weak_topics(self, username: str, n: int = 3) -> list[str]:
        """A parità di errori, prima l'argomento con meno successi, poi ordine alfabetico."""
        with self._lock:
            self._get_user_row(username)
            rows = self._conn.execute(
                "SELECT topic FROM topic_stats WHERE username = ? AND failures > 0 "
                "ORDER BY failures DESC, successes ASC, topic ASC LIMIT ?",
                (username, max(n, 0)))
            return [r[0] for r in rows]

   # def level_for_xp(self, xp: int) -> int:
        """1 a 0 XP, poi livello 2 a 100, 3 a 400, 4 a 900... (crescente)."""
        return int((max(xp, 0) / 100) ** 0.5) + 1

    # ---------------------------------------------- extra (fuori interfaccia)
  #  def get_heatmap(self, username: str, year: int) -> list[dict]:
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

  #  def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ---------------------------------------------------------------- interni
  #  def _get_user_row(self, username: str) -> sqlite3.Row:
        row = self._conn.execute("SELECT * FROM user WHERE username = ?", (username,)).fetchone()
        if row is None:
            raise KeyError(username)
        return row

    #  def _log_attempt(self, username, item_id, passed, now, today) -> None:
        self._conn.execute(
            "INSERT INTO attempt (username, item_id, passed, at, local_day) VALUES (?, ?, ?, ?, ?)",
            (username, item_id, int(passed), now, today.isoformat()))

    #  def _tx(self):
        return _Transaction(self._conn)

  #  def _backup(self) -> None:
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
    def __init__(self, conn): self.conn = conn
    def __enter__(self): self.conn.execute("BEGIN IMMEDIATE")
    def __exit__(self, exc_type, *_):
        self.conn.execute("ROLLBACK" if exc_type else "COMMIT")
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