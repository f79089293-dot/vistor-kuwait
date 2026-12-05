/**
 * /healthz على Netlify (استضافة ثابتة) — نفس مخرجات serve.py على Railway.
 * يقرأ المنتجات من Firestore REST (قراءة عامة) ويستثني الوثيقة المحجوزة seed-state.
 * لا يحتوي أي سرّ: يحتاج FIREBASE_PROJECT_ID فقط.
 */
const RESERVED_IDS = new Set(['seed-state']);

function docId(name) {
  return String(name || '').split('/').pop();
}

export async function handler() {
  const project = process.env.FIREBASE_PROJECT_ID || '';
  const out = {
    version: 'netlify',
    products_count: null,
    products_fetch_error: null,
    seed: null
  };

  if (!project) {
    out.products_fetch_error = 'FIREBASE_PROJECT_ID غير مضبوط';
  } else {
    const base = 'https://firestore.googleapis.com/v1/projects/' + project +
                 '/databases/(default)/documents';
    try {
      const res = await fetch(base + '/products?pageSize=300');
      if (!res.ok) {
        const body = await res.text();
        throw new Error('HTTP ' + res.status + ' ' + body.slice(0, 200));
      }
      const data = await res.json();
      const docs = (data.documents || []).filter(function (d) {
        return !RESERVED_IDS.has(docId(d.name));
      });
      out.products_count = docs.length;

      try {
        const flagRes = await fetch(base + '/products/seed-state');
        if (flagRes.ok) {
          const flag = await flagRes.json();
          const fields = flag.fields || {};
          out.seed = {
            done: !!(fields.done && fields.done.booleanValue),
            count: fields.count ? Number(fields.count.integerValue) : null
          };
        } else if (flagRes.status === 404) {
          out.seed = { done: false };
        }
      } catch (e) {
        out.seed = null;
      }
    } catch (e) {
      out.products_fetch_error = String(e && e.message ? e.message : e);
    }
  }

  return {
    statusCode: 200,
    headers: {
      'Content-Type': 'application/json; charset=utf-8',
      'Cache-Control': 'no-store'
    },
    body: JSON.stringify(out)
  };
}
