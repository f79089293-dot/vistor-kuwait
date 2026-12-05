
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

## توجيه العميل من اللوحة (ميزة مكتملة — Firestore)

**الوضع السابق:** الميزة نصف منفّذة. `redirectCustomer()` كانت في `assets/js/admin-panel.js`
(ملف **لا تحمّله** اللوحة المنشورة)، والاستماع للتوجيه كان في `knet.html` و`verification.html`
فقط عبر RTDB. النتيجة: اللوحة تقول «تم التوجيه» ولا يحدث شيء في الموقع.

**التنفيذ الحالي (قناة Firestore — نفس قناة القرار، تعمل بلا `databaseURL`):**

| الطرف | الملف | ماذا يفعل |
|---|---|---|
| اللوحة | `admin/assets/js/app.js` | قسم «توجيه العميل إلى صفحة» في نافذة المعلومات الشخصية → `sendRedirect()` يكتب `customers/{sid}.redirect = {page, at, id}` |
| الموقع | `assets/js/firebase-client.js` | مستمع عام `startRedirectListener` (يعمل في **كل** صفحة) → `window.handleRedirectCommand()` |
| الصفحات المولّدة | `product_page.py` → `_REDIRECT_WATCH` | صفحات المنتجات و`/prices` تحمّل الآن `firebase-env.js` + SDK + `firebase-client.js` (كانت بلا أي عميل فلا تستقبل التوجيه) |

**منع الحلقة (ثلاث طبقات):**
1. `clearRedirectField()` يحذف `redirect` من Firestore **قبل** الانتقال فلا يُقرأ بعد التحميل.
2. بصمة الأمر في `localStorage` (`zain_redirect_<sessionId>` = `id`) تمنع تنفيذ نفس الأمر مرتين.
3. تجاهل التوجيه إذا كانت الصفحة الهدف هي الصفحة الحالية (لا إعادة تحميل ذاتية)، وحماية `__redirectInFlight`.

**مُتحقَّق عملياً على محاكاة Railway:** index → /index.html، /prices → /cartepage.html،
صفحة منتج → /cartepage.html، نفس الصفحة → لا إعادة تحميل، والحقل يُحذف في كل الحالات.

**إصلاح جذري مصاحب — `serve.py` وملف env:**
`/assets/js/firebase-env.js` كان يُخدَم مغلّفاً بوسم `<script>…</script>` (صالح للحقن المضمّن فقط).
عند تحميله كملف خارجي في صفحات المنتجات/`prices` كان **خطأ صياغة** → `window.__FIREBASE_ENV__`
غير معرّف → يفشل العميل بصمت. أُضيفت `_env_js()` تُخرج JavaScript صالحاً
(`window.__FIREBASE_ENV__={…};`) وتُستخدم في مسار الملف، بينما الحقن المضمّن باقٍ كما هو.
(على Netlify `build_env_js.py` كان ينتج JS صالحاً أصلاً — الخلل في `serve.py` فقط.)

**مهم:** عند تعديل `firebase-client.js` ارفع `?v=` (الحالي `7`) في كل الصفحات **وفي
`_REDIRECT_WATCH` داخل `product_page.py`**، ثم `python3 build_static.py --fetch && python3 build_dist.py`.
عند تعديل `admin/assets/js/app.js` ارفع `?v=` في `admin/index.html` (الحالي `9`).

## 🔧 RTDB كان معطّلاً بصمت: وحدة database غير محمّلة (إصلاح جذري)

**العَرَض:** لوحة تحكم **خارجية** تكتب أمر التوجيه في RTDB
(`commands/{sessionId}/redirect`) — والعميل لا يتحرك إطلاقاً، بلا أي خطأ.

**السبب الجذري:** `assets/js/firebase-client.js` ينشئ `rtd` عبر
`firebase.database()`، لكن الصفحات تحمّل فقط `firebase-app/auth/firestore-compat`.
`firebase.database` غير معرّفة → الاستثناء يُلتقط → `rtd = _noopRef()`.
كل ما يمرّ بـ `rtd` كان **يُهمَل بصمت**: قراءة `commands/`، وكتابة `sessions/{id}`،
و`presence/`. (لهذا لم تكن اللوحات الخارجية ترى الزائر ولا توجّهه.)

