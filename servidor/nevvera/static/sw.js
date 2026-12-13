// Guarda solo la carcasa del panel. Los datos (/api) siempre van a la red, nunca se guardan.
const CACHE = 'nevvera-v10';
const CASCARA = ['/', '/index.html', '/manifest.webmanifest', '/icon.svg', '/styles.css', '/charts.css', '/reports.css', '/app.js', '/charts.js', '/reports.js', '/admin.js'];
self.addEventListener('install', e => e.waitUntil(caches.open(CACHE).then(c => c.addAll(CASCARA))));
self.addEventListener('activate', e => e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k))))));
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (u.pathname.startsWith('/api/') || e.request.method !== 'GET') return;
  e.respondWith(fetch(e.request).then(r => { const c = r.clone(); caches.open(CACHE).then(ca => ca.put(e.request, c)); return r; })
    .catch(() => caches.match(e.request)));
});
