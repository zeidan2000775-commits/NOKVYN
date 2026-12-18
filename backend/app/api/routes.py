"""NOKVYN REST API Routes — Complete single-owner private video intelligence API."""

from __future__ import annotations

import json
import secrets
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import PlainTextResponse, RedirectResponse
from pydantic import BaseModel, Field

from ..core.database import db_session, init_db, log_audit, row_to_video, utc_now
from ..core.security import (
    ELEVATED_TTL_SECONDS,
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    auth_rate_limiter,
    create_signed_token,
    decrypt_with_passphrase,
    encrypt_with_passphrase,
    hash_secret,
    verify_secret,
    verify_signed_token,
)
from ..services.ai_service import analyze_video_with_core_ai, get_ai_status, infer_topic
from ..services.youtube_service import (
    build_google_auth_url,
    disconnect_google,
    exchange_code_for_tokens,
    extract_chapters_from_text,
    extract_youtube_id,
    fetch_video_metadata,
    get_oauth_status,
    search_youtube_videos,
    sync_youtube_playlists,
    sync_youtube_subscriptions,
)

router = APIRouter(prefix="/api")
DASHBOARD_COOKIE = "nokvyn_dash"
VAULT_COOKIE = "nokvyn_vault"
OAUTH_STATE_COOKIE = "nokvyn_oauth_state"


# ---------- Pydantic Models ----------

class SetupRequest(BaseModel):
    display_name: str = Field(default="المالك", min_length=1, max_length=60)
    password: str = Field(min_length=6, max_length=128)
    dashboard_pin: str = Field(min_length=4, max_length=12)
    vault_pin: str = Field(min_length=4, max_length=12)
    language: str = Field(default="ar", pattern="^(ar|en)$")


class LoginRequest(BaseModel):
    password: str = Field(min_length=1, max_length=128)


class PinRequest(BaseModel):
    pin: str = Field(min_length=4, max_length=12)


class SettingsUpdate(BaseModel):
    display_name: str | None = None
    language: str | None = None
    daily_budget_minutes: int | None = Field(default=None, ge=10, le=720)
    zero_feed_mode: bool | None = None
    ambient_glow: bool | None = None
    default_speed: float | None = Field(default=None, ge=0.25, le=3.0)
    blocked_keywords: list[str] | None = None


class VideoImportRequest(BaseModel):
    url_or_id: str = Field(min_length=4, max_length=300)
    title: str | None = None
    channel_title: str | None = None
    description: str | None = None
    duration_seconds: int | None = Field(default=None, ge=0)
    topic: str | None = None
    tags: list[str] = Field(default_factory=list)
    folder_id: int | None = None
    is_watch_later: bool = False
    is_favorite: bool = False
    is_vault: bool = False
    transcript_text: str = ""


class VideoUpdateRequest(BaseModel):
    title: str | None = None
    topic: str | None = None
    tags: list[str] | None = None
    folder_id: int | None = None
    clear_folder: bool = False
    is_favorite: bool | None = None
    is_watch_later: bool | None = None
    is_archived: bool | None = None
    is_vault: bool | None = None
    is_watched: bool | None = None
    transcript_text: str | None = None
    rating_utility: int | None = Field(default=None, ge=0, le=5)
    rating_depth: int | None = Field(default=None, ge=0, le=5)
    rating_rewatch: int | None = Field(default=None, ge=0, le=5)


class ProgressRequest(BaseModel):
    resume_seconds: int = Field(ge=0)
    watched_delta_seconds: int = Field(default=0, ge=0, le=36000)
    speed_used: float = Field(default=1.0, ge=0.25, le=3.0)
    completed: bool = False


class FolderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    color: str = Field(default="#D9A441", max_length=20)
    is_vault: bool = False


class PlaylistCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = ""
    is_smart: bool = False
    smart_rules: dict[str, Any] = Field(default_factory=dict)


class PlaylistItemAdd(BaseModel):
    video_id: str


class NoteCreate(BaseModel):
    video_id: str
    timestamp_seconds: int = Field(default=0, ge=0)
    content: str = Field(min_length=1, max_length=4000)
    note_type: str = Field(default="note", pattern="^(note|quote|idea)$")


class FlashcardCreate(BaseModel):
    video_id: str
    front: str = Field(min_length=1, max_length=500)
    back: str = Field(min_length=1, max_length=1000)
    timestamp_seconds: int = Field(default=0, ge=0)


class FlashcardUpdate(BaseModel):
    mastery_level: int = Field(ge=0, le=5)


class SubscriptionCreate(BaseModel):
    channel_id: str = Field(min_length=2, max_length=120)
    title: str = Field(min_length=1, max_length=120)
    thumbnail_url: str = ""
    description: str = ""
    custom_category: str = "عام"


class AIAnalyzeRequest(BaseModel):
    video_id: str
    task: str = Field(default="summary", pattern="^(summary|timeline|terms|flashcards|qa)$")
    question: str = ""
    save_flashcards: bool = False


class ExportRequest(BaseModel):
    encrypted: bool = False
    passphrase: str = ""


class RestoreRequest(BaseModel):
    data: str
    passphrase: str = ""


class WipeRequest(BaseModel):
    password: str = Field(min_length=1)


# ---------- Auth Dependencies ----------

def _get_owner_row():
    with db_session() as conn:
        return conn.execute("SELECT * FROM owner_profile WHERE id = 1").fetchone()


def require_auth(request: Request) -> dict[str, Any]:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    claims = verify_signed_token(token)
    if not claims or claims.get("sub") != "owner":
        raise HTTPException(status_code=401, detail="يرجى تسجيل الدخول أولاً.")
    return claims


