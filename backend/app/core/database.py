"""NOKVYN SQLite Database Layer — Local-first private relational store."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from .config import DB_PATH


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


@contextmanager
def db_session(db_path: Path = DB_PATH) -> Iterator[sqlite3.Connection]:
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS owner_profile (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    display_name TEXT NOT NULL DEFAULT 'المالك',
    password_hash TEXT NOT NULL,
    dashboard_pin_hash TEXT NOT NULL,
    vault_pin_hash TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'ar',
    daily_budget_minutes INTEGER NOT NULL DEFAULT 90,
    zero_feed_mode INTEGER NOT NULL DEFAULT 0,
    ambient_glow INTEGER NOT NULL DEFAULT 1,
    default_speed REAL NOT NULL DEFAULT 1.0,
    blocked_keywords TEXT NOT NULL DEFAULT '[]',
    preferences_json TEXT NOT NULL DEFAULT '{}',
    biometric_credential_id TEXT DEFAULT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS oauth_tokens (
    provider TEXT PRIMARY KEY,
    access_token_enc TEXT NOT NULL,
    refresh_token_enc TEXT DEFAULT NULL,
    token_type TEXT DEFAULT 'Bearer',
    scope TEXT DEFAULT '',
    expires_at INTEGER DEFAULT 0,
    google_email TEXT DEFAULT '',
    google_name TEXT DEFAULT '',
    channel_id TEXT DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS folders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    color TEXT NOT NULL DEFAULT '#D9A441',
    is_vault INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS videos (
    video_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    channel_id TEXT DEFAULT '',
    channel_title TEXT DEFAULT '',
    description TEXT DEFAULT '',
    thumbnail_url TEXT DEFAULT '',
    duration_seconds INTEGER NOT NULL DEFAULT 0,
    published_at TEXT DEFAULT '',
    topic TEXT DEFAULT 'عام',
    tags_json TEXT NOT NULL DEFAULT '[]',
    folder_id INTEGER DEFAULT NULL REFERENCES folders(id) ON DELETE SET NULL,
    is_favorite INTEGER NOT NULL DEFAULT 0,
    is_watch_later INTEGER NOT NULL DEFAULT 0,
    is_archived INTEGER NOT NULL DEFAULT 0,
    is_vault INTEGER NOT NULL DEFAULT 0,
    is_watched INTEGER NOT NULL DEFAULT 0,
    resume_seconds INTEGER NOT NULL DEFAULT 0,
    total_watched_seconds INTEGER NOT NULL DEFAULT 0,
    rating_utility INTEGER NOT NULL DEFAULT 0,
    rating_depth INTEGER NOT NULL DEFAULT 0,
    rating_rewatch INTEGER NOT NULL DEFAULT 0,
    transcript_text TEXT DEFAULT '',
    chapters_json TEXT NOT NULL DEFAULT '[]',
    source_type TEXT NOT NULL DEFAULT 'manual_url',
    added_at TEXT NOT NULL,
    last_watched_at TEXT DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS watch_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id TEXT NOT NULL REFERENCES videos(video_id) ON DELETE CASCADE,
    duration_seconds INTEGER NOT NULL DEFAULT 0,
    speed_used REAL NOT NULL DEFAULT 1.0,
    topic TEXT DEFAULT 'عام',
    channel_title TEXT DEFAULT '',
    started_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS playlists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    youtube_playlist_id TEXT DEFAULT NULL,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    is_smart INTEGER NOT NULL DEFAULT 0,
    smart_rules_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS playlist_items (
    playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    video_id TEXT NOT NULL REFERENCES videos(video_id) ON DELETE CASCADE,
    position INTEGER NOT NULL DEFAULT 0,
    added_at TEXT NOT NULL,
    PRIMARY KEY (playlist_id, video_id)
);

CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id TEXT NOT NULL REFERENCES videos(video_id) ON DELETE CASCADE,
    timestamp_seconds INTEGER NOT NULL DEFAULT 0,
    content TEXT NOT NULL,
    note_type TEXT NOT NULL DEFAULT 'note',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS flashcards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id TEXT NOT NULL REFERENCES videos(video_id) ON DELETE CASCADE,
    front TEXT NOT NULL,
    back TEXT NOT NULL,
    timestamp_seconds INTEGER NOT NULL DEFAULT 0,
    mastery_level INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS subscriptions (
    channel_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    thumbnail_url TEXT DEFAULT '',
    description TEXT DEFAULT '',
    custom_category TEXT DEFAULT 'عام',
    muted_until TEXT DEFAULT NULL,
    synced_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_insights (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id TEXT DEFAULT NULL REFERENCES videos(video_id) ON DELETE CASCADE,
    insight_type TEXT NOT NULL,
    prompt TEXT DEFAULT '',
    response_json TEXT NOT NULL,
    engine_mode TEXT NOT NULL DEFAULT 'local_nlp',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL,
    detail TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_videos_topic ON videos(topic);
CREATE INDEX IF NOT EXISTS idx_videos_last_watched ON videos(last_watched_at);
CREATE INDEX IF NOT EXISTS idx_sessions_started ON watch_sessions(started_at);
CREATE INDEX IF NOT EXISTS idx_notes_video ON notes(video_id);
"""


def init_db(db_path: Path = DB_PATH) -> None:
    with db_session(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        # Ensure default starter folders exist (no fake videos — only empty organizational containers)
        now = utc_now()
        default_folders = [
            ("التعلم العميق", "#38BDF8", 0),
            ("الأبحاث والتقنية", "#D9A441", 0),
            ("الوثائقيات", "#10B981", 0),
            ("الخزنة الخاصة", "#F43F5E", 1),
        ]
        for name, color, is_vault in default_folders:
            conn.execute(
                "INSERT OR IGNORE INTO folders (name, color, is_vault, created_at) VALUES (?, ?, ?, ?)",
                (name, color, is_vault, now),
            )


def log_audit(conn: sqlite3.Connection, event_type: str, detail: str) -> None:
    conn.execute(
        "INSERT INTO audit_logs (event_type, detail, created_at) VALUES (?, ?, ?)",
        (event_type, detail, utc_now()),
    )


def row_to_video(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
    d["chapters"] = json.loads(d.pop("chapters_json", "[]") or "[]")
    for flag in ("is_favorite", "is_watch_later", "is_archived", "is_vault", "is_watched"):
        d[flag] = bool(d.get(flag, 0))
    return d
