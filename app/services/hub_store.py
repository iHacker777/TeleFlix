from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.models import ChatType

# Settings that outlive signing out of Telegram: the page's language (see app/routers/preferences.py).
KEPT_ON_SIGN_OUT = ("ui_language",)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class HubStore:
    """SQLite persistence layer for TeleFlix selected sources, catalog metadata, and watch progress."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS hub_config (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS hub_sources (
                    chat_id INTEGER PRIMARY KEY,
                    title TEXT NOT NULL,
                    chat_type TEXT NOT NULL,
                    username TEXT,
                    last_synced_msg_id INTEGER NOT NULL DEFAULT 0,
                    oldest_scanned_msg_id INTEGER NOT NULL DEFAULT 0,
                    added_at TEXT NOT NULL,
                    last_synced_at TEXT
                );

                CREATE TABLE IF NOT EXISTS hub_media (
                    chat_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL,
                    chat_name TEXT NOT NULL,
                    file_name TEXT NOT NULL,
                    clean_title TEXT NOT NULL,
                    release_year INTEGER,
                    quality TEXT,
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    file_size INTEGER NOT NULL,
                    mime_type TEXT NOT NULL,
                    resolved_mime_type TEXT NOT NULL,
                    upload_date TEXT NOT NULL,
                    duration_seconds REAL,
                    width INTEGER,
                    height INTEGER,
                    caption TEXT,
                    has_thumbnail INTEGER NOT NULL DEFAULT 0,
                    is_document INTEGER NOT NULL DEFAULT 0,
                    browser_playable INTEGER NOT NULL DEFAULT 1,
                    streaming_note TEXT,
                    watch_position_seconds REAL NOT NULL DEFAULT 0,
                    watch_duration_seconds REAL,
                    last_watched_at TEXT,
                    in_watchlist INTEGER NOT NULL DEFAULT 0,
                    poster_message_id INTEGER,
                    tmdb_id INTEGER,
                    tmdb_media_type TEXT,
                    tmdb_poster_url TEXT,
                    tmdb_backdrop_url TEXT,
                    tmdb_overview TEXT,
                    tmdb_rating REAL,
                    tmdb_genres_json TEXT NOT NULL DEFAULT '[]',
                    tmdb_checked INTEGER NOT NULL DEFAULT 0,
                    selected_audio_idx INTEGER NOT NULL DEFAULT 0,
                    selected_subtitle_idx INTEGER,
                    imdb_id TEXT,
                    imdb_rating REAL,
                    rt_score INTEGER,
                    rt_url TEXT,
                    ratings_checked_at TEXT,
                    PRIMARY KEY (chat_id, message_id)
                );

                CREATE INDEX IF NOT EXISTS idx_hub_media_upload ON hub_media(upload_date DESC);
                CREATE INDEX IF NOT EXISTS idx_hub_media_watched ON hub_media(last_watched_at DESC);
                """
            )
            # Safe schema migration for existing hub.db databases
            existing_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(hub_media)").fetchall()
            }
            migrations = {
                "poster_message_id": "INTEGER",
                "tmdb_id": "INTEGER",
                "tmdb_media_type": "TEXT",
                "tmdb_poster_url": "TEXT",
                "tmdb_backdrop_url": "TEXT",
                "tmdb_overview": "TEXT",
                "tmdb_rating": "REAL",
                "tmdb_genres_json": "TEXT NOT NULL DEFAULT '[]'",
                "tmdb_checked": "INTEGER NOT NULL DEFAULT 0",
                "selected_audio_idx": "INTEGER NOT NULL DEFAULT 0",
                "selected_subtitle_idx": "INTEGER",
                "imdb_id": "TEXT",
                "imdb_rating": "REAL",
                "rt_score": "INTEGER",
                "rt_url": "TEXT",
                "ratings_checked_at": "TEXT",
            }
            for col_name, col_def in migrations.items():
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE hub_media ADD COLUMN {col_name} {col_def}")
        try:
            os.chmod(self.db_path, 0o600)
        except OSError:
            pass

    def get_config(self, key: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM hub_config WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else None

    def set_config(self, key: str, value: str | None) -> None:
        with self._connect() as conn:
            if value is None or value == "":
                conn.execute("DELETE FROM hub_config WHERE key = ?", (key,))
            else:
                conn.execute(
                    """
                    INSERT INTO hub_config(key, value) VALUES(?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    (key, value),
                )

    def is_setup_completed(self) -> bool:
        return self.get_config("setup_completed") == "1"

    def mark_setup_completed(self, completed: bool = True) -> None:
        self.set_config("setup_completed", "1" if completed else "0")

    def list_sources(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT s.*, COUNT(m.message_id) AS item_count
                FROM hub_sources s
                LEFT JOIN hub_media m ON m.chat_id = s.chat_id
                GROUP BY s.chat_id
                ORDER BY s.added_at ASC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def get_source(self, chat_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM hub_sources WHERE chat_id = ?",
                (chat_id,),
            ).fetchone()
            return dict(row) if row else None

    def replace_sources(self, sources: list[dict[str, Any]]) -> tuple[list[int], list[int]]:
        """Replace configured hub sources.

        Returns `(added_chat_ids, removed_chat_ids)`. Automatically removes
        indexed media items belonging to deselected channels.
        """
        now = _utc_now_iso()
        desired_ids = [int(s["chat_id"]) for s in sources]

        with self._connect() as conn:
            existing_rows = conn.execute("SELECT chat_id FROM hub_sources").fetchall()
            existing_ids = {int(r["chat_id"]) for r in existing_rows}
            desired_set = set(desired_ids)

            removed_ids = sorted(existing_ids - desired_set)
            added_ids = [cid for cid in desired_ids if cid not in existing_ids]

            if removed_ids:
                placeholders = ",".join("?" for _ in removed_ids)
                conn.execute(f"DELETE FROM hub_media WHERE chat_id IN ({placeholders})", removed_ids)
                conn.execute(f"DELETE FROM hub_sources WHERE chat_id IN ({placeholders})", removed_ids)

            for src in sources:
                chat_type = src["chat_type"]
                if isinstance(chat_type, ChatType):
                    chat_type = chat_type.value
                conn.execute(
                    """
                    INSERT INTO hub_sources(chat_id, title, chat_type, username, added_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(chat_id) DO UPDATE SET
                        title = excluded.title,
                        chat_type = excluded.chat_type,
                        username = excluded.username
                    """,
                    (
                        int(src["chat_id"]),
                        src["title"],
                        str(chat_type),
                        src.get("username"),
                        now,
                    ),
                )

            conn.execute(
                """
                INSERT INTO hub_config(key, value) VALUES('setup_completed', '1')
                ON CONFLICT(key) DO UPDATE SET value = '1'
                """
            )

        return added_ids, removed_ids

    def update_source_sync_cursor(
        self,
        chat_id: int,
        *,
        last_synced_msg_id: int | None = None,
        oldest_scanned_msg_id: int | None = None,
    ) -> None:
        now = _utc_now_iso()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT last_synced_msg_id, oldest_scanned_msg_id FROM hub_sources WHERE chat_id = ?",
                (chat_id,),
            ).fetchone()
            if not row:
                return
            cur_last = int(row["last_synced_msg_id"])
            cur_oldest = int(row["oldest_scanned_msg_id"])

            new_last = max(cur_last, last_synced_msg_id) if last_synced_msg_id else cur_last
            if oldest_scanned_msg_id and oldest_scanned_msg_id > 0:
                new_oldest = (
                    min(cur_oldest, oldest_scanned_msg_id) if cur_oldest > 0 else oldest_scanned_msg_id
                )
            else:
                new_oldest = cur_oldest

            conn.execute(
                """
                UPDATE hub_sources
                SET last_synced_msg_id = ?, oldest_scanned_msg_id = ?, last_synced_at = ?
                WHERE chat_id = ?
                """,
                (new_last, new_oldest, now, chat_id),
            )

    def upsert_media_items(self, items: list[dict[str, Any]]) -> int:
        """Insert or refresh media metadata while preserving watch progress and watchlist state."""
        if not items:
            return 0
        normalized = [
            {
                "poster_message_id": None,
                **item,
            }
            for item in items
        ]
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO hub_media(
                    chat_id, message_id, chat_name, file_name, clean_title,
                    release_year, quality, tags_json, file_size, mime_type,
                    resolved_mime_type, upload_date, duration_seconds, width, height,
                    caption, has_thumbnail, is_document, browser_playable, streaming_note,
                    poster_message_id
                )
                VALUES (
                    :chat_id, :message_id, :chat_name, :file_name, :clean_title,
                    :release_year, :quality, :tags_json, :file_size, :mime_type,
                    :resolved_mime_type, :upload_date, :duration_seconds, :width, :height,
                    :caption, :has_thumbnail, :is_document, :browser_playable, :streaming_note,
                    :poster_message_id
                )
                ON CONFLICT(chat_id, message_id) DO UPDATE SET
                    chat_name = excluded.chat_name,
                    file_name = excluded.file_name,
                    -- A title TMDB found with the uploader's tag left out stays that way.
                    clean_title = CASE WHEN hub_media.file_name = excluded.file_name AND hub_media.tmdb_id IS NOT NULL
                        THEN hub_media.clean_title ELSE excluded.clean_title END,
                    release_year = excluded.release_year,
                    quality = excluded.quality,
                    tags_json = excluded.tags_json,
                    file_size = excluded.file_size,
                    mime_type = excluded.mime_type,
                    resolved_mime_type = excluded.resolved_mime_type,
                    upload_date = excluded.upload_date,
                    duration_seconds = excluded.duration_seconds,
                    width = excluded.width,
                    height = excluded.height,
                    caption = excluded.caption,
                    has_thumbnail = excluded.has_thumbnail,
                    is_document = excluded.is_document,
                    browser_playable = excluded.browser_playable,
                    streaming_note = excluded.streaming_note,
                    poster_message_id = COALESCE(excluded.poster_message_id, hub_media.poster_message_id)
                """,
                normalized,
            )
        return len(items)

    def update_tmdb_metadata(
        self,
        chat_id: int,
        message_id: int,
        *,
        tmdb_id: int | None,
        tmdb_media_type: str | None,
        tmdb_poster_url: str | None,
        tmdb_backdrop_url: str | None,
        tmdb_overview: str | None,
        tmdb_rating: float | None,
        tmdb_genres: list[str],
    ) -> None:
        with self._connect() as conn:
            # IMDb and Rotten Tomatoes ratings belong to the matched title: forget them if the match changes.
            # (SQLite evaluates every SET expression against the row as it was before this UPDATE.)
            conn.execute(
                """
                UPDATE hub_media
                SET imdb_id = CASE WHEN tmdb_id IS :tmdb_id AND tmdb_media_type IS :media_type THEN imdb_id END,
                    imdb_rating = CASE WHEN tmdb_id IS :tmdb_id AND tmdb_media_type IS :media_type THEN imdb_rating END,
                    rt_score = CASE WHEN tmdb_id IS :tmdb_id AND tmdb_media_type IS :media_type THEN rt_score END,
                    rt_url = CASE WHEN tmdb_id IS :tmdb_id AND tmdb_media_type IS :media_type THEN rt_url END,
                    ratings_checked_at = CASE WHEN tmdb_id IS :tmdb_id AND tmdb_media_type IS :media_type
                        THEN ratings_checked_at END,
                    tmdb_id = :tmdb_id,
                    tmdb_media_type = :media_type,
                    tmdb_poster_url = :poster_url,
                    tmdb_backdrop_url = :backdrop_url,
                    tmdb_overview = :overview,
                    tmdb_rating = :rating,
                    tmdb_genres_json = :genres_json,
                    tmdb_checked = 1
                WHERE chat_id = :chat_id AND message_id = :message_id
                """,
                {
                    "tmdb_id": tmdb_id,
                    "media_type": tmdb_media_type,
                    "poster_url": tmdb_poster_url,
                    "backdrop_url": tmdb_backdrop_url,
                    "overview": tmdb_overview,
                    "rating": tmdb_rating,
                    "genres_json": json.dumps(tmdb_genres),
                    "chat_id": chat_id,
                    "message_id": message_id,
                },
            )

    def update_ratings(
        self,
        keys: list[tuple[int, int]],
        *,
        imdb_id: str | None,
        imdb_rating: float | None,
        rt_score: int | None,
        rt_url: str | None,
    ) -> None:
        """Save IMDb and Rotten Tomatoes ratings for every copy of one title, and when they were checked."""
        if not keys:
            return
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.executemany(
                """
                UPDATE hub_media
                SET imdb_id = ?, imdb_rating = ?, rt_score = ?, rt_url = ?, ratings_checked_at = ?
                WHERE chat_id = ? AND message_id = ?
                """,
                [(imdb_id, imdb_rating, rt_score, rt_url, now, chat_id, message_id) for chat_id, message_id in keys],
            )

    def update_parsed_titles(self, updates: list[dict[str, Any]]) -> None:
        """Store titles read again from the file names. A changed title is looked up on TMDB again."""
        if not updates:
            return
        with self._connect() as conn:
            # (SQLite evaluates every SET expression against the row as it was before this UPDATE.)
            conn.executemany(
                """
                UPDATE hub_media
                SET tmdb_checked = CASE WHEN clean_title = :clean_title AND release_year IS :release_year
                        THEN tmdb_checked ELSE 0 END,
                    clean_title = :clean_title,
                    release_year = :release_year,
                    quality = :quality,
                    tags_json = :tags_json
                WHERE chat_id = :chat_id AND message_id = :message_id
                """,
                updates,
            )

    def set_clean_title(self, chat_id: int, message_id: int, clean_title: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE hub_media SET clean_title = ? WHERE chat_id = ? AND message_id = ?",
                (clean_title, chat_id, message_id),
            )

    def reset_tmdb_checks(self) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE hub_media SET tmdb_checked = 0 WHERE tmdb_id IS NULL")

    def get_media_item(self, chat_id: int, message_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM hub_media WHERE chat_id = ? AND message_id = ?",
                (chat_id, message_id),
            ).fetchone()
            if not row:
                return None
            return self._hydrate_row(row)

    @staticmethod
    def _hydrate_row(r: sqlite3.Row) -> dict[str, Any]:
        d = dict(r)
        d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
        d["tmdb_genres"] = json.loads(d.pop("tmdb_genres_json", "[]") or "[]")
        d["has_thumbnail"] = bool(d["has_thumbnail"])
        d["is_document"] = bool(d["is_document"])
        d["browser_playable"] = bool(d["browser_playable"])
        d["in_watchlist"] = bool(d["in_watchlist"])
        d["tmdb_checked"] = bool(d.get("tmdb_checked", 0))
        return d

    def delete_media_messages(self, chat_id: int | None, message_ids: list[int]) -> None:
        if not message_ids:
            return
        with self._connect() as conn:
            placeholders = ",".join("?" for _ in message_ids)
            if chat_id is not None:
                conn.execute(
                    f"DELETE FROM hub_media WHERE chat_id = ? AND message_id IN ({placeholders})",
                    [chat_id, *message_ids],
                )
            else:
                conn.execute(
                    f"DELETE FROM hub_media WHERE message_id IN ({placeholders})",
                    message_ids,
                )

    def list_media(
        self,
        *,
        chat_id: int | None = None,
        search: str | None = None,
        quality: str | None = None,
        watchlist_only: bool = False,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []

        if chat_id is not None:
            clauses.append("chat_id = ?")
            params.append(chat_id)
        if quality:
            clauses.append("LOWER(quality) = ?")
            params.append(quality.strip().lower())
        if watchlist_only:
            clauses.append("in_watchlist = 1")
        if search and search.strip():
            like = f"%{search.strip().lower()}%"
            clauses.append(
                "(LOWER(clean_title) LIKE ? OR LOWER(file_name) LIKE ? OR LOWER(COALESCE(caption, '')) LIKE ? OR LOWER(tags_json) LIKE ?)"
            )
            params.extend([like, like, like, like])

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM hub_media {where} ORDER BY upload_date DESC, message_id DESC"

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [self._hydrate_row(r) for r in rows]

    def update_watch_progress(
        self,
        chat_id: int,
        message_id: int,
        position_seconds: float,
        duration_seconds: float | None = None,
    ) -> bool:
        now = _utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE hub_media
                SET watch_position_seconds = ?,
                    watch_duration_seconds = COALESCE(?, watch_duration_seconds, duration_seconds),
                    last_watched_at = ?
                WHERE chat_id = ? AND message_id = ?
                """,
                (max(0.0, position_seconds), duration_seconds, now, chat_id, message_id),
            )
            return cur.rowcount > 0

    def set_watchlist(self, chat_id: int, message_id: int, in_watchlist: bool) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE hub_media SET in_watchlist = ? WHERE chat_id = ? AND message_id = ?",
                (1 if in_watchlist else 0, chat_id, message_id),
            )
            return cur.rowcount > 0

    def update_track_preferences(
        self,
        chat_id: int,
        message_id: int,
        *,
        audio_idx: int | None = None,
        subtitle_idx: int | None = None,
    ) -> bool:
        updates: list[str] = []
        params: list[Any] = []
        if audio_idx is not None:
            updates.append("selected_audio_idx = ?")
            params.append(audio_idx)
        if subtitle_idx is not None:
            updates.append("selected_subtitle_idx = ?")
            params.append(subtitle_idx)
        if not updates:
            return True
        params.extend([chat_id, message_id])
        with self._connect() as conn:
            cur = conn.execute(
                f"UPDATE hub_media SET {', '.join(updates)} WHERE chat_id = ? AND message_id = ?",
                params,
            )
            return cur.rowcount > 0

    def clear_all(self) -> None:
        """Forget the library and its settings (on sign-out). The page's language is kept."""
        placeholders = ", ".join("?" for _ in KEPT_ON_SIGN_OUT)
        with self._connect() as conn:
            conn.execute("DELETE FROM hub_media")
            conn.execute("DELETE FROM hub_sources")
            conn.execute(f"DELETE FROM hub_config WHERE key NOT IN ({placeholders})", KEPT_ON_SIGN_OUT)