def require_dashboard_unlock(request: Request, _: dict = Depends(require_auth)) -> dict[str, Any]:
    token = request.cookies.get(DASHBOARD_COOKIE)
    claims = verify_signed_token(token)
    if not claims or claims.get("scope") != "dashboard":
        raise HTTPException(status_code=403, detail="لوحة التحكم الشخصية مقفلة. أدخل رمز PIN أولاً.")
    return claims


def _is_vault_unlocked(request: Request) -> bool:
    claims = verify_signed_token(request.cookies.get(VAULT_COOKIE))
    return bool(claims and claims.get("scope") == "vault")


def _set_cookie(response: Response, name: str, value: str, max_age: int) -> None:
    response.set_cookie(
        key=name,
        value=value,
        httponly=True,
        samesite="lax",
        max_age=max_age,
        path="/",
    )


# ---------- Health & Auth Endpoints ----------

@router.get("/health")
def health_check():
    return {"status": "ok", "app": "NOKVYN", "version": "1.0.0", "time": utc_now()}


@router.get("/auth/status")
def auth_status(request: Request):
    owner = _get_owner_row()
    session_claims = verify_signed_token(request.cookies.get(SESSION_COOKIE_NAME))
    authenticated = bool(owner and session_claims and session_claims.get("sub") == "owner")
    dash_claims = verify_signed_token(request.cookies.get(DASHBOARD_COOKIE))
    return {
        "initialized": bool(owner),
        "authenticated": authenticated,
        "dashboard_unlocked": bool(authenticated and dash_claims and dash_claims.get("scope") == "dashboard"),
        "vault_unlocked": bool(authenticated and _is_vault_unlocked(request)),
        "display_name": owner["display_name"] if (owner and authenticated) else None,
        "language": owner["language"] if owner else "ar",
    }


@router.post("/auth/setup")
def setup_owner(payload: SetupRequest, response: Response):
    if _get_owner_row():
        raise HTTPException(status_code=409, detail="الحساب الشخصي مُعد مسبقاً.")
    now = utc_now()
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO owner_profile
                (id, display_name, password_hash, dashboard_pin_hash, vault_pin_hash,
                 language, created_at, updated_at)
            VALUES (1, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.display_name.strip(),
                hash_secret(payload.password),
                hash_secret(payload.dashboard_pin),
                hash_secret(payload.vault_pin),
                payload.language,
                now,
                now,
            ),
        )
        log_audit(conn, "owner_setup", "Initialized private single-owner account")
    token = create_signed_token({"sub": "owner"}, SESSION_TTL_SECONDS)
    _set_cookie(response, SESSION_COOKIE_NAME, token, SESSION_TTL_SECONDS)
    return {"ok": True, "display_name": payload.display_name.strip(), "language": payload.language}


@router.post("/auth/login")
def login(payload: LoginRequest, request: Request, response: Response):
    client_ip = request.client.host if request.client else "local"
    if not auth_rate_limiter.check_and_record(f"login:{client_ip}"):
        raise HTTPException(status_code=429, detail="محاولات كثيرة جداً. انتظر بضع دقائق.")
    owner = _get_owner_row()
    if not owner:
        raise HTTPException(status_code=400, detail="لم يتم إعداد الحساب بعد.")
    if not verify_secret(payload.password, owner["password_hash"]):
        raise HTTPException(status_code=401, detail="كلمة المرور غير صحيحة.")
    auth_rate_limiter.reset(f"login:{client_ip}")
    token = create_signed_token({"sub": "owner"}, SESSION_TTL_SECONDS)
    _set_cookie(response, SESSION_COOKIE_NAME, token, SESSION_TTL_SECONDS)
    with db_session() as conn:
        log_audit(conn, "login_success", f"Owner logged in from {client_ip}")
    return {"ok": True, "display_name": owner["display_name"], "language": owner["language"]}


@router.post("/auth/logout")
def logout(response: Response):
    for cookie in (SESSION_COOKIE_NAME, DASHBOARD_COOKIE, VAULT_COOKIE):
        response.delete_cookie(cookie, path="/")
    return {"ok": True}


@router.post("/auth/unlock-dashboard")
def unlock_dashboard(payload: PinRequest, request: Request, response: Response, _: dict = Depends(require_auth)):
    client_ip = request.client.host if request.client else "local"
    if not auth_rate_limiter.check_and_record(f"dash:{client_ip}"):
        raise HTTPException(status_code=429, detail="تم تجاوز عدد محاولات رمز PIN.")
    owner = _get_owner_row()
    if not owner or not verify_secret(payload.pin, owner["dashboard_pin_hash"]):
        raise HTTPException(status_code=403, detail="رمز PIN للوحة التحكم غير صحيح.")
    auth_rate_limiter.reset(f"dash:{client_ip}")
    tok = create_signed_token({"sub": "owner", "scope": "dashboard"}, ELEVATED_TTL_SECONDS)
    _set_cookie(response, DASHBOARD_COOKIE, tok, ELEVATED_TTL_SECONDS)
    return {"ok": True, "dashboard_unlocked": True}


@router.post("/auth/unlock-vault")
def unlock_vault(payload: PinRequest, request: Request, response: Response, _: dict = Depends(require_auth)):
    client_ip = request.client.host if request.client else "local"
    if not auth_rate_limiter.check_and_record(f"vault:{client_ip}"):
        raise HTTPException(status_code=429, detail="تم تجاوز عدد محاولات رمز الخزنة.")
    owner = _get_owner_row()
    if not owner or not verify_secret(payload.pin, owner["vault_pin_hash"]):
        raise HTTPException(status_code=403, detail="رمز الخزنة الخاصة غير صحيح.")
    auth_rate_limiter.reset(f"vault:{client_ip}")
    tok = create_signed_token({"sub": "owner", "scope": "vault"}, ELEVATED_TTL_SECONDS)
    _set_cookie(response, VAULT_COOKIE, tok, ELEVATED_TTL_SECONDS)
    return {"ok": True, "vault_unlocked": True}


