/**
 * products-store.js — طبقة المنتجات: قاعدة البيانات + كاش المتصفح + احتياطي ثابت.
 *
 * سلسلة العرض في صفحات الموقع:
 *   Firestore (مرة واحدة عند التحميل) → كاش localStorage → products-local.js
 *
 * كسر الكاش: وثيقة meta/products تحمل رقم إصدار. أي حفظ من اللوحة
 * (storeSaveProducts) يرفع الإصدار، فيُقارَن عند كل تحميل صفحة: إن اختلف
 * الإصدار يُجلب أحدث إصدار ويُخزَّن مجدداً، وإن تطابق يُعرض الكاش بلا قراءة
 * مجموعة المنتجات.
 */
(function () {
  var CACHE_KEY = 'zain_products_cache';
  var CACHE_SCHEMA = 2;
  var CACHE_MAX_AGE = 30 * 24 * 60 * 60 * 1000; // أقصى عمر للكاش: 30 يوماً
  var META_COLLECTION = 'meta';
  var META_DOC = 'products';
  // وثائق محجوزة في مجموعة products (حالة النظام) — ليست منتجات ولا تُحذف
  var RESERVED_IDS = { 'seed-state': true };

  function validOnly(list) {
    return (Array.isArray(list) ? list : []).filter(function (p) {
      return p && p.name && p.img && p.price && !RESERVED_IDS[p._id];
    });
  }

  function signature(list) {
    return list.map(function (p) {
      return [p._id || '', p.name || '', p.desc || '', p.price || '', p.img || ''].join('|');
    }).join('\n');
  }

  function firestoreAvailable() {
    return !!(window.db && typeof window.db.collection === 'function');
  }

  function readCache() {
    try {
      var raw = localStorage.getItem(CACHE_KEY);
      if (!raw) return null;
      var c = JSON.parse(raw);
      if (!c || c.schema !== CACHE_SCHEMA || !Array.isArray(c.products) || !c.products.length) return null;
      return c;
    } catch (e) {
      return null;
    }
  }

  function writeCache(products, version) {
    try {
      localStorage.setItem(CACHE_KEY, JSON.stringify({
        schema: CACHE_SCHEMA,
        savedAt: Date.now(),
        version: version || null,
        signature: signature(products),
        products: products
      }));
    } catch (e) {
      console.warn('products cache write failed:', e);
    }
  }

  function readVersion() {
    if (!firestoreAvailable()) return Promise.resolve(null);
    try {
      return window.db.collection(META_COLLECTION).doc(META_DOC).get()
        .then(function (doc) {
          if (!doc.exists) return null;
          var data = doc.data() || {};
          return data.version ? String(data.version) : null;
        })
        .catch(function () { return null; });
    } catch (e) {
      return Promise.resolve(null);
    }
  }

  function touchVersion(version) {
    if (!firestoreAvailable() || !version) return;
    try {
      window.db.collection(META_COLLECTION).doc(META_DOC)
        .set({
          version: String(version),
          updatedAt: firebase.firestore.FieldValue.serverTimestamp()
        }, { merge: true })
        .catch(function () {});
    } catch (e) {}
  }

  function readProducts() {
    if (!firestoreAvailable()) return Promise.resolve(null);
    var attempt = function (useOrder) {
      var col = window.db.collection('products');
      return (useOrder ? col.orderBy('order', 'asc') : col).get()
        .then(function (snap) {
          return validOnly(snap.docs.map(function (d) {
            return Object.assign({ _id: d.id }, d.data());
          }));
        });
    };
    return attempt(true).catch(function () {
      return attempt(false);
    }).catch(function (e) {
      console.warn('Firestore products read failed:', e);
      return null;
    });
  }

  /** كاش المتصفح الصالح فقط (لم يتجاوز أقصى عمر). */
  window.storeGetCachedProducts = function () {
    var c = readCache();
    if (!c) return null;
    if (Date.now() - c.savedAt > CACHE_MAX_AGE) return null;
    return c.products;
  };

  /** الاحتياطي: كاش (حتى القديم) ثم الملف الثابت products-local.js. */
  window.storeGetFallbackProducts = function () {
    var c = readCache();
    if (c) return c.products;
    if (Array.isArray(window.LOCAL_PRODUCTS) && window.LOCAL_PRODUCTS.length) {
      return validOnly(window.LOCAL_PRODUCTS);
    }
    return [];
  };

  /** قراءة المنتجات من قاعدة البيانات مع كسر الكاش عند تغيّر الإصدار.
   *  تُرجع null عند فشل القراءة (وليس احتياطياً) حتى لا تُحفظ بيانات قديمة فوق القاعدة. */
  window.storeGetProducts = async function () {
    if (!firestoreAvailable()) return null;
    var cached = readCache();
    var remoteVersion = await readVersion();
    if (cached && remoteVersion && cached.version === remoteVersion) {
      return cached.products;
    }
    var items = await readProducts();
    if (!items) return null;
    if (!items.length) return [];
    var version = remoteVersion || signature(items);
    writeCache(items, version);
    if (!remoteVersion) touchVersion(version);
    return items;
  };

  /** لصفحات العرض: قاعدة البيانات ← الكاش ← الملف الثابت. */
  window.storeLoadProducts = async function () {
    var cached = readCache();
    try {
      var items = await window.storeGetProducts();
      if (items && items.length) {
        var changed = !cached || cached.signature !== signature(items);
        return { products: items, source: changed ? 'db' : 'cache' };
      }
    } catch (e) {
      console.warn('products load failed:', e);
    }
    var fallback = window.storeGetFallbackProducts();
    return { products: fallback, source: fallback.length ? 'fallback' : 'empty' };
  };

  /** حفظ القائمة الكاملة (إضافة/تعديل/حذف/إعادة ترتيب) + رفع إصدار الكاش. */
  window.storeSaveProducts = async function (products) {
    if (!firestoreAvailable()) return false;
    try {
      var col = window.db.collection('products');
      var existing = await col.get();
      var batch = window.db.batch();
      var keepIds = new Set((products || []).filter(function (p) { return p._id; })
        .map(function (p) { return p._id; }));
      if (keepIds.size) {
        existing.docs.forEach(function (doc) {
          if (RESERVED_IDS[doc.id]) return;
          if (!keepIds.has(doc.id)) batch.delete(doc.ref);
        });
      }
      (products || []).forEach(function (p, i) {
        var data = {
          name: p.name, desc: p.desc, price: p.price, img: p.img,
          order: i,
          updatedAt: firebase.firestore.FieldValue.serverTimestamp()
        };
        if (p._id) {
          batch.set(col.doc(p._id), data, { merge: true });
        } else {
          batch.set(col.doc(), Object.assign({}, data, {
            createdAt: firebase.firestore.FieldValue.serverTimestamp()
          }));
        }
      });
      await batch.commit();
      touchVersion(String(Date.now()));
      try { localStorage.removeItem(CACHE_KEY); } catch (e) {}
      return true;
    } catch (e) {
      console.error('Firestore products save failed:', e);
      return false;
    }
  };

  /** متابعة لحظية: تُحدّث الكاش والإصدار مع كل تغيير. */
  window.storeWatchProducts = function (onChange) {
    if (!firestoreAvailable()) return function () {};
    var unsub = function () {};
    var attach = function (useOrder) {
      var col = window.db.collection('products');
      return (useOrder ? col.orderBy('order', 'asc') : col)
        .onSnapshot(function (snap) {
          var items = validOnly(snap.docs.map(function (d) {
            return Object.assign({ _id: d.id }, d.data());
          }));
          if (!items.length) return;
          var cached = readCache();
          var sig = signature(items);
          if (!cached || cached.signature !== sig) {
            writeCache(items, sig);
            touchVersion(sig);
          }
          onChange(items);
        }, function (err) {
          if (useOrder) {
            console.warn('products watch retry without order:', err && err.code);
            unsub = attach(false);
          } else {
            console.warn('products watch error:', err);
          }
        });
    };
    try {
      unsub = attach(true);
      return function () { try { unsub(); } catch (e) {} };
    } catch (e) {
      return function () {};
    }
  };
})();
