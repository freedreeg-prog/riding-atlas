/* 서비스워커: 앱 셸은 캐시 우선, 데이터는 네트워크 우선, 지도 타일은 캐시 후 갱신 */
const VERSION = 'v3';
const SHELL = `shell-${VERSION}`;
const DATA = 'data';
const TILES = 'tiles';
const TILE_LIMIT = 3000;

const SHELL_FILES = [
  './', 'index.html', 'style.css', 'app.js', 'admin.js', 'manifest.webmanifest', 'icons/icon.svg',
  'https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.js',
  'https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.css',
];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(SHELL).then((c) => c.addAll(SHELL_FILES.map((u) => new Request(u, { cache: 'reload' })))).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k.startsWith('shell-') && k !== SHELL).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

async function trim(cacheName, max) {
  const c = await caches.open(cacheName);
  const keys = await c.keys();
  for (let i = 0; i < keys.length - max; i++) await c.delete(keys[i]);
}

self.addEventListener('fetch', (e) => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);

  // 내 데이터(장소·코스·사진): 네트워크 우선, 오프라인이면 캐시
  if (url.origin === location.origin && /\/(data|photos)\//.test(url.pathname)) {
    e.respondWith(
      fetch(req).then((res) => {
        const copy = res.clone();
        caches.open(DATA).then((c) => c.put(req, copy));
        return res;
      }).catch(() => caches.match(req)),
    );
    return;
  }

  // 지도 타일·스타일·폰트: 캐시 먼저 보여주고 뒤에서 갱신
  if (url.hostname === 'tiles.openfreemap.org') {
    e.respondWith(
      caches.open(TILES).then(async (c) => {
        const hit = await c.match(req);
        const net = fetch(req).then((res) => {
          if (res.ok) { c.put(req, res.clone()); trim(TILES, TILE_LIMIT); }
          return res;
        }).catch(() => hit);
        return hit || net;
      }),
    );
    return;
  }

  // 앱 셸: 캐시 우선
  e.respondWith(caches.match(req).then((hit) => hit || fetch(req)));
});