# ---------- Settings ----------

@router.get("/settings")
def get_settings(_: dict = Depends(require_auth)):
    owner = _get_owner_row()
    return {
        "display_name": owner["display_name"],
        "language": owner["language"],
        "daily_budget_minutes": owner["daily_budget_minutes"],
        "zero_feed_mode": bool(owner["zero_feed_mode"]),
        "ambient_glow": bool(owner["ambient_glow"]),
        "default_speed": owner["default_speed"],
        "blocked_keywords": json.loads(owner["blocked_keywords"] or "[]"),
        "google_oauth": get_oauth_status(),
        "core_ai": get_ai_status(),
    }


@router.put("/settings")
def update_settings(payload: SettingsUpdate, _: dict = Depends(require_auth)):
    fields = []
    values: list[Any] = []
    if payload.display_name is not None:
        fields.append("display_name=?")
        values.append(payload.display_name.strip())
    if payload.language in ("ar", "en"):
        fields.append("language=?")
        values.append(payload.language)
    if payload.daily_budget_minutes is not None:
        fields.append("daily_budget_minutes=?")
        values.append(payload.daily_budget_minutes)
    if payload.zero_feed_mode is not None:
        fields.append("zero_feed_mode=?")
        values.append(1 if payload.zero_feed_mode else 0)
    if payload.ambient_glow is not None:
        fields.append("ambient_glow=?")
        values.append(1 if payload.ambient_glow else 0)
    if payload.default_speed is not None:
        fields.append("default_speed=?")
        values.append(payload.default_speed)
    if payload.blocked_keywords is not None:
        clean_kws = [k.strip() for k in payload.blocked_keywords if k.strip()]
        fields.append("blocked_keywords=?")
        values.append(json.dumps(clean_kws, ensure_ascii=False))
    if fields:
        fields.append("updated_at=?")
        values.append(utc_now())
        with db_session() as conn:
            conn.execute(f"UPDATE owner_profile SET {', '.join(fields)} WHERE id=1", values)
    return get_settings(_)


# ---------- Official Google OAuth & YouTube ----------

@router.get("/auth/google/status")
def google_oauth_status(_: dict = Depends(require_auth)):
    return get_oauth_status()


@router.get("/auth/google/start")
def google_oauth_start(_: dict = Depends(require_auth)):
    state = secrets.token_urlsafe(24)
    try:
        auth_url = build_google_auth_url(state)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    resp = RedirectResponse(url=auth_url, status_code=302)
    _set_cookie(resp, OAUTH_STATE_COOKIE, state, 600)
    return resp


@router.get("/auth/google/callback")
async def google_oauth_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    if error:
        return RedirectResponse(url=f"/?oauth_error={error}", status_code=302)
    expected_state = request.cookies.get(OAUTH_STATE_COOKIE)
    if not expected_state or state != expected_state:
        raise HTTPException(status_code=400, detail="Invalid OAuth CSRF state")
    await exchange_code_for_tokens(code)
    resp = RedirectResponse(url="/?oauth_connected=1", status_code=302)
    resp.delete_cookie(OAUTH_STATE_COOKIE, path="/")
    return resp


@router.post("/auth/google/disconnect")
def google_oauth_disconnect(_: dict = Depends(require_auth)):
    disconnect_google()
    return {"ok": True, "connected": False}


@router.get("/youtube/search")
async def youtube_search(
    q: str = Query(..., min_length=1, max_length=120),
    order: str = Query(default="relevance"),
    duration: str = Query(default="any"),
    max_results: int = Query(default=12, ge=1, le=25),
    _: dict = Depends(require_auth),
):
    owner = _get_owner_row()
    blocked = [k.lower() for k in json.loads(owner["blocked_keywords"] or "[]")]
    try:
        items = await search_youtube_videos(q, max_results=max_results, order=order, video_duration=duration)
    except PermissionError as exc:
        raise HTTPException(status_code=412, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"تعذر الاتصال بواجهة YouTube API: {exc}")

    filtered = [
        it for it in items
        if not any(bw in (it["title"] + " " + it["channel_title"]).lower() for bw in blocked)
    ]
    return {"query": q, "filtered_out": len(items) - len(filtered), "items": filtered}


@router.post("/youtube/sync")
async def youtube_sync(_: dict = Depends(require_auth)):
    try:
        subs = await sync_youtube_subscriptions()
        pls = await sync_youtube_playlists()
    except PermissionError as exc:
        raise HTTPException(status_code=412, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"فشلت مزامنة YouTube: {exc}")
    return {"ok": True, "subscriptions_synced": len(subs), "playlists_synced": len(pls)}


# ---------- Videos & Library ----------

