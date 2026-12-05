#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_dist.py — يبني مجلد النشر النظيف (dist/) للاستضافة الثابتة.

الاستضافة الثابتة تنشر كل ما في مجلد النشر. لذلك لا ننشر جذر المستودع
(فيه الكود والإعدادات)، بل ننسخ إلى dist/ ما يحتاجه الزائر فقط:
الصفحات والأصول وصفحات المنتجات المولّدة.

النتيجة: ملفات مثل serve.py و seed_products.py و products-snapshot.json
لا وجود لها في النشر إطلاقاً — حماية مضمونة بلا الاعتماد على قواعد redirect.

الاستخدام:
    python3 build_dist.py
"""
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(ROOT, 'dist')

PUBLIC_DIRS = ['assets', 'admin', 'product']
PUBLIC_FILES = [
    '404.html', 'index.html', 'cartepage.html', 'knet.html',
    'verification.html', 'creatprogect.html', 'prices.html',
    'terms.html', 'privacy.html', 'returns.html',
    'feed.xml', 'sitemap.xml', 'robots.txt', 'favicon.svg',
    '_redirects',   # يجب أن يكون داخل مجلد النشر ليقرأه Netlify
]


def build():
    if os.path.isdir(DIST):
        shutil.rmtree(DIST)
    os.makedirs(DIST)

    missing = []
    for name in PUBLIC_DIRS:
        source = os.path.join(ROOT, name)
        if os.path.isdir(source):
            shutil.copytree(source, os.path.join(DIST, name))
        else:
            missing.append(name + '/')

    for name in PUBLIC_FILES:
        source = os.path.join(ROOT, name)
        if os.path.isfile(source):
            shutil.copy2(source, os.path.join(DIST, name))
        else:
            missing.append(name)

    # ملفات تحقق الملكية (google*.html) وأي صفحة HTML إضافية في الجذر
    for name in sorted(os.listdir(ROOT)):
        path = os.path.join(ROOT, name)
        if (name.endswith('.html') and name not in PUBLIC_FILES
                and os.path.isfile(path)):
            shutil.copy2(path, os.path.join(DIST, name))

    leaked = [p for p in os.listdir(DIST)
              if p.endswith(('.py', '.md')) or p in ('Procfile', 'netlify.toml',
                                                     'products-snapshot.json')]
    if leaked:
        print('خطأ: ملفات غير عامة داخل dist: %s' % leaked)
        return 1

    pages = len([n for n in os.listdir(os.path.join(DIST, 'product'))
                 if n.endswith('.html')]) if os.path.isdir(os.path.join(DIST, 'product')) else 0
    print('dist/ جاهز — %d صفحة منتج%s' % (
        pages, (' | ناقص: ' + ', '.join(missing)) if missing else ''))
    return 0


if __name__ == '__main__':
    sys.exit(build())
