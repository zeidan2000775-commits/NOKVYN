"""CORE AI Service — Secure Backend Gemini Integration + Deterministic Local Text Intelligence Engine."""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any

import httpx

from ..core.config import get_ai_config
from .youtube_service import extract_chapters_from_text

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

STOPWORDS = {
    "في", "من", "على", "إلى", "عن", "مع", "هذا", "هذه", "التي", "الذي", "كان", "كانت",
    "يكون", "تكون", "أن", "إن", "لا", "ما", "لم", "لن", "قد", "كل", "أو", "ثم", "بين",
    "the", "and", "for", "that", "this", "with", "from", "are", "was", "were", "have",
    "has", "had", "not", "but", "you", "your", "about", "into", "more", "will", "can",
}

TOPIC_KEYWORDS: dict[str, list[str]] = {
    "ذكاء اصطناعي": ["ai", "llm", "gpt", "gemini", "neural", "ذكاء", "اصطناعي", "نماذج", "تعلم"],
    "برمجة وتقنية": ["code", "python", "javascript", "api", "app", "برمجة", "تطبيق", "تطوير", "خادم"],
    "أعمال وريادة": ["startup", "business", "marketing", "finance", "أعمال", "ريادة", "استثمار", "تسويق"],
    "تصميم وإبداع": ["design", "ui", "ux", "brand", "figma", "تصميم", "هوية", "إبداع", "واجهة"],
    "علوم ومعرفة": ["science", "physics", "history", "space", "علوم", "فيزياء", "تاريخ", "وثائقي"],
    "إنتاجية وتطوير": ["productivity", "focus", "habit", "study", "إنتاجية", "تركيز", "تعلم", "عادات"],
}


def _split_sentences(text: str) -> list[str]:
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if not clean:
        return []
    parts = re.split(r"(?<=[.!?؟])\s+|\n+", clean)
    return [p.strip() for p in parts if len(p.strip()) >= 12]


def _extract_keywords(text: str, limit: int = 8) -> list[str]:
    words = re.findall(r"[A-Za-z\u0600-\u06FF]{3,}", (text or "").lower())
    filtered = [w for w in words if w not in STOPWORDS]
    return [w for w, _ in Counter(filtered).most_common(limit)]


def infer_topic(title: str, description: str = "", transcript: str = "") -> str:
    corpus = f"{title} {description} {transcript}".lower()
    best_topic = "عام"
    best_score = 0
    for topic, kws in TOPIC_KEYWORDS.items():
        score = sum(1 for kw in kws if kw in corpus)
        if score > best_score:
            best_score = score
            best_topic = topic
    return best_topic


