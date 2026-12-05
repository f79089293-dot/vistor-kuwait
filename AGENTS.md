
## إصلاحات ما بعد النشر (فحص محاكاة Netlify + Railway)

### 1) غياب `databaseURL` كان يُسقط الموقع كله

`assets/js/firebase-client.js` كان ينفّذ `firebase.database()` بلا شرط. مشروع Firebase
قد لا يوفّر RTDB (لا `databaseURL`)، فيرمي Firebase استثناءً يوقف الـIIFE كاملاً:
لا مصادقة، لا كتابة `customers`، لا مزامنة منتجات. الحل: تهيئة RTDB مشروطة، وعند
غيابها كائن بديل بلا تأثير (`_noopRef`) — Firestore يبقى المصدر ويعمل طبيعياً.
كذلك `admin/assets/js/firebase-config.js` كان يهيّئ RTDB دون استخدامها — أُزيلت.

**قاعدة:** لا تهيّئ خدمة Firebase إلزامياً إن لم تكن مستخدمة؛ اجعل التهيئة مشروطة.

### 2) Netlify ينشر مجلد `dist/` النظيف (لا جذر المستودع)

**المشكلة المكتشفة:** قواعد الحجب في `_redirects` **لا تعمل** مع ملفات موجودة فعلاً —
Netlify يقدّم الملف قبل تطبيق القاعدة (يحتاج `!` للفرض). فكان `/serve.py` و`/.env`
و`products-snapshot.json` تُخدَم فعلياً.

**الحل:** `build_dist.py` ينسخ إلى `dist/` ما يحتاجه الزائر فقط (صفحات + `assets/`
+ `admin/` + `product/` + `_redirects` + XML/TXT). `netlify.toml` صار `publish = "dist"`.
ملفات الكود والإعدادات **غير موجودة في النشر إطلاقاً** → حماية مضمونة بلا قواعد.

أمر البناء: `seed → build_env_js → build_static --fetch → build_dist`
(الثلاثة الأولى `|| true`، والرابع بلا `|| true` حتى لا يُنشر موقع فارغ).

**مهم:** `_redirects` يجب أن يكون داخل `dist/` (build_dist ينسخه). `dist/` مستثنى من Git.

### 3) اسم المشروع في لوحة التحكم لم يعد نصاً ثابتاً

`admin/index.html` كان يكتب «مشروع thnyan-zeyad» ثابتاً. صار `<span id="project-name">`
يُملأ من `firebaseConfig.projectId` عند التحميل.

### نتائج الفحص (محاكاة كاملة بلا نشر)

| الفحص | Netlify (dist + _redirects) | Railway (serve.py) |
|---|---|---|
| 26 صفحة منتج | 200 بلا أخطاء قوالب/صور نسبية | 200 |
| الرئيسية/الأسعار/السلة/knet/التحقق/اللوحة | 200 | 200 |
| feed.xml + sitemap.xml | XML صالح | 200 |
| الملفات الحساسة | 404 (غير موجودة) | 404 (محجوبة) |
| كتابة عميل كامل (سلة → كي نت) | ✅ وثيقة في `customers` | ✅ |
| دخول اللوحة + قائمة المنتجات (26) | ✅ | ✅ |
| `/healthz` | ✅ (دالة) | ✅ |

**ملاحظة:** على الاستضافة الثابتة تبقى صفحات `knet.html` و`verification.html`
و`creatprogect.html` متاحة بالمسار المباشر (البوابة `_private` تعمل في `serve.py` فقط).
