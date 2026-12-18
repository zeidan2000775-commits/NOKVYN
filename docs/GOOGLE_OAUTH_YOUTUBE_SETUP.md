# دليل إعداد Google OAuth 2.0 وYouTube Data API v3 ومفتاح Gemini AI

هذا الدليل يشرح بدقة كيف تربط تطبيق **NOKVYN** بحسابك الرسمي على Google وYouTube دون مخالفة أي سياسات ودون كشف أي مفاتيح في الواجهة الأمامية.

---

## أولاً: إعداد مشروع Google Cloud وتفعيل YouTube Data API v3
1. افتح [Google Cloud Console](https://console.cloud.google.com/).
2. أنشئ مشروعاً جديداً باسم `NOKVYN-Personal`.
3. من القائمة الجانبية: **APIs & Services → Library**، ابحث عن **YouTube Data API v3** واضغط **Enable**.

## ثانياً: إنشاء بيانات اعتماد Google OAuth 2.0
1. انتقل إلى **APIs & Services → OAuth consent screen**:
   - اختر **External** (أو Internal إن كنت تستخدم Workspace).
   - أدخل اسم التطبيق `NOKVYN` وبريدك الشخصي.
   - في قسم **Scopes** أضف الصلاحية الرسمية: `https://www.googleapis.com/auth/youtube.readonly`.
   - في قسم **Test Users** أضف بريدك الشخصي في Google (هذا يكفي تماماً لتطبيق شخصي دون الحاجة لمراجعة عامة).
2. انتقل إلى **APIs & Services → Credentials → Create Credentials → OAuth client ID**:
   - اختر **Web application**.
   - في **Authorized redirect URIs** أضف:
     - محلياً: `http://127.0.0.1:8000/api/auth/google/callback`
     - وعند النشر على خادمك السحابي (مثلاً Render أو Fly.io): `https://YOUR-DOMAIN/api/auth/google/callback`
3. انسخ `Client ID` و`Client Secret` وضعهما في ملف `.env`:
   ```env
   GOOGLE_CLIENT_ID=your_client_id_here
   GOOGLE_CLIENT_SECRET=your_client_secret_here
   GOOGLE_REDIRECT_URI=http://127.0.0.1:8000/api/auth/google/callback
   ```
4. (اختياري للبحث المباشر بدون تسجيل OAuth) أنشئ **API Key** مقيّداً بـ YouTube Data API v3 وضعه في `YOUTUBE_API_KEY`.

## ثالثاً: تفعيل الوضع السحابي لـ CORE AI عبر Gemini API (مجاني)
1. افتح [Google AI Studio](https://aistudio.google.com/apikey) وأنشئ مفتاح Gemini API مجاني.
2. أضف المفتاح في ملف `.env` فقط (لا يُرسل للواجهة أبداً):
   ```env
   GEMINI_API_KEY=your_gemini_key_here
   GEMINI_MODEL=gemini-2.5-flash
   ```
3. أعد تشغيل الخادم (`python3 backend/run.py`)، ثم افتح **الإعدادات** داخل التطبيق واضغط **تسجيل الدخول الرسمي بـ Google OAuth**.

---

## قيود واجهات Google الرسمية (شفافية كاملة)
- **لا تنزيل غير رسمي للفيديوهات**: واجهات YouTube الرسمية لا تسمح بتنزيل ملفات الفيديو أو تشغيلها دون إنترنت داخل تطبيقات الطرف الثالث؛ لذلك يعتمد التطبيق على **مشغل YouTube IFrame الرسمي** فقط.
- **سجل مشاهدة YouTube الخارجي**: أوقفت Google واجهة قراءة سجل المشاهدة العام منذ سنوات؛ لذلك يحتفظ **NOKVYN** بسجل مشاهدة دقيق ومحلي لكل فيديو تشاهده داخل التطبيق مع حفظ موضع التوقف بالثانية.
- **التفريغ النصي (Transcript)**: يمكن لصق النص أو الترجمة المسموح بالوصول إليها داخل تبويب "النص والتفريغ" لتحليلها فوراً عبر CORE AI والبحث داخل الكلمات المنطوقة.
