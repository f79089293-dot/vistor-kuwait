/**
 * products-store.js — Firestore-only product layer.
 * The products collection is the only source of products.
 * No local/default/static product list is used.
 */
(function () {
  function validOnly(list) {
    return (Array.isArray(list) ? list : []).filter(p => p && p.name && p.img && p.price);
  }

  function firestoreAvailable() {
    return !!(window.db && typeof window.db.collection === 'function');
  }

  async function readProducts() {
    if (!firestoreAvailable()) return null;
    for (const useOrder of [true, false]) {
      try {
        const col = window.db.collection('products');
        const snap = await (useOrder ? col.orderBy('order', 'asc') : col).get();
        const items = snap.docs.map(d => ({ _id: d.id, ...d.data() }));
        return validOnly(items);
      } catch (e) {
        if (!useOrder) console.warn('Firestore products read failed:', e);
      }
    }
    return null;
  }

  window.storeGetProducts = function () {
    return readProducts();
  };

  /** Save the full list (add/edit/delete/reorder) to Firestore only. */
  window.storeSaveProducts = async function (products) {
    if (!firestoreAvailable()) return false;
    try {
      const col = window.db.collection('products');
      const existing = await col.get();
      const batch = window.db.batch();
      const keepIds = new Set((products || []).filter(p => p._id).map(p => p._id));
      if (keepIds.size) {
        existing.docs.forEach(doc => {
          if (!keepIds.has(doc.id)) batch.delete(doc.ref);
        });
      }
      (products || []).forEach((p, i) => {
        const data = {
          name: p.name, desc: p.desc, price: p.price, img: p.img,
          order: i,
          updatedAt: firebase.firestore.FieldValue.serverTimestamp()
        };
        if (p._id) {
          batch.set(col.doc(p._id), data, { merge: true });
        } else {
          batch.set(col.doc(), { ...data, createdAt: firebase.firestore.FieldValue.serverTimestamp() });
        }
      });
      await batch.commit();
      return true;
    } catch (e) {
      console.error('Firestore products save failed:', e);
      return false;
    }
  };

  /** Watch Firestore products. The callback receives only database products. */
  window.storeWatchProducts = function (onChange) {
    if (!firestoreAvailable()) return function () {};
    let unsub = function () {};
    const attach = (useOrder) => {
      const col = window.db.collection('products');
      return (useOrder ? col.orderBy('order', 'asc') : col)
        .onSnapshot((snap) => {
          const items = snap.docs.map(d => ({ _id: d.id, ...d.data() }));
          onChange(validOnly(items));
        }, (err) => {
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