**الحل:**
- `ensureDbLoaded`: تحميل `firebase-database-compat.js` ديناميكياً عند وجود `databaseURL`.
- داخل سلسلة `ensureAuthReady()`: بعد المصادقة يُعاد `rtd = firebase.database()`،
  فيكون المرجع حقيقياً قبل `initFirebaseSession()` وقبل `listenRtdRedirect()`.
- رُفع `firebase-client.js?v=` إلى **9**.

**كيف تتحقق سريعاً أن RTDB حقيقي وليس noop** (من وحدة تحكم المتصفح):
```js
ensureAuthReady().then(() => console.log(window.rtd.key, String(window.rtd.ref('/'))))
// حقيقي: null  https://<project>-default-rtdb.firebaseio.com
// noop  : null  [object Object]
```

**قناتا التوجيه المدعومتان الآن** (كلتاهما تُنفَّذ مرة واحدة ثم تُحذف):
| القناة | المسار | من يكتبها |
|---|---|---|
| Firestore | `customers/{sid}.redirect = {page,targetPage,at,id}` | اللوحة المدمجة (`admin/`) |
| RTDB | `commands/{sid}/redirect = {action,targetPage,redirectAt}` | اللوحات الخارجية |

**ملاحظة عن قواعد RTDB:** الحساب الحالي يقرأ `sessions/{id}` بنجاح لكن قراءة
`sessions` كاملة مرفوضة (`permission_denied`). إن لم تُظهر اللوحة الخارجية قائمة
الزوار، فالسبب قواعد RTDB لا الكود.

## 🚫 إصلاح «404 عند توجيه المدير» — لا يصل العميل إلى صفحة غير موجودة

**العَرَض:** عند توجيه العميل من اللوحة إلى صفحة، يفتح الموقع صفحة **404**.

**السبب:** العميل كان ينتقل إلى هدف اللوحة **حرفياً** (`window.location.href = target`).
اللوحات الخارجية تكتب أسماء مختلفة عن أسماء ملفاتنا:
`knet` بدل `knet.html`، أو `الدفع`، أو `صفحة التحقق`، أو روابط البوابة القديمة
`/p/<token>/knet.html`، أو اسم صفحة غير موجود → الملف غير موجود → 404.

**الحل (`assets/js/firebase-client.js`، قسم التوجيه):**
1. `PAGE_ALIASES`: خريطة أسماء إنجليزية/عربية → الملف الحقيقي
   (`knet|card|payment|الدفع` → `/knet.html`، `otp|verify|التحقق` → `/verification.html`،
   `cart|السلة` → `/cartepage.html`، `home|index|الرئيسية` → `/index.html`، …).
2. `resolveRedirectTarget()`: يزيل النطاق (يحتفظ بالمسار فقط)، ويزيل بادئة البوابة
   `/p/<token>/`، ويحذف `./`، ويجرّب الاسم مع/بدون `.html`، ويجريط بادئة «صفحة».
3. `navigateGuaranteed()`: **HEAD** قبل الانتقال؛ إن لم تكن الصفحة موجودة (غير 200)
   يجرّب `target.html` ثم **`/index.html`** — فلا يصل العميل إلى 404 أبداً من توجيه المدير.
4. حماية 404 اليدوية باقية كما هي: كتابة مسار خاطئ في شريط العنوان لا تُصلَح
   (الخادم يُرجع 404) — الإصلاح يخصّ أوامر التوجيه فقط.
5. `window.__lastRedirect = { raw, resolved }` للتشخيص من وحدة التحكم.

**اختبارات مُتحقَّق منها:** `knet` → `/knet.html` · `/p/abc/cartepage.html` → `/cartepage.html`
· `الدفع` → `/knet.html` · `صفحة التحقق` → `/verification.html` · هدف غير موجود → `/index.html`
(بلا 404) · عبر RTDB من صفحة خارجية: `knet` → `/knet.html`.

**مهم:** رُفع `firebase-client.js?v=` إلى **11**.
