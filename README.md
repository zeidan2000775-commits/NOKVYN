# NOKVYN (نوكفين) — تطبيق الفيديو الشخصي الفاخر المدعوم بالذكاء الاصطناعي

تطبيق فيديو شخصي خاص لمستخدم واحد (Single-Owner) مستوحى من تجربة YouTube الأساسية ومبني بهوية مستقلة فاخرة بالوضع الداكن، مع تكامل رسمي مع Google OAuth 2.0 وYouTube Data API v3 ومشغل YouTube IFrame الرسمي، ومساعد ذكاء اصطناعي مركزي **CORE AI** يعمل عبر خادم خلفي آمن.

---

## التشغيل السريع (خلال دقيقتين)

### 1. تثبيت الاعتماديات
```bash
pip install -r backend/requirements.txt
```

### 2. إعداد متغيرات البيئة (اختياري للبدء، إلزامي لربط Google وGemini)
```bash
cp .env.example .env
# عدّل .env وأضف مفاتيحك الرسمية (راجع docs/GOOGLE_OAUTH_YOUTUBE_SETUP.md)
```
> **ملاحظة أمان**: لا ترفع ملف `.env` أبداً إلى GitHub. التطبيق يولّد مفاتيح التشفير المحلية تلقائياً في `backend/data/.secrets.local` بصلاحيات `0600`.

### 3. تشغيل الخادم والتطبيق
```bash
python3 backend/run.py
```
افتح المتصفح على: `http://127.0.0.1:8000`
وثائق الـ API التفاعلية (Swagger): `http://127.0.0.1:8000/api/docs`

### 4. تشغيل الاختبارات الآلية
```bash
python3 -m unittest discover -s tests -v
```

---

## هيكل المشروع
- `brand/`: الشعارات الأصلية بصيغة SVG (`logo-icon.svg`, `logo-horizontal.svg`, `logo-vertical.svg`) ودليل الهوية البصرية الكامل.
- `backend/`: خادم FastAPI + قاعدة بيانات SQLite + طبقة التشفير AES-256-GCM + خدمات Google OAuth وYouTube API وCORE AI.
- `frontend/`: تطبيق PWA متجاوب (عربي RTL افتراضياً + إنجليزي LTR) يضم جميع الشاشات الـ 13 بدون رموز تعبيرية.
- `tests/`: اختبارات آلية شاملة لكل نقاط النهاية والأمان والذكاء الاصطناعي.
- `docs/`: أدلة إعداد Google OAuth وتثبيت Android/iOS ومصفوفة الميزات.
- `.github/workflows/build-android-apk.yml`: بناء تلقائي مجاني لملف Android APK عبر GitHub Actions وCapacitor.