@router.get("/videos")
def list_videos(
    request: Request,
    view: str = Query(default="all"),
    q: str = Query(default=""),
    topic: str = Query(default=""),
    tag: str = Query(default=""),
    folder_id: int | None = Query(default=None),
    _: dict = Depends(require_auth),
):
    if view == "vault" and not _is_vault_unlocked(request):
        raise HTTPException(status_code=403, detail="الخزنة الخاصة مقفلة. أدخل رمز الخزنة أولاً.")

    clauses = []
    params: list[Any] = []

    if view == "vault":
        clauses.append("v.is_vault = 1")
    else:
        clauses.append("v.is_vault = 0")

    if view == "history":
        clauses.append("v.last_watched_at IS NOT NULL")
    elif view == "watch_later":
        clauses.append("v.is_watch_later = 1")
    elif view == "favorites":
        clauses.append("v.is_favorite = 1")
    elif view == "archive":
        clauses.append("v.is_archived = 1")
    elif view == "all":
        clauses.append("v.is_archived = 0")

    if topic:
        clauses.append("v.topic = ?")
        params.append(topic)
    if folder_id is not None:
        clauses.append("v.folder_id = ?")
        params.append(folder_id)
    if tag:
        clauses.append("v.tags_json LIKE ?")
        params.append(f'%"{tag}"%')
    if q.strip():
        like = f"%{q.strip()}%"
        clauses.append(
            "(v.title LIKE ? OR v.channel_title LIKE ? OR v.description LIKE ? "
            "OR v.transcript_text LIKE ? OR v.topic LIKE ? "
            "OR EXISTS (SELECT 1 FROM notes n WHERE n.video_id = v.video_id AND n.content LIKE ?))"
        )
        params.extend([like, like, like, like, like, like])

    order_by = "v.last_watched_at DESC" if view == "history" else "v.added_at DESC"
    where_sql = " AND ".join(clauses) if clauses else "1=1"

    with db_session() as conn:
        rows = conn.execute(
            f"SELECT v.* FROM videos v WHERE {where_sql} ORDER BY {order_by} LIMIT 200",
            params,
        ).fetchall()

    owner = _get_owner_row()
    blocked = [k.lower() for k in json.loads(owner["blocked_keywords"] or "[]")]
    videos = [row_to_video(r) for r in rows]
    if view == "all" and blocked and not q.strip():
        videos = [
            v for v in videos
            if not any(bw in (v["title"] + " " + v["channel_title"]).lower() for bw in blocked)
        ]
    return {"items": videos, "count": len(videos)}


