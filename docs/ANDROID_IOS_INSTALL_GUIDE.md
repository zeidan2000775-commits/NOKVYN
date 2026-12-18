# دليل تثبيت NOKVYN على هاتفك (Android وiOS)

يأتي تطبيق **NOKVYN** جاهزاً بطريقتين عمليتين للتثبيت على الهاتف بتكلفة صفرية:

---

## الطريقة الأولى (الأسرع — تثبيت فوري خلال 3 دقائق كـ PWA على Android وiOS)
1. استضف الخادم الخلفي مجاناً على أي خدمة تدعم Python/FastAPI (مثل Render Free Tier أو Fly.io أو على حاسوبك داخل الشبكة المنزلية عبر `NOKVYN_HOST=0.0.0.0`).
2. **على Android (Chrome / Samsung Internet)**:
   - افتح رابط التطبيق.
   - اضغط القائمة (`⋮`) ثم اختر **تثبيت التطبيق (Install App)** أو **إضافة إلى الشاشة الرئيسية**.
   - سيظهر تطبيق **NOKVYN** بأيقونته الأصلية ويعمل بملء الشاشة كتطبيق مستقل تماماً.
3. **على iOS (Safari)**:
   - افتح رابط التطبيق في Safari.
   - اضغط زر المشاركة ثم **إضافة إلى الشاشة الرئيسية (Add to Home Screen)**.

---

## الطريقة الثانية (توليد ملف Android APK أصلي مجاناً عبر GitHub Actions)
نظراً لعدم توفر Android SDK داخل بيئة السحابة الحالية، تم تجهيز مشروع **Capacitor** بالكامل مع ملف أتمتة `.github/workflows/build-android-apk.yml`:
1. عدّل `capacitor.config.json` وأضف عنوان خادمك داخل `"server": { "url": "https://YOUR-NOKVYN-SERVER" }` (إذا أردت ربط الـ APK بخادمك السحابي).
2. ارفع المشروع إلى مستودع **خاص (Private)** على GitHub (تأكد أن `.env` غير مرفوع — محمي تلقائياً في `.gitignore`).
3. من تبويب **Actions** في GitHub، شغّل الـ Workflow المسمى **Build NOKVYN Android APK**.
4. بعد ~3 دقائق، نزّل ملف `NOKVYN-Android-APK` وثبّت `app-debug.apk` مباشرة على هاتفك Android!
