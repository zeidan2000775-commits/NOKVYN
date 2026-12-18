"""NOKVYN Automated End-to-End Test Suite (Auth, Security, Library, Smart Playlists, CORE AI, Analytics, Backup)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

# Point to an isolated temporary data directory before importing app
_TMP_DIR = tempfile.TemporaryDirectory(prefix="nokvyn_test_")
os.environ["NOKVYN_DATA_DIR"] = _TMP_DIR.name
os.environ["NOKVYN_DB_PATH"] = str(Path(_TMP_DIR.name) / "test_nokvyn.db")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402
from app.core.database import init_db  # noqa: E402
from app.core.security import decrypt_text, encrypt_text  # noqa: E402
from app.main import app  # noqa: E402
from app.services.youtube_service import extract_chapters_from_text, extract_youtube_id, parse_iso8601_duration  # noqa: E402


class NokvynEndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        init_db()
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls) -> None:
        _TMP_DIR.cleanup()

    def test_01_health_and_security_headers(self) -> None:
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["app"], "NOKVYN")
        self.assertEqual(r.headers.get("x-content-type-options"), "nosniff")
        self.assertIn("Content-Security-Policy", r.headers)

    def test_02_crypto_and_youtube_parsers(self) -> None:
        enc = encrypt_text("secret-oauth-refresh-token")
        self.assertNotEqual(enc, "secret-oauth-refresh-token")
        self.assertEqual(decrypt_text(enc), "secret-oauth-refresh-token")
        self.assertEqual(extract_youtube_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        self.assertEqual(extract_youtube_id("https://youtu.be/aircAruvnKk?t=42"), "aircAruvnKk")
        self.assertEqual(parse_iso8601_duration("PT1H12M30S"), 4350)
        chapters = extract_chapters_from_text("00:00 مقدمة\n02:15 البنية التقنية\n10:40 الخلاصة")
        self.assertEqual(len(chapters), 3)
        self.assertEqual(chapters[1]["time"], 135)

    def test_03_single_owner_auth_and_locks(self) -> None:
        st = self.client.get("/api/auth/status").json()
        self.assertFalse(st["initialized"])

        # Protected route must reject unauthenticated user
        self.assertEqual(self.client.get("/api/videos").status_code, 401)

        # First-time setup
        r = self.client.post("/api/auth/setup", json={
            "display_name": "زيدان",
            "password": "StrongPassword123!",
            "dashboard_pin": "2468",
            "vault_pin": "9753",
            "language": "ar",
        })
        self.assertEqual(r.status_code, 200)

        # Second setup must fail with 409
        r_dup = self.client.post("/api/auth/setup", json={
            "display_name": "Other",
            "password": "StrongPassword123!",
            "dashboard_pin": "1111",
            "vault_pin": "2222",
        })
        self.assertEqual(r_dup.status_code, 409)

        # Dashboard and Vault must be locked before PIN entry
        self.assertEqual(self.client.get("/api/dashboard/analytics").status_code, 403)
        self.assertEqual(self.client.get("/api/videos?view=vault").status_code, 403)

        # Wrong PIN fails
        self.assertEqual(self.client.post("/api/auth/unlock-dashboard", json={"pin": "0000"}).status_code, 403)

        # Correct PINs unlock
        self.assertEqual(self.client.post("/api/auth/unlock-dashboard", json={"pin": "2468"}).status_code, 200)
        self.assertEqual(self.client.post("/api/auth/unlock-vault", json={"pin": "9753"}).status_code, 200)

    def test_04_video_import_notes_search_and_markdown_export(self) -> None:
        # Import with explicit metadata so test works 100% offline deterministically
        r = self.client.post("/api/videos/import", json={
            "url_or_id": "https://www.youtube.com/watch?v=aircAruvnKk",
            "title": "الشبكات العصبية والذكاء الاصطناعي من الصفر",
            "channel_title": "3Blue1Brown",
            "description": "00:00 البداية\n05:30 شرح الطبقات العصبية\n12:00 التدريب والانحدار التدريجي",
            "duration_seconds": 1153,
            "tags": ["ذكاء", "تعلم"],
            "is_watch_later": True,
            "transcript_text": "في هذا الدرس نشرح كيفية عمل الشبكات العصبية العميقة وتحديث الأوزان باستخدام الانحدار التدريجي.",
        })
        self.assertEqual(r.status_code, 200)
        vid = r.json()
        self.assertEqual(vid["video_id"], "aircAruvnKk")
        self.assertEqual(vid["topic"], "ذكاء اصطناعي")
        self.assertEqual(len(vid["chapters"]), 3)

        # Add timestamped note
        rn = self.client.post("/api/notes", json={
            "video_id": "aircAruvnKk",
            "timestamp_seconds": 330,
            "content": "شرح ممتاز لمفهوم دالة التفعيل ReLU",
            "note_type": "note",
        })
        self.assertEqual(rn.status_code, 200)

        # Search inside spoken transcript AND personal notes
        rs1 = self.client.get("/api/videos?q=الانحدار").json()
        self.assertEqual(rs1["count"], 1)
        rs2 = self.client.get("/api/videos?q=ReLU").json()
        self.assertEqual(rs2["count"], 1)

        # Export Markdown
        rmd = self.client.get("/api/videos/aircAruvnKk/export-markdown")
        self.assertEqual(rmd.status_code, 200)
        self.assertIn("ReLU", rmd.text)

    def test_05_smart_playlists_progress_core_ai_and_analytics(self) -> None:
        # Create Smart Rule-Based Playlist
        rpl = self.client.post("/api/playlists", json={
            "name": "جلسات الذكاء السريعة",
            "is_smart": True,
            "smart_rules": {"topic": "ذكاء اصطناعي", "max_minutes": 30},
        })
        self.assertEqual(rpl.status_code, 200)
        pls = self.client.get("/api/playlists").json()["items"]
        self.assertGreaterEqual(pls[0]["video_count"], 1)

        # Log watch progress
        rp = self.client.post("/api/videos/aircAruvnKk/progress", json={
            "resume_seconds": 420,
            "watched_delta_seconds": 300,
            "speed_used": 1.5,
        })
        self.assertEqual(rp.status_code, 200)
        self.assertGreaterEqual(rp.json()["today_watched_minutes"], 5.0)

        # Run CORE AI summary, flashcards, and QA
        for task, extra in [
            ("summary", {}),
            ("timeline", {}),
            ("terms", {}),
            ("flashcards", {"save_flashcards": True}),
            ("qa", {"question": "ما هو الانحدار التدريجي؟"}),
        ]:
            rai = self.client.post("/api/ai/analyze", json={"video_id": "aircAruvnKk", "task": task, **extra})
            self.assertEqual(rai.status_code, 200)
            self.assertEqual(rai.json()["engine_mode"], "local_nlp")

        cards = self.client.get("/api/flashcards").json()["items"]
        self.assertGreaterEqual(len(cards), 1)

        # Verify real Analytics Dashboard reflects our logged session
        dash = self.client.get("/api/dashboard/analytics").json()
        self.assertGreaterEqual(dash["totals"]["today_minutes"], 5.0)
        self.assertEqual(dash["totals"]["watch_streak_days"], 1)
        self.assertEqual(dash["top_topics"][0]["topic"], "ذكاء اصطناعي")

    def test_06_encrypted_backup_restore_and_google_oauth_guard(self) -> None:
        # OAuth without env keys must cleanly report unconfigured (not fabricate)
        gst = self.client.get("/api/auth/google/status").json()
        self.assertFalse(gst["connected"])

        # Encrypted AES-256-GCM Export & Restore
        exp = self.client.post("/api/data/export", json={"encrypted": True, "passphrase": "MyVaultPassphrase99"})
        self.assertEqual(exp.status_code, 200)
        backup_blob = exp.json()["backup"]
        self.assertIn("NOKVYN_ENCRYPTED_BACKUP_V1", backup_blob)

        # Wrong passphrase must fail
        bad = self.client.post("/api/data/restore", json={"data": backup_blob, "passphrase": "WrongPass"})
        self.assertEqual(bad.status_code, 400)

        # Correct passphrase succeeds
        good = self.client.post("/api/data/restore", json={"data": backup_blob, "passphrase": "MyVaultPassphrase99"})
        self.assertEqual(good.status_code, 200)
        self.assertTrue(good.json()["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