@router.post("/videos/import")
async def import_video(payload: VideoImportRequest, _: dict = Depends(require_auth)):
    vid = extract_youtube_id(payload.url_or_id)
    if not vid:
        raise HTTPException(status_code=400, detail="رابط أو معرّف فيديو YouTube غير صالح (يجب أن يحتوي على معرّف من 11 حرفاً).")

    meta = await fetch_video_metadata(vid)
    title = payload.title or meta["title"]
    channel_title = payload.channel_title or meta["channel_title"]
    description = payload.description if payload.description is not None else meta["description"]
    duration = payload.duration_seconds if payload.duration_seconds is not None else meta["duration_seconds"]
    topic = payload.topic or infer_topic(title, description, payload.transcript_text)
    chapters = meta.get("chapters") or extract_chapters_from_text(f"{description}\n{payload.transcript_text}")
    now = utc_now()

    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO videos
                (video_id, title, channel_id, channel_title, description, thumbnail_url,
                 duration_seconds, published_at, topic, tags_json, folder_id,
                 is_favorite, is_watch_later, is_vault, transcript_text, chapters_json,
                 source_type, added_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(video_id) DO UPDATE SET
                title=excluded.title,
                channel_title=COALESCE(NULLIF(excluded.channel_title, ''), videos.channel_title),
                description=COALESCE(NULLIF(excluded.description, ''), videos.description),
                topic=excluded.topic,
                tags_json=excluded.tags_json,
                folder_id=COALESCE(excluded.folder_id, videos.folder_id),
                is_favorite=MAX(videos.is_favorite, excluded.is_favorite),
                is_watch_later=MAX(videos.is_watch_later, excluded.is_watch_later),
                is_vault=MAX(videos.is_vault, excluded.is_vault),
                transcript_text=COALESCE(NULLIF(excluded.transcript_text, ''), videos.transcript_text),
                chapters_json=excluded.chapters_json
            """,
            (
                vid,
                title,
                meta.get("channel_id", ""),
                channel_title,
                description,
                meta.get("thumbnail_url", f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"),
                duration,
                meta.get("published_at", ""),
                topic,
                json.dumps(payload.tags, ensure_ascii=False),
                payload.folder_id,
                1 if payload.is_favorite else 0,
                1 if payload.is_watch_later else 0,
                1 if payload.is_vault else 0,
                payload.transcript_text,
                json.dumps(chapters, ensure_ascii=False),
                meta.get("source_type", "manual_url"),
                now,
            ),
        )
        row = conn.execute("SELECT * FROM videos WHERE video_id=?", (vid,)).fetchone()
    return row_to_video(row)


@router.get("/videos/{video_id}")
def get_video_detail(video_id: str, request: Request, _: dict = Depends(require_auth)):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM videos WHERE video_id=?", (video_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="الفيديو غير موجود في مكتبتك.")
        video = row_to_video(row)
        if video["is_vault"] and not _is_vault_unlocked(request):
            raise HTTPException(status_code=403, detail="هذا الفيديو محفوظ داخل الخزنة الخاصة المقفلة.")
        notes = [dict(r) for r in conn.execute(
            "SELECT * FROM notes WHERE video_id=? ORDER BY timestamp_seconds ASC, created_at DESC",
            (video_id,),
        ).fetchall()]
        flashcards = [dict(r) for r in conn.execute(
            "SELECT * FROM flashcards WHERE video_id=? ORDER BY created_at DESC",
            (video_id,),
        ).fetchall()]
        insights = [dict(r) for r in conn.execute(
            "SELECT * FROM ai_insights WHERE video_id=? ORDER BY created_at DESC LIMIT 10",
            (video_id,),
        ).fetchall()]
        for ins in insights:
            ins["response"] = json.loads(ins.pop("response_json", "{}"))
    return {"video": video, "notes": notes, "flashcards": flashcards, "insights": insights}


@router.patch("/videos/{video_id}")
def update_video(video_id: str, payload: VideoUpdateRequest, _: dict = Depends(require_auth)):
    fields = []
    values: list[Any] = []
    mapping = {
        "title": payload.title,
        "topic": payload.topic,
        "transcript_text": payload.transcript_text,
        "rating_utility": payload.rating_utility,
        "rating_depth": payload.rating_depth,
        "rating_rewatch": payload.rating_rewatch,
    }
    for col, val in mapping.items():
        if val is not None:
            fields.append(f"{col}=?")
            values.append(val)
    if payload.tags is not None:
        fields.append("tags_json=?")
        values.append(json.dumps(payload.tags, ensure_ascii=False))
    if payload.clear_folder:
        fields.append("folder_id=NULL")
    elif payload.folder_id is not None:
        fields.append("folder_id=?")
        values.append(payload.folder_id)
    for bcol in ("is_favorite", "is_watch_later", "is_archived", "is_vault", "is_watched"):
        bval = getattr(payload, bcol)
        if bval is not None:
            fields.append(f"{bcol}=?")
            values.append(1 if bval else 0)
    if payload.transcript_text is not None:
        ch = extract_chapters_from_text(payload.transcript_text)
        if ch:
            fields.append("chapters_json=?")
            values.append(json.dumps(ch, ensure_ascii=False))

    with db_session() as conn:
        if fields:
            values.append(video_id)
            res = conn.execute(f"UPDATE videos SET {', '.join(fields)} WHERE video_id=?", values)
            if res.rowcount == 0:
                raise HTTPException(status_code=404, detail="الفيديو غير موجود.")
        row = conn.execute("SELECT * FROM videos WHERE video_id=?", (video_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="الفيديو غير موجود.")
    return row_to_video(row)


@router.delete("/videos/{video_id}")
def delete_video(video_id: str, _: dict = Depends(require_auth)):
    with db_session() as conn:
        res = conn.execute("DELETE FROM videos WHERE video_id=?", (video_id,))
        if res.rowcount == 0:
            raise HTTPException(status_code=404, detail="الفيديو غير موجود.")
    return {"ok": True}


@router.post("/videos/{video_id}/progress")
def save_watch_progress(video_id: str, payload: ProgressRequest, _: dict = Depends(require_auth)):
    now = utc_now()
    today_prefix = now[:10]
    with db_session() as conn:
        row = conn.execute("SELECT topic, channel_title FROM videos WHERE video_id=?", (video_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="الفيديو غير موجود.")
        conn.execute(
            """
            UPDATE videos
            SET resume_seconds=?,
                total_watched_seconds=total_watched_seconds + ?,
                is_watched=CASE WHEN ? THEN 1 ELSE is_watched END,
                last_watched_at=?
            WHERE video_id=?
            """,
            (payload.resume_seconds, payload.watched_delta_seconds, 1 if payload.completed else 0, now, video_id),
        )
        if payload.watched_delta_seconds > 0:
            conn.execute(
                """
                INSERT INTO watch_sessions (video_id, duration_seconds, speed_used, topic, channel_title, started_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (video_id, payload.watched_delta_seconds, payload.speed_used, row["topic"], row["channel_title"], now),
            )
        today_secs = conn.execute(
            "SELECT COALESCE(SUM(duration_seconds), 0) AS s FROM watch_sessions WHERE started_at LIKE ?",
            (f"{today_prefix}%",),
        ).fetchone()["s"]
        budget_mins = conn.execute("SELECT daily_budget_minutes FROM owner_profile WHERE id=1").fetchone()["daily_budget_minutes"]
    return {
        "ok": True,
        "resume_seconds": payload.resume_seconds,
        "today_watched_minutes": round(today_secs / 60, 1),
        "daily_budget_minutes": budget_mins,
        "budget_exceeded": (today_secs / 60) >= budget_mins,
    }


@router.get("/videos/{video_id}/export-markdown")
def export_video_markdown(video_id: str, _: dict = Depends(require_auth)):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM videos WHERE video_id=?", (video_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="الفيديو غير موجود.")
        v = row_to_video(row)
        notes = conn.execute(
            "SELECT * FROM notes WHERE video_id=? ORDER BY timestamp_seconds ASC", (video_id,)
        ).fetchall()
        insight = conn.execute(
            "SELECT response_json FROM ai_insights WHERE video_id=? AND insight_type='summary' ORDER BY created_at DESC LIMIT 1",
            (video_id,),
        ).fetchone()

    lines = [
        f"# {v['title']}",
        "",
        f"- **القناة**: {v['channel_title'] or 'غير محددة'}",
        f"- **التصنيف**: {v['topic']}",
        f"- **الرابط الرسمي**: https://www.youtube.com/watch?v={v['video_id']}",
        f"- **الوسوم**: {', '.join(v['tags']) if v['tags'] else 'لا يوجد'}",
        "",
    ]
    if insight:
        data = json.loads(insight["response_json"])
        lines.append("## ملخص CORE AI")
        lines.append(data.get("summary") or data.get("answer") or "")
        lines.append("")
    if notes:
        lines.append("## الملاحظات والاقتباسات الزمنية")
        for n in notes:
            ts = f"{n['timestamp_seconds'] // 60:02d}:{n['timestamp_seconds'] % 60:02d}"
            lines.append(f"- **[{ts}] ({n['note_type']})**: {n['content']}")
        lines.append("")
    return PlainTextResponse("\n".join(lines), media_type="text/markdown; charset=utf-8")


# ---------- Folders, Playlists, Notes, Flashcards, Subscriptions ----------

@router.get("/folders")
def list_folders(_: dict = Depends(require_auth)):
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT f.*, COUNT(v.video_id) AS video_count
            FROM folders f
            LEFT JOIN videos v ON v.folder_id = f.id
            GROUP BY f.id
            ORDER BY f.is_vault ASC, f.id ASC
            """
        ).fetchall()
    return {"items": [dict(r) for r in rows]}


@router.post("/folders")
def create_folder(payload: FolderCreate, _: dict = Depends(require_auth)):
    with db_session() as conn:
        try:
            cur = conn.execute(
                "INSERT INTO folders (name, color, is_vault, created_at) VALUES (?, ?, ?, ?)",
                (payload.name.strip(), payload.color, 1 if payload.is_vault else 0, utc_now()),
            )
        except Exception:
            raise HTTPException(status_code=409, detail="يوجد مجلد بنفس الاسم مسبقاً.")
        row = conn.execute("SELECT * FROM folders WHERE id=?", (cur.lastrowid,)).fetchone()
    return dict(row)


@router.delete("/folders/{folder_id}")
def delete_folder(folder_id: int, _: dict = Depends(require_auth)):
    with db_session() as conn:
        conn.execute("DELETE FROM folders WHERE id=?", (folder_id,))
    return {"ok": True}


@router.get("/playlists")
def list_playlists(_: dict = Depends(require_auth)):
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM playlists ORDER BY created_at DESC").fetchall()
        result = []
        for r in rows:
            p = dict(r)
            rules = json.loads(p.pop("smart_rules_json", "{}") or "{}")
            p["smart_rules"] = rules
            p["is_smart"] = bool(p["is_smart"])
            if p["is_smart"]:
                vids = _evaluate_smart_playlist(conn, rules)
            else:
                vids = [
                    row_to_video(vr)
                    for vr in conn.execute(
                        "SELECT v.* FROM videos v JOIN playlist_items pi ON v.video_id = pi.video_id "
                        "WHERE pi.playlist_id=? ORDER BY pi.position ASC, pi.added_at DESC",
                        (p["id"],),
                    ).fetchall()
                ]
            p["video_count"] = len(vids)
            p["total_duration_seconds"] = sum(int(v.get("duration_seconds") or 0) for v in vids)
            p["items"] = vids
            result.append(p)
    return {"items": result}


def _evaluate_smart_playlist(conn, rules: dict[str, Any]) -> list[dict[str, Any]]:
    clauses = ["is_vault = 0", "is_archived = 0"]
    params: list[Any] = []
    if rules.get("topic"):
        clauses.append("topic = ?")
        params.append(rules["topic"])
    if rules.get("tag"):
        clauses.append("tags_json LIKE ?")
        params.append(f'%"{rules["tag"]}"%')
    if rules.get("unwatched_only"):
        clauses.append("is_watched = 0")
    if rules.get("max_minutes"):
        clauses.append("duration_seconds > 0 AND duration_seconds <= ?")
        params.append(int(rules["max_minutes"]) * 60)
    rows = conn.execute(
        f"SELECT * FROM videos WHERE {' AND '.join(clauses)} ORDER BY added_at DESC LIMIT 100",
        params,
    ).fetchall()
    return [row_to_video(r) for r in rows]


@router.post("/playlists")
def create_playlist(payload: PlaylistCreate, _: dict = Depends(require_auth)):
    with db_session() as conn:
        cur = conn.execute(
            "INSERT INTO playlists (name, description, is_smart, smart_rules_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (
                payload.name.strip(),
                payload.description.strip(),
                1 if payload.is_smart else 0,
                json.dumps(payload.smart_rules, ensure_ascii=False),
                utc_now(),
            ),
        )
        row = conn.execute("SELECT * FROM playlists WHERE id=?", (cur.lastrowid,)).fetchone()
    d = dict(row)
    d["smart_rules"] = json.loads(d.pop("smart_rules_json", "{}"))
    d["is_smart"] = bool(d["is_smart"])
    return d


@router.post("/playlists/{playlist_id}/items")
def add_to_playlist(playlist_id: int, payload: PlaylistItemAdd, _: dict = Depends(require_auth)):
    with db_session() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO playlist_items (playlist_id, video_id, position, added_at) VALUES (?, ?, 0, ?)",
            (playlist_id, payload.video_id, utc_now()),
        )
    return {"ok": True}


@router.delete("/playlists/{playlist_id}")
def delete_playlist(playlist_id: int, _: dict = Depends(require_auth)):
    with db_session() as conn:
        conn.execute("DELETE FROM playlists WHERE id=?", (playlist_id,))
    return {"ok": True}


@router.post("/notes")
def create_note(payload: NoteCreate, _: dict = Depends(require_auth)):
    with db_session() as conn:
        cur = conn.execute(
            "INSERT INTO notes (video_id, timestamp_seconds, content, note_type, created_at) VALUES (?, ?, ?, ?, ?)",
            (payload.video_id, payload.timestamp_seconds, payload.content.strip(), payload.note_type, utc_now()),
        )
        row = conn.execute("SELECT * FROM notes WHERE id=?", (cur.lastrowid,)).fetchone()
    return dict(row)


@router.delete("/notes/{note_id}")
def delete_note(note_id: int, _: dict = Depends(require_auth)):
    with db_session() as conn:
        conn.execute("DELETE FROM notes WHERE id=?", (note_id,))
    return {"ok": True}


@router.get("/notes")
def list_all_notes(note_type: str = Query(default=""), _: dict = Depends(require_auth)):
    with db_session() as conn:
        if note_type:
            rows = conn.execute(
                "SELECT n.*, v.title AS video_title FROM notes n JOIN videos v ON v.video_id=n.video_id "
                "WHERE n.note_type=? ORDER BY n.created_at DESC LIMIT 100",
                (note_type,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT n.*, v.title AS video_title FROM notes n JOIN videos v ON v.video_id=n.video_id "
                "ORDER BY n.created_at DESC LIMIT 100"
            ).fetchall()
    return {"items": [dict(r) for r in rows]}


@router.post("/flashcards")
def create_flashcard(payload: FlashcardCreate, _: dict = Depends(require_auth)):
    with db_session() as conn:
        cur = conn.execute(
            "INSERT INTO flashcards (video_id, front, back, timestamp_seconds, created_at) VALUES (?, ?, ?, ?, ?)",
            (payload.video_id, payload.front.strip(), payload.back.strip(), payload.timestamp_seconds, utc_now()),
        )
        row = conn.execute("SELECT * FROM flashcards WHERE id=?", (cur.lastrowid,)).fetchone()
    return dict(row)


@router.get("/flashcards")
def list_flashcards(_: dict = Depends(require_auth)):
    with db_session() as conn:
        rows = conn.execute(
            "SELECT f.*, v.title AS video_title FROM flashcards f JOIN videos v ON v.video_id=f.video_id "
            "ORDER BY f.mastery_level ASC, f.created_at DESC LIMIT 100"
        ).fetchall()
    return {"items": [dict(r) for r in rows]}


@router.patch("/flashcards/{card_id}")
def update_flashcard(card_id: int, payload: FlashcardUpdate, _: dict = Depends(require_auth)):
    with db_session() as conn:
        conn.execute("UPDATE flashcards SET mastery_level=? WHERE id=?", (payload.mastery_level, card_id))
    return {"ok": True}


@router.get("/subscriptions")
def list_subscriptions(_: dict = Depends(require_auth)):
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM subscriptions ORDER BY title ASC").fetchall()
    return {"items": [dict(r) for r in rows]}


@router.post("/subscriptions")
def add_subscription(payload: SubscriptionCreate, _: dict = Depends(require_auth)):
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO subscriptions (channel_id, title, thumbnail_url, description, custom_category, synced_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(channel_id) DO UPDATE SET
                title=excluded.title,
                custom_category=excluded.custom_category,
                synced_at=excluded.synced_at
            """,
            (payload.channel_id, payload.title.strip(), payload.thumbnail_url, payload.description, payload.custom_category, utc_now()),
        )
    return {"ok": True}


