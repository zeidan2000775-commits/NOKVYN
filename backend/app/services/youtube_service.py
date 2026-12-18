"""Official Google OAuth 2.0 & YouTube Data API v3 Service — 100% policy compliant."""

from __future__ import annotations

import json
import re
import time
import urllib.parse
from typing import Any

import httpx

from ..core.config import get_google_config
from ..core.database import db_session, log_audit, utc_now
from ..core.security import decrypt_text, encrypt_text

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"
YOUTUBE_API_BASE = "https://www.googleapis.com/youtube/v3"
YOUTUBE_OEMBED_URL = "https://www.youtube.com/oembed"

OAUTH_SCOPES = [
    "openid",
    "email",
    "profile",
    "https://www.googleapis.com/auth/youtube.readonly",
]

YT_ID_PATTERNS = [
    re.compile(r"(?:v=|\/embed\/|\/shorts\/|youtu\.be\/)([A-Za-z0-9_-]{11})"),
    re.compile(r"^([A-Za-z0-9_-]{11})$"),
]

CHAPTER_PATTERN = re.compile(
    r"(?:^|\n)\s*(?:(\d{1,2}):)?(\d{1,2}):(\d{2})\s*[-–—:|]?\s*(.+?)(?=\n|$)"
)


def extract_youtube_id(raw: str) -> str | None:
    text = (raw or "").strip()
    for pat in YT_ID_PATTERNS:
        m = pat.search(text)
        if m:
            return m.group(1)
    return None


def parse_iso8601_duration(duration: str) -> int:
    """Convert ISO-8601 duration like PT1H23M45S into total seconds."""
    if not duration:
        return 0
    m = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", duration)
    if not m:
        return 0
    hours = int(m.group(1) or 0)
    minutes = int(m.group(2) or 0)
    seconds = int(m.group(3) or 0)
    return hours * 3600 + minutes * 60 + seconds


def extract_chapters_from_text(text: str) -> list[dict[str, Any]]:
    """Extract timestamped chapters from a video description or transcript."""
    if not text:
        return []
    chapters: list[dict[str, Any]] = []
    seen: set[int] = set()
    for match in CHAPTER_PATTERN.finditer(text):
        h = int(match.group(1) or 0)
        m = int(match.group(2) or 0)
        s = int(match.group(3) or 0)
        title = match.group(4).strip()[:120]
        total = h * 3600 + m * 60 + s
        if title and total not in seen:
            seen.add(total)
            chapters.append({"time": total, "title": title})
    chapters.sort(key=lambda x: x["time"])
    return chapters[:40]


def get_oauth_status() -> dict[str, Any]:
    cfg = get_google_config()
    configured = bool(cfg["client_id"] and cfg["client_secret"])
    api_key_configured = bool(cfg["youtube_api_key"])
    with db_session() as conn:
        row = conn.execute(
            "SELECT google_email, google_name, channel_id, scope, expires_at, updated_at "
            "FROM oauth_tokens WHERE provider = 'google'"
        ).fetchone()
    return {
        "oauth_configured": configured,
        "youtube_api_key_configured": api_key_configured,
        "connected": bool(row),
        "google_email": row["google_email"] if row else "",
        "google_name": row["google_name"] if row else "",
        "channel_id": row["channel_id"] if row else "",
        "redirect_uri": cfg["redirect_uri"],
        "updated_at": row["updated_at"] if row else None,
    }


def build_google_auth_url(state_token: str) -> str:
    cfg = get_google_config()
    if not cfg["client_id"] or not cfg["client_secret"]:
        raise ValueError("GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET must be set in .env")
    params = {
        "client_id": cfg["client_id"],
        "redirect_uri": cfg["redirect_uri"],
        "response_type": "code",
        "scope": " ".join(OAUTH_SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state_token,
    }
    return f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}"


