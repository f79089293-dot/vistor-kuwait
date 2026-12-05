# -*- coding: utf-8 -*-
"""seed_products.py — تعبئة المنتجات تلقائياً مرة واحدة فقط.

يعمل في خيط خلفي عند إقلاع الخادم (serve.py):

  1. يسجّل الدخول بحساب البريد/كلمة المرور من متغيّرات البيئة.
  2. يتحقق من علامة `meta/seed` في قاعدة البيانات:
     إن كانت `done=true` يتوقف نهائياً — حتى لو حذف المدير المنتجات أو
     عدّلها لاحقاً فلن تُعاد التعبئة ولن يُخرب عمله.
  3. يقرأ عدد المنتجات:
     - 26 (أو أكثر) → يكتب العلامة ويتوقف (القاعدة سليمة).
     - أقل من 26 → يضيف المنتجات الناقصة من products-snapshot.json
       (بنفس المعرّفات، مع الصور والأسعار والتفاصيل) ثم يكتب العلامة.
  4. عند فشل الاتصال (شبكة/حصة) يعيد المحاولة بفاصل متزايد حتى ينجح،
     فالعلامة لا تُكتب إلا بعد نجاح فعلي.

العلامة في قاعدة البيانات نفسها (لا في ملف محلي) لأن ملفات الخادم تُفقد
عند كل نشر، بينما العلامة يجب أن تبقى للأبد.
"""
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import firebase_config

ROOT = os.path.dirname(os.path.abspath(__file__))
SNAPSHOT_FILE = os.path.join(ROOT, 'products-snapshot.json')
# علامة "تمت التعبئة" تُحفظ داخل مجموعة products نفسها (وثيقة محجوزة) حتى
# تعمل بقواعد الأمان التي تسمح بالكتابة في products فقط — دون الحاجة لمجموعة meta.
DEFAULT_FLAG_DOC = 'products/seed-state'
DEFAULT_VERSION_DOC = 'meta/products'   # تحسين اختياري (فشله غير حرج)
RESERVED_IDS = {'seed-state'}           # وثائق محجوزة لا تُعدّ منتجات

_state = {'status': 'idle', 'detail': None, 'count': None, 'added': None, 'at': None}


class HttpError(RuntimeError):
    def __init__(self, code, body):
        self.code = code
        self.body = body or ''
        super().__init__('HTTP %s %s' % (code, self.body[:200]))


def state():
    return dict(_state)


def _set(status, detail=None, **extra):
    _state.update({'status': status, 'detail': detail,
                   'at': datetime.now(timezone.utc).isoformat(timespec='seconds')})
    _state.update(extra)
    return dict(_state)


def _log(message):
    print('seed_products: %s' % message, flush=True)


def _env(*names, default=''):
    """أول متغيّر بيئة غير فارغ من الأسماء المعطاة."""
    for name in names:
        value = (os.environ.get(name) or '').strip()
        if value:
            return value
    return default


def _env_int(name, default):
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _now_iso():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')


def _http_json(method, url, payload=None, token=None, timeout=30):
    data = json.dumps(payload).encode('utf-8') if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header('Content-Type', 'application/json')
    if token:
        req.add_header('Authorization', 'Bearer ' + token)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode('utf-8')
    except urllib.error.HTTPError as exc:
        body = ''
        try:
            body = exc.read().decode('utf-8')
        except Exception:
            pass
        raise HttpError(exc.code, body) from None
    return json.loads(raw) if raw else {}


def _flag_doc():
    return _env('SEED_FLAG_DOC', default=DEFAULT_FLAG_DOC)


def _version_doc():
    return _env('SEED_VERSION_DOC', default=DEFAULT_VERSION_DOC)


def _doc_url(project, path):
    return ('https://firestore.googleapis.com/v1/projects/%s'
            '/databases/(default)/%s' % (project, path))


def _sign_in(api_key, email, password):
    url = ('https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key='
           + urllib.parse.quote(api_key))
    result = _http_json('POST', url, {
        'email': email, 'password': password, 'returnSecureToken': True,
    })
    token = result.get('idToken')
    if not token:
        raise RuntimeError('تسجيل الدخول لم يُرجع idToken')
    return token


def _load_snapshot():
    try:
        with open(SNAPSHOT_FILE, encoding='utf-8') as handle:
            data = json.load(handle)
    except Exception as exc:
        _log('تعذّر قراءة products-snapshot.json: %r' % exc)
        return []
    return [p for p in (data if isinstance(data, list) else [])
            if p.get('_id') and p.get('name') and p.get('price')]


def _seed_done(project, token):
    try:
        doc = _http_json('GET', _doc_url(project, 'documents/' + _flag_doc()), token=token)
    except HttpError as exc:
        if exc.code == 404:
            return False
        raise
    fields = doc.get('fields') or {}
    return bool((fields.get('done') or {}).get('booleanValue'))


def _list_products(project, token):
    result = _http_json('GET', _doc_url(project, 'documents/products?pageSize=300'),
                        token=token)
    return [d for d in (result.get('documents') or []) if _doc_id(d) not in RESERVED_IDS]


def _doc_id(document):
    return (document.get('name') or '').rsplit('/', 1)[-1]


def _product_fields(product, order):
    img = product.get('img') or ''
    return {'fields': {
        'name': {'stringValue': product.get('name') or ''},
        'desc': {'stringValue': product.get('desc') or ''},
        'price': {'stringValue': str(product.get('price') or '')},
        'img': {'stringValue': img},
        'imgPath': {'stringValue': img},
        'order': {'integerValue': str(int(order))},
        'createdAt': {'timestampValue': _now_iso()},
        'updatedAt': {'timestampValue': _now_iso()},
    }}