@router.delete("/subscriptions/{channel_id}")
def delete_subscription(channel_id: str, _: dict = Depends(require_auth)):
    with db_session() as conn:
        conn.execute("DELETE FROM subscriptions WHERE channel_id=?", (channel_id,))
    return {"ok": True}


# ---------- CORE AI ----------

@router.get("/ai/status")
def ai_status(_: dict = Depends(require_auth)):
    return get_ai_status()


@router.post("/ai/analyze")
async def core_ai_analyze(payload: AIAnalyzeRequest, _: dict = Depends(require_auth)):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM videos WHERE video_id=?", (payload.video_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="الفيديو غير موجود في مكتبتك.")
        video = row_to_video(row)
        notes = [dict(r) for r in conn.execute("SELECT * FROM notes WHERE video_id=?", (payload.video_id,)).fetchall()]
        lang = conn.execute("SELECT language FROM owner_profile WHERE id=1").fetchone()["language"]

    result = await analyze_video_with_core_ai(
        video=video, notes=notes, task=payload.task, question=payload.question, language=lang
    )

    with db_session() as conn:
        conn.execute(
            "INSERT INTO ai_insights (video_id, insight_type, prompt, response_json, engine_mode, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                payload.video_id,
                payload.task,
                payload.question,
                json.dumps(result, ensure_ascii=False),
                result.get("engine_mode", "local_nlp"),
                utc_now(),
            ),
        )
        if payload.task == "flashcards" and payload.save_flashcards:
            for fc in result.get("flashcards", []):
                conn.execute(
                    "INSERT INTO flashcards (video_id, front, back, timestamp_seconds, created_at) VALUES (?, ?, ?, ?, ?)",
                    (payload.video_id, fc["front"], fc["back"], int(fc.get("timestamp_seconds", 0)), utc_now()),
                )
    return result