async def exchange_code_for_tokens(code: str) -> dict[str, Any]:
    cfg = get_google_config()
    if not cfg["client_id"] or not cfg["client_secret"]:
        raise ValueError("Google OAuth credentials are not configured in .env")

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": cfg["client_id"],
                "client_secret": cfg["client_secret"],
                "redirect_uri": cfg["redirect_uri"],
                "grant_type": "authorization_code",
            },
        )
        resp.raise_for_status()
        tok = resp.json()

        access_token = tok["access_token"]
        refresh_token = tok.get("refresh_token")
        expires_at = int(time.time()) + int(tok.get("expires_in", 3600)) - 60

        user_email = ""
        user_name = ""
        channel_id = ""
        try:
            u_resp = await client.get(
                GOOGLE_USERINFO_URL,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if u_resp.status_code == 200:
                u = u_resp.json()
                user_email = u.get("email", "")
                user_name = u.get("name", "")
        except Exception:
            pass

        try:
            c_resp = await client.get(
                f"{YOUTUBE_API_BASE}/channels",
                params={"part": "id", "mine": "true"},
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if c_resp.status_code == 200:
                items = c_resp.json().get("items", [])
                if items:
                    channel_id = items[0].get("id", "")
        except Exception:
            pass

    with db_session() as conn:
        existing = conn.execute(
            "SELECT refresh_token_enc FROM oauth_tokens WHERE provider='google'"
        ).fetchone()
        refresh_enc = (
            encrypt_text(refresh_token)
            if refresh_token
            else (existing["refresh_token_enc"] if existing else None)
        )
        conn.execute(
            """
            INSERT INTO oauth_tokens
                (provider, access_token_enc, refresh_token_enc, token_type, scope,
                 expires_at, google_email, google_name, channel_id, updated_at)
            VALUES ('google', ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(provider) DO UPDATE SET
                access_token_enc=excluded.access_token_enc,
                refresh_token_enc=COALESCE(excluded.refresh_token_enc, oauth_tokens.refresh_token_enc),
                scope=excluded.scope,
                expires_at=excluded.expires_at,
                google_email=excluded.google_email,
                google_name=excluded.google_name,
                channel_id=excluded.channel_id,
                updated_at=excluded.updated_at
            """,
            (
                encrypt_text(access_token),
                refresh_enc,
                tok.get("token_type", "Bearer"),
                tok.get("scope", ""),
                expires_at,
                user_email,
                user_name,
                channel_id,
                utc_now(),
            ),
        )
        log_audit(conn, "oauth_connected", f"Connected Google account {user_email}")

    return get_oauth_status()


async def get_valid_access_token() -> str | None:
    with db_session() as conn:
        row = conn.execute(
            "SELECT access_token_enc, refresh_token_enc, expires_at FROM oauth_tokens WHERE provider='google'"
        ).fetchone()
    if not row:
        return None
    if int(row["expires_at"] or 0) > int(time.time()):
        return decrypt_text(row["access_token_enc"])
    if not row["refresh_token_enc"]:
        return None

    cfg = get_google_config()
    if not cfg["client_id"] or not cfg["client_secret"]:
        return None

    refresh_token = decrypt_text(row["refresh_token_enc"])
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "client_id": cfg["client_id"],
                "client_secret": cfg["client_secret"],
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
        if resp.status_code != 200:
            return None
        tok = resp.json()
        new_access = tok["access_token"]
        expires_at = int(time.time()) + int(tok.get("expires_in", 3600)) - 60

    with db_session() as conn:
        conn.execute(
            "UPDATE oauth_tokens SET access_token_enc=?, expires_at=?, updated_at=? WHERE provider='google'",
            (encrypt_text(new_access), expires_at, utc_now()),
        )
    return new_access


def disconnect_google() -> None:
    with db_session() as conn:
        conn.execute("DELETE FROM oauth_tokens WHERE provider='google'")
        log_audit(conn, "oauth_disconnected", "Disconnected Google OAuth tokens")


async def _yt_get(endpoint: str, params: dict[str, Any], require_oauth: bool = False) -> dict[str, Any]:
    token = await get_valid_access_token()
    cfg = get_google_config()
    headers: dict[str, str] = {}
    req_params = dict(params)

    if token:
        headers["Authorization"] = f"Bearer {token}"
    elif not require_oauth and cfg["youtube_api_key"]:
        req_params["key"] = cfg["youtube_api_key"]
    else:
        raise PermissionError(
            "YouTube API requires either Google OAuth connection or YOUTUBE_API_KEY in .env"
        )

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(f"{YOUTUBE_API_BASE}/{endpoint}", params=req_params, headers=headers)
        if resp.status_code == 401:
            raise PermissionError("Google OAuth token expired or unauthorized. Please reconnect.")
        resp.raise_for_status()
        return resp.json()


async def search_youtube_videos(
    query: str,
    max_results: int = 12,
    order: str = "relevance",
    video_duration: str = "any",
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {
        "part": "snippet",
        "type": "video",
        "q": query,
        "maxResults": max(1, min(max_results, 25)),
        "order": order,
    }
    if video_duration in {"short", "medium", "long"}:
        params["videoDuration"] = video_duration

    data = await _yt_get("search", params, require_oauth=False)
    items = data.get("items", [])
    ids = [it["id"]["videoId"] for it in items if it.get("id", {}).get("videoId")]
    durations: dict[str, int] = {}
    if ids:
        try:
            details = await _yt_get(
                "videos",
                {"part": "contentDetails", "id": ",".join(ids)},
                require_oauth=False,
            )
            for d_item in details.get("items", []):
                durations[d_item["id"]] = parse_iso8601_duration(
                    d_item.get("contentDetails", {}).get("duration", "")
                )
        except Exception:
            pass

    results = []
    for it in items:
        vid = it.get("id", {}).get("videoId")
        if not vid:
            continue
        sn = it.get("snippet", {})
        thumbs = sn.get("thumbnails", {})
        thumb = (
            thumbs.get("high", {}).get("url")
            or thumbs.get("medium", {}).get("url")
            or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
        )
        results.append({
            "video_id": vid,
            "title": sn.get("title", ""),
            "channel_id": sn.get("channelId", ""),
            "channel_title": sn.get("channelTitle", ""),
            "description": sn.get("description", ""),
            "thumbnail_url": thumb,
            "duration_seconds": durations.get(vid, 0),
            "published_at": sn.get("publishedAt", ""),
            "source_type": "youtube_api",
        })
    return results


async def fetch_video_metadata(video_id: str) -> dict[str, Any]:
    """Fetch official metadata via YouTube Data API v3, falling back to official YouTube oEmbed."""
    try:
        data = await _yt_get(
            "videos",
            {"part": "snippet,contentDetails", "id": video_id},
            require_oauth=False,
        )
        items = data.get("items", [])
        if items:
            it = items[0]
            sn = it.get("snippet", {})
            thumbs = sn.get("thumbnails", {})
            thumb = (
                thumbs.get("maxres", {}).get("url")
                or thumbs.get("high", {}).get("url")
                or f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
            )
            desc = sn.get("description", "")
            return {
                "video_id": video_id,
                "title": sn.get("title", f"YouTube Video {video_id}"),
                "channel_id": sn.get("channelId", ""),
                "channel_title": sn.get("channelTitle", ""),
                "description": desc,
                "thumbnail_url": thumb,
                "duration_seconds": parse_iso8601_duration(
                    it.get("contentDetails", {}).get("duration", "")
                ),
                "published_at": sn.get("publishedAt", ""),
                "chapters": extract_chapters_from_text(desc),
                "source_type": "youtube_api",
            }
    except Exception:
        pass

    # Official YouTube oEmbed fallback (requires no API key, strictly official)
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(
                YOUTUBE_OEMBED_URL,
                params={"url": f"https://www.youtube.com/watch?v={video_id}", "format": "json"},
            )
            if resp.status_code == 200:
                oe = resp.json()
                return {
                    "video_id": video_id,
                    "title": oe.get("title", f"YouTube Video {video_id}"),
                    "channel_id": "",
                    "channel_title": oe.get("author_name", ""),
                    "description": "",
                    "thumbnail_url": oe.get(
                        "thumbnail_url", f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
                    ),
                    "duration_seconds": 0,
                    "published_at": "",
                    "chapters": [],
                    "source_type": "manual_url",
                }
    except Exception:
        pass

    return {
        "video_id": video_id,
        "title": f"فيديو يوتيوب ({video_id})",
        "channel_id": "",
        "channel_title": "YouTube",
        "description": "",
        "thumbnail_url": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
        "duration_seconds": 0,
        "published_at": "",
        "chapters": [],
        "source_type": "manual_url",
    }


async def sync_youtube_subscriptions() -> list[dict[str, Any]]:
    data = await _yt_get(
        "subscriptions",
        {"part": "snippet", "mine": "true", "maxResults": 50},
        require_oauth=True,
    )
    synced = []
    now = utc_now()
    with db_session() as conn:
        for it in data.get("items", []):
            sn = it.get("snippet", {})
            ch_id = sn.get("resourceId", {}).get("channelId")
            if not ch_id:
                continue
            thumb = sn.get("thumbnails", {}).get("medium", {}).get("url", "")
            conn.execute(
                """
                INSERT INTO subscriptions (channel_id, title, thumbnail_url, description, synced_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(channel_id) DO UPDATE SET
                    title=excluded.title,
                    thumbnail_url=excluded.thumbnail_url,
                    description=excluded.description,
                    synced_at=excluded.synced_at
                """,
                (ch_id, sn.get("title", ""), thumb, sn.get("description", ""), now),
            )
            synced.append({"channel_id": ch_id, "title": sn.get("title", ""), "thumbnail_url": thumb})
        log_audit(conn, "youtube_sync_subscriptions", f"Synced {len(synced)} subscriptions")
    return synced


async def sync_youtube_playlists() -> list[dict[str, Any]]:
    data = await _yt_get(
        "playlists",
        {"part": "snippet", "mine": "true", "maxResults": 50},
        require_oauth=True,
    )
    synced = []
    now = utc_now()
    with db_session() as conn:
        for it in data.get("items", []):
            yt_pid = it.get("id")
            sn = it.get("snippet", {})
            if not yt_pid:
                continue
            existing = conn.execute(
                "SELECT id FROM playlists WHERE youtube_playlist_id=?", (yt_pid,)
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE playlists SET name=?, description=? WHERE id=?",
                    (sn.get("title", ""), sn.get("description", ""), existing["id"]),
                )
            else:
                conn.execute(
                    "INSERT INTO playlists (youtube_playlist_id, name, description, is_smart, created_at) "
                    "VALUES (?, ?, ?, 0, ?)",
                    (yt_pid, sn.get("title", ""), sn.get("description", ""), now),
                )
            synced.append({"youtube_playlist_id": yt_pid, "name": sn.get("title", "")})
        log_audit(conn, "youtube_sync_playlists", f"Synced {len(synced)} playlists")
    return synced
