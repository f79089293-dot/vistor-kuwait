#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_static.py — توليد صفحات المنتجات الثابتة للنشر على استضافة ثابتة (Netlify)
----------------------------------------------------------------------------------
serve.py يولّد صفحات المنتجات ديناميكياً عند الطلب، وهذا لا يعمل على Netlify
(استضافة ملفات ثابتة). هنا نولّد الملفات فعلياً من products-snapshot.json:

  product/<id>/<slug>.html   ← صفحة تفاصيل المنتج
  prices.html                ← صفحة /prices
  feed.xml                   ← ملف Google Merchant Center
  sitemap.xml                ← خريطة الموقع (تُحدَّث بكل المنتجات الحالية)

الاستخدام:
    python3 build_static.py            # من products-snapshot.json (بدون شبكة)
    python3 build_static.py --fetch    # محاولة جلب أحدث المنتجات من Firestore أولاً
"""
import argparse
import base64
import binascii
import hashlib
import json
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

import product_page  # noqa: E402

SNAPSHOT_FILE = os.path.join(ROOT, 'products-snapshot.json')
PRODUCT_DIR = os.path.join(ROOT, 'product')
LOCAL_JS_FILE = os.path.join(ROOT, 'assets', 'js', 'products-local.js')
INDEX_FILE = os.path.join(ROOT, 'index.html')


def load_products(use_fetch=False):
    """المنتجات: Firestore (اختياري) ← اللقطة المحلية. لا يحتاج شبكة إلزامياً."""
    if use_fetch:
        try:
            products = product_page._fetch_products()
            if products:
                print('Firestore: تم جلب %d منتجاً' % len(products))
                return products
            print('Firestore أعاد قائمة فارغة — الرجوع إلى اللقطة')
        except Exception as exc:
            print('تعذّر الجلب من Firestore (%r) — الرجوع إلى اللقطة' % exc)
    products = product_page._read_disk_cache()
    if not products:
        print('فشل: لا توجد منتجات في أي مصدر.')
        return []
    print('اللقطة المحلية: %d منتجاً' % len(products))
    return products


def write_file(path, content, encoding='utf-8'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = 'wb' if isinstance(content, bytes) else 'w'
    kwargs = {} if isinstance(content, bytes) else {'encoding': encoding}
    with open(path, mode, **kwargs) as f:
        f.write(content)


def _abs_img(path):
    """مسار صورة مطلق ليعمل من أي عمق (الرئيسية وصفحات المنتجات)."""
    p = str(path or '').strip()
    if not p:
        return ''
    if p.startswith('http://') or p.startswith('https://') or p.startswith('//'):
        return p
    return p if p.startswith('/') else '/' + p


def build_products_local(products):
    """ملف الاحتياطي الثابت الذي يقرأه المتصفح عند فشل قاعدة البيانات.
    يحمل المنتجات كاملة (المعرّف، الاسم، الوصف، السعر، الصورة)."""
    payload = [{
        '_id': p.get('_id', ''),
        'name': p.get('name', ''),
        'desc': p.get('desc', ''),
        'price': str(p.get('price', '')),
        'img': _abs_img(p.get('img', '')),
    } for p in products]
    body = json.dumps(payload, ensure_ascii=False, separators=(',', ':'))
    content = ('/* مولّد تلقائياً من products-snapshot.json بواسطة build_static.py'
               ' — لا تُعدّله يدوياً */\nwindow.LOCAL_PRODUCTS = ' + body + ';\n')
    write_file(LOCAL_JS_FILE, content)
    bump_local_js_version(hashlib.sha1(body.encode('utf-8')).hexdigest()[:8])
    return len(payload)


def bump_local_js_version(digest):
    """رفع ?v= في index.html حتى لا يبقى الملف القديم في كاش المتصفح."""
    try:
        with open(INDEX_FILE, encoding='utf-8') as f:
            html = f.read()
        new = re.sub(r'(/assets/js/products-local\.js\?v=)[0-9A-Za-z._-]+',
                     lambda m: m.group(1) + digest, html)
        if new != html:
            with open(INDEX_FILE, 'w', encoding='utf-8') as f:
                f.write(new)
    except Exception as exc:
        print('تعذّر رفع إصدار products-local.js: %r' % exc)


IMAGE_DIR = os.path.join(ROOT, 'assets', 'images', 'products')
IMAGE_EXT = {
    'image/webp': 'webp', 'image/jpeg': 'jpg', 'image/jpg': 'jpg',
    'image/png': 'png', 'image/gif': 'gif', 'image/avif': 'avif',
    'image/svg+xml': 'svg',
}


def extract_data_images(products):
    """فكّ الصور المضمّنة (data:) إلى ملفات حقيقية.

    الصفحات الثابتة تشير إلى /product-img/<id> للصور المضمّنة، وهذا المسار
    يقدّمه serve.py فقط. على الاستضافة الثابتة نكتب الصورة كملف ونستبدل
    المسار، فتعمل الصور على Netlify وRailway بلا اختلاف.
    """
    extracted = 0
    for product in products:
        img = product.get('img') or ''
        if not img.startswith('data:'):
            continue
        match = re.match(r'data:([^;,]+)?(;base64)?,(.*)$', img, re.S)
        if not match:
            continue
        mime = (match.group(1) or 'image/png').lower()
        payload = match.group(3)
        try:
            raw = (base64.b64decode(payload, validate=False) if match.group(2)
                   else payload.encode('utf-8'))
        except (binascii.Error, ValueError):
            continue
        if not raw:
            continue
        digest = hashlib.sha1(raw).hexdigest()
        name = '%s.%s' % (digest, IMAGE_EXT.get(mime, 'bin'))
        rel = '/assets/images/products/' + name
        target = os.path.join(IMAGE_DIR, name)
        if not os.path.exists(target):
            os.makedirs(IMAGE_DIR, exist_ok=True)
            with open(target, 'wb') as handle:
                handle.write(raw)
        product['img'] = rel
        extracted += 1
    if extracted:
        print('صور مضمّنة فُكّت إلى ملفات: %d' % extracted)
    return extracted


def build(products, clean=True):
    if not products:
        return 1

    # قبل توليد الصفحات: تحويل أي صورة data: إلى ملف (حتى لا تُستخدم /product-img)
    extract_data_images(products)

    # تنظيف كامل: حذف كل صفحات المنتجات القديمة (بما فيها أسماء عربية سابقة)
    # لمنع تراكم ملفات يتيمة لا تُخدَم بشكل صحيح على الاستضافة الثابتة.
    if clean and os.path.isdir(PRODUCT_DIR):
        shutil.rmtree(PRODUCT_DIR, ignore_errors=True)

    # صفحة كل منتج: المسار مطابق لما تولّده product_url() في product_page.py
    # (معرّف + slug بصيغة ASCII فقط، بلا ترميز percent — يعمل على Netlify).
    for p in products:
        html = product_page.render_product_html(p, products)
        rel = product_page.product_url(p).lstrip('/')      # product/<id>/<slug>
        write_file(os.path.join(ROOT, rel + '.html'), html)

    write_file(os.path.join(ROOT, 'prices.html'), product_page.render_prices_html(products))
    write_file(os.path.join(ROOT, 'feed.xml'), product_page.render_feed_xml(products))
    write_file(os.path.join(ROOT, 'sitemap.xml'), product_page.render_sitemap_xml(products))
    local_count = build_products_local(products)

    print('صفحات المنتجات: %d' % len(products))
    print('prices.html + feed.xml + sitemap.xml + products-local.js (%d منتجاً احتياطياً)' % local_count)
    return 0


def main():
    ap = argparse.ArgumentParser(description='توليد صفحات المنتجات الثابتة')
    ap.add_argument('--fetch', action='store_true', help='محاولة جلب المنتجات من Firestore أولاً')
    args = ap.parse_args()
    return build(load_products(args.fetch))


if __name__ == '__main__':
    sys.exit(main())
