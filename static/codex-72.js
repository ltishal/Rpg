/* One short-lived worker per open codex. No network access or game mutations. */
'use strict';
let rows, ready;
const normalize = s => String(s ?? '').toLocaleLowerCase('ru').replace(/ё/g,'е');

async function cachedIndex(data) {
  const build = () => data.entries.map(e => normalize(e.join(' ')));
  if (!data.cache || !self.indexedDB || !self.crypto?.subtle) return build();
  try {
    const bytes = new TextEncoder().encode(JSON.stringify(data.entries));
    if (bytes.length > 3000000) return build();
    const digest = new Uint8Array(await crypto.subtle.digest('SHA-256',bytes));
    const key = data.party + ':' + digest.join('.');
    const db = await new Promise((resolve,reject) => {
      const open = indexedDB.open('rpg-codex-v1',1);
      open.onupgradeneeded = () => open.result.createObjectStore('index');
      open.onsuccess = () => resolve(open.result);
      open.onblocked = open.onerror = () => reject(new Error('cache unavailable'));
    });
    try {
      const stored = await new Promise((resolve,reject) => {
        const get = db.transaction('index').objectStore('index').get(key);
        get.onsuccess = () => resolve(get.result);
        get.onerror = () => reject(get.error);
      });
      if (Array.isArray(stored) && stored.length === data.entries.length &&
          stored.every(v => typeof v === 'string')) return stored;
      const index = build();
      const store = db.transaction('index','readwrite').objectStore('index');
      store.clear(); // at most one derived index per browser
      store.put(index,key);
      return index;
    } finally { db.close(); }
  } catch { return build(); }
}

self.onmessage = async ({data}) => {
  try {
    if (data.init) {
      rows = data.entries;
      ready = cachedIndex(data);
      return;
    }
    const index = await ready;
    const groups = new Map(data.kinds.map(k=>[k,[]]));
    const counts = {};
    let total = 0;
    for (let i=rows.length-1;i>=0;i--) {
      if ((data.category === 'all' || rows[i][0] === data.category) &&
          index[i].includes(data.query)) {
        const kind = rows[i][0];
        const group = groups.get(kind);
        if (group.length < data.limit) group.push(i);
        counts[kind] = (counts[kind] || 0) + 1;
        total++;
      }
    }
    const matches = [...groups.values()].flat().slice(0,data.limit);
    self.postMessage({seq:data.seq,matches,counts,total});
  } catch { self.postMessage({failed:true}); }
};