def _local_analyze_video(
    video: dict[str, Any],
    notes: list[dict[str, Any]],
    task: str,
    question: str = "",
) -> dict[str, Any]:
    title = video.get("title", "")
    desc = video.get("description", "")
    transcript = video.get("transcript_text", "")
    note_text = " ".join(n.get("content", "") for n in notes)
    full_text = "\n".join(p for p in [title, desc, transcript, note_text] if p).strip()

    sentences = _split_sentences(transcript or desc or note_text)
    keywords = _extract_keywords(full_text, limit=10)
    chapters = video.get("chapters") or extract_chapters_from_text(f"{desc}\n{transcript}")
    topic = infer_topic(title, desc, transcript)

    if task == "summary":
        if sentences:
            kw_set = set(keywords)
            scored = sorted(
                sentences,
                key=lambda s: sum(1 for w in kw_set if w in s.lower()),
                reverse=True,
            )
            key_points = scored[:5]
            summary_text = " ".join(scored[:3])
        else:
            key_points = [f"عنوان الفيديو: {title}", f"التصنيف المقترح: {topic}"]
            summary_text = (
                f"ملخص أولي بناءً على البيانات المتاحة للفيديو «{title}». "
                "للحصول على تحليل أعمق للمحتوى المنطوق، أضف التفريغ النصي (Transcript) أو فعّل مفتاح Gemini API في الخادم."
            )
        return {
            "engine_mode": "local_nlp",
            "topic": topic,
            "summary": summary_text,
            "key_points": key_points,
            "keywords": keywords[:6],
            "timeline": chapters[:10],
        }

    if task == "timeline":
        if chapters:
            return {
                "engine_mode": "local_nlp",
                "timeline": chapters,
                "note": "تم استخراج الفصول الزمنية تلقائياً من الوصف والنص المرفق.",
            }
        dur = int(video.get("duration_seconds") or 0)
        segments = []
        if sentences:
            step = max(30, dur // max(1, min(len(sentences), 5))) if dur else 60
            for idx, s in enumerate(sentences[:5]):
                segments.append({"time": idx * step, "title": s[:90]})
        return {
            "engine_mode": "local_nlp",
            "timeline": segments,
            "note": "لم تُعثر على علامات زمنية صريحة في الوصف؛ تم تقسيم النص المتاح إلى محاور متسلسلة.",
        }

    if task == "terms":
        terms = []
        for kw in keywords[:6]:
            ctx = next((s for s in sentences if kw in s.lower()), "")
            terms.append({
                "term": kw,
                "context": ctx[:160] if ctx else f"مصطلح متكرر ضمن محور «{topic}» في هذا الفيديو.",
            })
        return {"engine_mode": "local_nlp", "terms": terms}

    if task == "flashcards":
        cards = []
        for idx, ch in enumerate(chapters[:4]):
            cards.append({
                "front": f"ما المحور الأساسي في الفصل «{ch['title']}»؟",
                "back": f"يبدأ عند الدقيقة {ch['time'] // 60}:{ch['time'] % 60:02d} ضمن موضوع {topic}.",
                "timestamp_seconds": ch["time"],
            })
        for s in sentences[: max(0, 5 - len(cards))]:
            cards.append({
                "front": f"اشرح الفكرة التالية من فيديو «{title[:45]}»",
                "back": s[:220],
                "timestamp_seconds": 0,
            })
        if not cards:
            cards.append({
                "front": f"ما الموضوع الرئيسي لفيديو «{title}»؟",
                "back": f"يندرج تحت تصنيف {topic}. أضف ملاحظات أو تفريغاً نصياً لتوليد بطاقات أعمق.",
                "timestamp_seconds": 0,
            })
        return {"engine_mode": "local_nlp", "flashcards": cards}

    if task == "qa":
        q_words = set(_extract_keywords(question, limit=8))
        if not sentences:
            answer = (
                f"لا يوجد تفريغ نصي أو وصف مفصّل محفوظ بعد للفيديو «{title}». "
                "يمكنك لصق النص أو إضافة ملاحظاتك في صفحة المشاهدة، أو تفعيل GEMINI_API_KEY في ملف .env."
            )
            matches = []
        else:
            ranked = sorted(
                sentences,
                key=lambda s: sum(1 for w in q_words if w in s.lower()),
                reverse=True,
            )
            matches = [s for s in ranked[:3] if any(w in s.lower() for w in q_words)] or ranked[:2]
            answer = "استناداً إلى النص والملاحظات المحفوظة لهذا الفيديو:\n- " + "\n- ".join(matches)
        return {
            "engine_mode": "local_nlp",
            "question": question,
            "answer": answer,
            "matched_excerpts": matches,
        }

    return {"engine_mode": "local_nlp", "topic": topic, "keywords": keywords, "summary": full_text[:400]}


async def _call_gemini(prompt: str) -> str | None:
    cfg = get_ai_config()
    api_key = cfg["gemini_api_key"]
    if not api_key:
        return None
    model = cfg["gemini_model"]
    url = f"{GEMINI_API_BASE}/{model}:generateContent"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.35, "maxOutputTokens": 1200},
    }
    try:
        async with httpx.AsyncClient(timeout=25.0) as client:
            resp = await client.post(url, params={"key": api_key}, json=payload)
            if resp.status_code != 200:
                return None
            data = resp.json()
            candidates = data.get("candidates", [])
            if not candidates:
                return None
            parts = candidates[0].get("content", {}).get("parts", [])
            return "".join(p.get("text", "") for p in parts).strip()
    except Exception:
        return None


async def analyze_video_with_core_ai(
    video: dict[str, Any],
    notes: list[dict[str, Any]],
    task: str,
    question: str = "",
    language: str = "ar",
) -> dict[str, Any]:
    """Run CORE AI using Gemini Cloud when configured, with automatic Local NLP fallback."""
    lang_label = "العربية" if language == "ar" else "English"
    context_block = (
        f"Title: {video.get('title', '')}\n"
        f"Channel: {video.get('channel_title', '')}\n"
        f"Description: {(video.get('description') or '')[:1500]}\n"
        f"Transcript: {(video.get('transcript_text') or '')[:4000]}\n"
        f"User Notes: {' | '.join(n.get('content', '') for n in notes[:10])}\n"
    )

    task_prompts = {
        "summary": f"Summarize this video concisely in {lang_label} with 5 key bullet takeaways and 5 topic tags.",
        "timeline": f"Create a structured timestamped timeline summary in {lang_label} based on the context.",
        "terms": f"Extract and explain the 5 most important technical or complex terms in {lang_label}.",
        "flashcards": f"Create 5 concise study flashcards (Question / Answer) in {lang_label} from this video.",
        "qa": f"Answer the user's question accurately in {lang_label} using ONLY the video context. Question: {question}",
    }
    instruction = task_prompts.get(task, task_prompts["summary"])
    gemini_text = await _call_gemini(f"{instruction}\n\n--- VIDEO CONTEXT ---\n{context_block}")

    if gemini_text:
        return {
            "engine_mode": "gemini_cloud",
            "task": task,
            "answer": gemini_text,
            "summary": gemini_text,
            "topic": infer_topic(
                video.get("title", ""),
                video.get("description", ""),
                video.get("transcript_text", ""),
            ),
            "timeline": video.get("chapters") or extract_chapters_from_text(video.get("description", "")),
        }

    return _local_analyze_video(video, notes, task, question=question)


def get_ai_status() -> dict[str, Any]:
    cfg = get_ai_config()
    return {
        "gemini_configured": bool(cfg["gemini_api_key"]),
        "model": cfg["gemini_model"] if cfg["gemini_api_key"] else "local-nlp-extractive",
        "active_mode": "gemini_cloud" if cfg["gemini_api_key"] else "local_nlp",
    }