@router.get("/ai/recommendations")
def ai_recommendations(_: dict = Depends(require_auth)):
    with db_session() as conn:
        sessions = conn.execute("SELECT topic, channel_title, duration_seconds FROM watch_sessions").fetchall()
        videos = [row_to_video(r) for r in conn.execute(
            "SELECT * FROM videos WHERE is_vault=0 AND is_archived=0 ORDER BY added_at DESC"
        ).fetchall()]

    topic_weights: Counter[str] = Counter()
    channel_weights: Counter[str] = Counter()
    for s in sessions:
        topic_weights[s["topic"] or "عام"] += max(1, int(s["duration_seconds"] or 1))
        if s["channel_title"]:
            channel_weights[s["channel_title"]] += max(1, int(s["duration_seconds"] or 1))

    def score_video(v: dict[str, Any]) -> float:
        score = 0.0
        if not v["is_watched"]:
            score += 30.0
        if v["resume_seconds"] > 0 and not v["is_watched"]:
            score += 25.0
        score += min(40.0, topic_weights.get(v["topic"], 0) / 60.0)
        score += min(20.0, channel_weights.get(v["channel_title"], 0) / 60.0)
        score += (v["rating_utility"] + v["rating_depth"]) * 4.0
        return round(score, 1)

    ranked = sorted(videos, key=score_video, reverse=True)[:12]
    top_topics = [t for t, _ in topic_weights.most_common(4)]
    return {
        "top_topics": top_topics,
        "items": [{"score": score_video(v), "video": v} for v in ranked],
    }


# ---------- Protected Personal Control Panel & Data Portability ----------