def _write_product(project, token, product, order):
    url = _doc_url(project, 'documents/products/' + urllib.parse.quote(product['_id']))
    _http_json('PATCH', url, _product_fields(product, order), token=token)


def _mark_done(project, token, count, source):
    body = {'fields': {
        'done': {'booleanValue': True},
        'count': {'integerValue': str(int(count))},
        'source': {'stringValue': source},
        'seededAt': {'timestampValue': _now_iso()},
    }}
    _http_json('PATCH', _doc_url(project, 'documents/' + _flag_doc()), body, token=token)


def _bump_cache_version(project, token):
    """رفع إصدار كاش المنتجات حتى يرى الزوار القائمة الجديدة فوراً.
    تحسين اختياري: فشله لا يُفشل التعبئة."""
    body = {'fields': {'version': {'stringValue': str(int(time.time() * 1000))}}}
    try:
        _http_json('PATCH', _doc_url(project, 'documents/' + _version_doc()), body, token=token)
    except Exception as exc:
        _log('تعذّر رفع إصدار الكاش (غير حرج): %r' % exc)


def run_once():
    """محاولة واحدة. تُرجع الحالة: disabled / already / done / seeded."""
    cfg = firebase_config.firebase_env()
    api_key = cfg.get('apiKey') or ''
    project = cfg.get('projectId') or ''
    # بيانات الدخول: SEED_* إن وُجدت، وإلا حساب اللوحة نفسه (مصدر واحد للمتغيّرات)
    email = (_env('SEED_EMAIL', 'FIREBASE_SEED_EMAIL')
             or (cfg.get('panelEmail') or '').strip())
    password = (_env('SEED_PASSWORD', 'FIREBASE_SEED_PASSWORD')
                or (cfg.get('panelPassword') or '').strip())

    if not api_key or not project:
        return _set('disabled', 'إعدادات Firebase غير متوفرة')
    if not email or not password:
        return _set('disabled',
                    'بيانات الدخول غير مضبوطة (FIREBASE_PANEL_EMAIL/PASSWORD '
                    'أو SEED_EMAIL/SEED_PASSWORD)')

    products = _load_snapshot()
    if not products:
        return _set('disabled', 'ملف المنتجات الاحتياطي فارغ')
    min_count = _env_int('SEED_MIN_PRODUCTS', len(products))

    token = _sign_in(api_key, email, password)

    try:
        already = _seed_done(project, token)
    except HttpError as exc:
        if exc.code == 403:
            return _set('error', 'قواعد Firestore تمنع الوصول إلى %s — أضف قاعدة '
                        'تسمح بالقراءة والكتابة لهذه المجموعة' % _flag_doc())
        raise
    if already:
        return _set('already', 'العلامة موجودة — لن تُعاد التعبئة')

    documents = _list_products(project, token)
    if len(documents) >= min_count:
        _mark_done(project, token, len(documents), 'existing')
        return _set('done', 'القاعدة تحتوي %d منتجاً — لا حاجة للتعبئة' % len(documents),
                    count=len(documents), added=0)

    existing = {_doc_id(d) for d in documents}
    added = 0
    for index, product in enumerate(products):
        if product['_id'] in existing:
            continue
        _write_product(project, token, product, index)
        added += 1

    total = len(documents) + added
    _mark_done(project, token, total, 'seeded')
    _bump_cache_version(project, token)
    _log('أُضيف %d منتجاً (الإجمالي %d)' % (added, total))
    return _set('seeded', 'أُضيف %d منتجاً من الملف الاحتياطي' % added,
                count=total, added=added)


def _loop():
    attempts = _env_int('SEED_MAX_ATTEMPTS', 48)
    base = _env_int('SEED_RETRY_SECONDS', 300)
    for attempt in range(1, attempts + 1):
        try:
            result = run_once()
        except HttpError as exc:
            if exc.code in (400, 401, 403):
                # بيانات دخول خاطئة أو صلاحيات مرفوضة: إعادة المحاولة لا تنفع
                _set('error', 'رفض المصادقة/الصلاحيات (%s) — تحقّق من '
                              'FIREBASE_PANEL_EMAIL/PASSWORD'
                     % exc.code)
                _log('توقف: %r' % exc)
                return
            _set('retry', repr(exc)[:300])
            _log('محاولة %d فشلت: %r' % (attempt, exc))
        except Exception as exc:
            _set('retry', repr(exc)[:300])
            _log('محاولة %d فشلت: %r' % (attempt, exc))
        else:
            _log('النتيجة: %s' % result)
            if result['status'] in ('seeded', 'done', 'already', 'disabled'):
                return
        time.sleep(min(base * attempt, 1800))


def start_background():
    """يبدأ التعبئة في الخلفية (مرة واحدة عند الإقلاع)."""
    if _env('SEED_PRODUCTS', '1').lower() in ('0', 'false', 'no', 'off'):
        _set('disabled', 'SEED_PRODUCTS=0')
        return
    threading.Thread(target=_loop, name='seed-products', daemon=True).start()


if __name__ == '__main__':
    # تشغيل يدوي لمرة واحدة: python3 seed_products.py
    try:
        print(json.dumps(run_once(), ensure_ascii=False, indent=2))
    except HttpError as exc:
        print(json.dumps({'status': 'error', 'code': exc.code,
                          'detail': exc.body[:300]}, ensure_ascii=False, indent=2))
        raise SystemExit(1)