@router.get("/dashboard/analytics")
def dashboard_analytics(_: dict = Depends(require_dashboard_unlock)):
    now = datetime.now(timezone.utc)
    today_str = now.date().isoformat()
    week_ago = (now - timedelta(days=7)).isoformat()
    month_ago = (now - timedelta(days=30)).isoformat()

    with db_session() as conn:
        sessions = conn.execute("SELECT * FROM watch_sessions ORDER BY started_at DESC").fetchall()
        videos_count = conn.execute("SELECT COUNT(*) AS c FROM videos").fetchone()["c"]
        notes_count = conn.execute("SELECT COUNT(*) AS c FROM notes").fetchone()["c"]
        cards_count = conn.execute("SELECT COUNT(*) AS c FROM flashcards").fetchone()["c"]
        owner = conn.execute("SELECT daily_budget_minutes FROM owner_profile WHERE id=1").fetchone()
        audits = [dict(r) for r in conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 15").fetchall()]

    total_secs = 0
    today_secs = 0
    week_secs = 0
    month_secs = 0
    topic_secs: Counter[str] = Counter()
    channel_secs: Counter[str] = Counter()
    weekly_evolution: dict[str, int] = defaultdict(int)
    active_days: set[str] = set()
    speeds: list[float] = []

    for s in sessions:
        dur = int(s["duration_seconds"] or 0)
        ts = s["started_at"]
        total_secs += dur
        if ts.startswith(today_str):
            today_secs += dur
        if ts >= week_ago:
            week_secs += dur
        if ts >= month_ago:
            month_secs += dur
        topic_secs[s["topic"] or "عام"] += dur
        if s["channel_title"]:
            channel_secs[s["channel_title"]] += dur
        day_key = ts[:10]
        active_days.add(day_key)
        weekly_evolution[day_key] += dur
        speeds.append(float(s["speed_used"] or 1.0))

    # Compute real consecutive watch streak
    streak = 0
    cursor_day = now.date()
    while cursor_day.isoformat() in active_days:
        streak += 1
        cursor_day -= timedelta(days=1)

    budget_mins = int(owner["daily_budget_minutes"] or 90)
    return {
        "totals": {
            "total_minutes": round(total_secs / 60, 1),
            "today_minutes": round(today_secs / 60, 1),
            "week_minutes": round(week_secs / 60, 1),
            "month_minutes": round(month_secs / 60, 1),
            "daily_budget_minutes": budget_mins,
            "budget_usage_pct": min(100, round((today_secs / 60) / max(1, budget_mins) * 100, 1)),
            "watch_streak_days": streak,
            "avg_speed": round(sum(speeds) / len(speeds), 2) if speeds else 1.0,
            "videos_count": videos_count,
            "notes_count": notes_count,
            "flashcards_count": cards_count,
        },
        "top_topics": [{"topic": t, "minutes": round(s / 60, 1)} for t, s in topic_secs.most_common(6)],
        "top_channels": [{"channel": c, "minutes": round(s / 60, 1)} for c, s in channel_secs.most_common(6)],
        "daily_trend": [
            {"date": d, "minutes": round(weekly_evolution[d] / 60, 1)}
            for d in sorted(weekly_evolution.keys())[-14:]
        ],
        "audit_logs": audits,
    }


@router.post("/data/export")
def export_all_data(payload: ExportRequest, _: dict = Depends(require_auth)):
    tables = ["folders", "videos", "watch_sessions", "playlists", "playlist_items", "notes", "flashcards", "subscriptions", "ai_insights"]
    dump: dict[str, Any] = {"exported_at": utc_now(), "app": "NOKVYN", "version": "1.0.0", "tables": {}}
    with db_session() as conn:
        for t in tables:
            dump["tables"][t] = [dict(r) for r in conn.execute(f"SELECT * FROM {t}").fetchall()]
        log_audit(conn, "data_export", f"Exported personal library (encrypted={payload.encrypted})")

    raw_json = json.dumps(dump, ensure_ascii=False, indent=2)
    if payload.encrypted:
        if len(payload.passphrase) < 6:
            raise HTTPException(status_code=400, detail="أدخل عبارة مرور للتشفير من 6 أحرف على الأقل.")
        return {"encrypted": True, "backup": encrypt_with_passphrase(raw_json, payload.passphrase)}
    return {"encrypted": False, "backup": raw_json}


@router.post("/data/restore")
def restore_data(payload: RestoreRequest, _: dict = Depends(require_auth)):
    raw = payload.data.strip()
    try:
        parsed = json.loads(raw)
        if parsed.get("format") == "NOKVYN_ENCRYPTED_BACKUP_V1":
            if not payload.passphrase:
                raise HTTPException(status_code=400, detail="هذه النسخة مشفرة. أدخل عبارة المرور لفك التشفير.")
            raw = decrypt_with_passphrase(raw, payload.passphrase)
            parsed = json.loads(raw)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=400, detail="ملف النسخ الاحتياطي تالف أو عبارة المرور غير صحيحة.")

    tables = parsed.get("tables", {})
    restored_counts: dict[str, int] = {}
    with db_session() as conn:
        for t in ["folders", "videos", "playlists", "playlist_items", "notes", "flashcards", "subscriptions"]:
            rows = tables.get(t, [])
            count = 0
            for r in rows:
                cols = list(r.keys())
                placeholders = ",".join("?" for _ in cols)
                conn.execute(
                    f"INSERT OR IGNORE INTO {t} ({','.join(cols)}) VALUES ({placeholders})",
                    [r[c] for c in cols],
                )
                count += 1
            restored_counts[t] = count
        log_audit(conn, "data_restore", f"Restored backup: {restored_counts}")
    return {"ok": True, "restored": restored_counts}


@router.post("/data/wipe")
def wipe_all_data(payload: WipeRequest, _: dict = Depends(require_auth)):
    owner = _get_owner_row()
    if not owner or not verify_secret(payload.password, owner["password_hash"]):
        raise HTTPException(status_code=403, detail="كلمة المرور غير صحيحة لتأكيد المسح الكامل.")
    with db_session() as conn:
        for t in ("ai_insights", "flashcards", "notes", "playlist_items", "playlists", "watch_sessions", "videos", "subscriptions", "oauth_tokens"):
            conn.execute(f"DELETE FROM {t}")
        log_audit(conn, "data_wipe", "Owner wiped all personal library data and OAuth tokens")
    return {"ok": True}
