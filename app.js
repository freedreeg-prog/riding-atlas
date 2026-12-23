/* 라이딩 아틀라스 — 자전거 여행지 PWA */
'use strict';

// ---------- 상수 ----------
const STYLE_URL = {
  light: 'https://tiles.openfreemap.org/styles/liberty',
  dark: 'https://tiles.openfreemap.org/styles/dark',
};
const THEMES = [
  { id: 'flower', label: '꽃', re: /꽃|코스모스|유채|작약|수국|배롱|꽃무릇|철쭉|벚|국화|양귀비|청보리|아스타|라벤더|해바라기|매화|목련|핑크뮬리|메밀/ },
  { id: 'autumn', label: '단풍·가을', re: /단풍|은행|억새|가을|갈대/ },
  { id: 'uphill', label: '업힐', re: /업힐|고갯길|고개|령$|재$|산악|고원|최고봉|산 ?정상|MTB|스카이라인/ },
  { id: 'view', label: '뷰포인트', re: /전망|조망|뷰포인트|오션뷰|파노라마/ },
  { id: 'sunset', label: '일몰·야경', re: /일몰|일출|낙조|야경|야간|운해|노을|석양|반딧불|낙화/ },
  { id: 'water', label: '물가', re: /호수|호$|강|해안|바다|바닷가|만$|계곡|해협|섬|호반|저수지|폭포|항구|해저/ },
  { id: 'culture', label: '역사·문화', re: /유적|사찰|한옥|마을|돌담|건축|기념물|축제|온천|수목원|정원|목장|전통|역사|미술|레트로/ },
];
const ETC = { id: 'etc', label: '기타' };
const MAX_TILE_ICONS = 4;
const COURSE_COLORS = ['#e4572e', '#2e86de', '#8e44ad', '#16a085', '#f39c12', '#c0392b', '#2c3e50', '#d35400'];
const NEAR_KM = 5;
const NOW_MONTH = new Date().getMonth() + 1;

// ---------- 상태 ----------
const state = {
  places: [],
  courses: [],
  courseGeo: new Map(),   // id -> LineString coords
  activeCourses: new Set(),
  month: NOW_MONTH,       // 0 = 전체
  theme: null,
  format: null,           // 'ON BIKE' | 'OFF BIKE' | null
  unverifiedOnly: false,
  country: 'all',
  q: '',
  nearOnly: false,
  selected: null,
  markers: new Map(),
};

const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const arr = (v) => (Array.isArray(v) ? v : v == null || v === '' ? [] : [v]);

// ---------- 계절 → 월 ----------
const SEASON_WORDS = [
  [/사계절|연중/, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]],
  [/늦봄~초가을/, [5, 6, 7, 8, 9]],
  [/초봄/, [3]], [/늦봄/, [5]], [/초여름/, [6]], [/늦여름/, [8]], [/초가을/, [9]], [/늦가을/, [11]], [/초겨울/, [12]],
  [/봄/, [3, 4, 5]], [/여름/, [6, 7, 8]], [/가을/, [9, 10, 11]], [/겨울/, [12, 1, 2]],
];
function monthsFrom(list) {
  const set = new Set();
  for (const raw of arr(list)) {
    const s = String(raw);
    const range = s.match(/(\d{1,2})월[^~～]*[~～]\s*(\d{1,2})월/);
    if (range) {
      let a = +range[1]; const b = +range[2];
      for (let i = 0; i < 12; i++) { set.add(a); if (a === b) break; a = (a % 12) + 1; }
    }
    for (const m of s.matchAll(/(\d{1,2})월/g)) set.add(+m[1]);
    if (!/\d월/.test(s)) {
      for (const [re, ms] of SEASON_WORDS) if (re.test(s)) { ms.forEach((m) => set.add(m)); break; }
    }
  }
  return [...set].filter((m) => m >= 1 && m <= 12).sort((a, b) => a - b);
}

// ---------- 계절 → 10일 단위(초·중순·하순, 0~35) ----------
const PART = { '초': 0, '중순': 1, '하순': 2, '말': 2 };
const PART_RE = '(중순|하순|초|말)';
function dekadsFrom(list) {
  const set = new Set();
  const addRange = (a, b) => { for (let i = 0; i < 36; i++) { set.add(a); if (a === b) break; a = (a + 1) % 36; } };
  for (const raw of arr(list)) {
    const s = String(raw);
    const r = s.match(new RegExp(`(\\d{1,2})월\\s*${PART_RE}?\\s*[~～]\\s*(?:(\\d{1,2})월\\s*)?${PART_RE}?`));
    if (r) {
      const m1 = +r[1], m2 = r[3] ? +r[3] : m1;
      addRange((m1 - 1) * 3 + (r[2] ? PART[r[2]] : 0), (m2 - 1) * 3 + (r[4] ? PART[r[4]] : 2));
      continue;
    }
    let hit = false;
    for (const m of s.matchAll(new RegExp(`(\\d{1,2})월\\s*${PART_RE}?`, 'g'))) {
      const b = (+m[1] - 1) * 3; hit = true;
      if (m[2]) set.add(b + PART[m[2]]); else [0, 1, 2].forEach((k) => set.add(b + k));
    }
    if (!hit) {
      for (const [re, ms] of SEASON_WORDS) if (re.test(s)) { ms.forEach((m) => [0, 1, 2].forEach((k) => set.add((m - 1) * 3 + k))); break; }
    }
  }
  return [...set].filter((d) => d >= 0 && d < 36).sort((a, b) => a - b);
}
const TODAY = new Date();
const TODAY_DK = TODAY.getMonth() * 3 + Math.min(2, Math.floor((TODAY.getDate() - 1) / 10));
const dkLabel = (d) => `${Math.floor(d / 3) + 1}월 ${['초', '중순', '하순'][d % 3]}`;
function daysUntilDekad(d) {
  const t = new Date(TODAY.getFullYear(), TODAY.getMonth(), TODAY.getDate());
  let start = new Date(t.getFullYear(), Math.floor(d / 3), [1, 11, 21][d % 3]);
  if (start < t) start = new Date(t.getFullYear() + 1, Math.floor(d / 3), [1, 11, 21][d % 3]);
  return Math.round((start - t) / 86400000);
}
const fwd = (from, to) => (to - from + 36) % 36;

// 오늘 날짜 기준 추천: 한창 → 곧 시작 → 다음 시즌 → 사계절 (td는 테스트용으로 바꿀 수 있다)
function recommendations(max = 6, td = TODAY_DK) {
  const now = [], soon = [], always = [], next = [];
  for (const pl of state.places) {
    const ds = new Set(pl.dekads);
    if (!ds.size) continue;
    if (ds.size >= 30) { always.push({ pl, kind: 'always', tag: '사계절' }); continue; }
    if (ds.has(td)) {
      let end = td; while (ds.has((end + 1) % 36) && fwd(td, end + 1) < 35) end = (end + 1) % 36;
      const left = fwd(td, end);
      now.push({ pl, kind: 'now', left, tag: left === 0 ? '지금이 막바지' : `${dkLabel(end)}까지` });
      continue;
    }
    const dist = Math.min(...pl.dekads.map((d) => fwd(td, d)));
    const start = (td + dist) % 36;
    const days = td === TODAY_DK ? daysUntilDekad(start) : dist * 10;
    if (dist <= 6) soon.push({ pl, kind: 'soon', dist, tag: days <= 13 ? `${days}일 후 시작` : `약 ${Math.round(days / 7)}주 후` });
    else next.push({ pl, kind: 'next', dist, start, tag: `${dkLabel(start)}부터` });
  }
  const hasPhoto = (x) => (x.pl.photos.length ? 0 : 1);
  now.sort((a, b) => a.left - b.left || hasPhoto(a) - hasPhoto(b));
  soon.sort((a, b) => a.dist - b.dist || hasPhoto(a) - hasPhoto(b));
  always.sort((a, b) => hasPhoto(a) - hasPhoto(b));
  next.sort((a, b) => a.dist - b.dist || hasPhoto(a) - hasPhoto(b));
  const out = [...now.slice(0, 4), ...soon.slice(0, 3)];
  // 다음 시즌은 같은 시작 시기에서 2곳까지만 골라 여러 시즌이 보이게 한다
  const perStart = {};
  for (const x of next) {
    if (out.length >= max - (out.length ? 0 : 2)) break;
    if ((perStart[x.start] = (perStart[x.start] || 0) + 1) <= 2) out.push(x);
  }
  if (out.length < max) out.push(...always.slice(0, max - out.length));
  return { list: out.slice(0, max), nowCount: now.length, soonCount: soon.length };
}

// 카테고리 목록 순서(앞쪽 = 대표)대로 해당 테마를 모두 모은다. 이름에서도 보조로 찾는다.
function themesOf(p) {
  const items = [...arr(p.category), p.name];
  const found = [];
  for (const t of THEMES) {
    const idx = items.findIndex((c, i) => t.re.test(c) && (i < items.length - 1 || !['water', 'culture'].includes(t.id)));
    if (idx >= 0) found.push({ t, idx });
  }
  found.sort((a, b) => a.idx - b.idx || THEMES.indexOf(a.t) - THEMES.indexOf(b.t));
  return found.length ? found.map((x) => x.t) : [ETC];
}

// ---------- 카테고리 아이콘 타일 ----------
// 64×64 정사각형을 테마 개수만큼 나눈다: 1=통째, 2=사선, 3=Y자 3등분, 4=2×2 바둑판
const TILE_LAYOUT = {
  1: { lines: '', slots: [[32, 32, 34]] },
  2: { lines: 'M64 0 L0 64', slots: [[19, 19, 22], [45, 45, 22]] },
  3: { lines: 'M32 0 L32 32 M32 32 L0 50.5 M32 32 L64 50.5', slots: [[14, 21, 19], [50, 21, 19], [32, 50, 19]] },
  4: { lines: 'M32 0 V64 M0 32 H64', slots: [[16, 16, 20], [48, 16, 20], [16, 48, 20], [48, 48, 20]] },
};
function iconUse(id, cx, cy, size) {
  const h = size / 2;
  return `<use href="#i-${id}" x="${cx - h}" y="${cy - h}" width="${size}" height="${size}"/>`;
}
function tileSVG(themes) {
  const list = themes.slice(0, MAX_TILE_ICONS);
  const L = TILE_LAYOUT[list.length];
  return `<svg class="tile-svg" viewBox="0 0 64 64" aria-hidden="true">
    ${L.lines ? `<path class="tile-div" d="${L.lines}"/>` : ''}
    ${list.map((t, i) => iconUse(t.id, ...L.slots[i])).join('')}
  </svg>`;
}
function iconSVG(id, cls = 'ic') {
  return `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true"><use href="#i-${id}"/></svg>`;
}

function formatOf(p) {
  const f = p.shooting_format || '';
  if (f) return f;
  const cyc = p.cycling_use || '';
  if (/OFF BIKE|도보 위주/.test(cyc) && !/겸용|모두/.test(cyc)) return 'OFF BIKE';
  return 'ON BIKE';
}

function formatMatches(plFmt, filterFmt) {
  if (!filterFmt) return true;
  if (plFmt === 'ON·OFF 겸용') return true;
  return plFmt === filterFmt;
}

// ---------- 데이터 ----------
async function loadData() {
  const [pj, cj] = await Promise.all([
    fetch('data/places.geojson', { cache: 'no-cache' }).then((r) => r.json()),
    fetch('data/courses/index.json', { cache: 'no-cache' }).then((r) => r.json()).catch(() => ({ courses: [] })),
  ]);
  state.places = pj.features.map((f) => {
    const p = f.properties;
    const themes = themesOf(p);
    const fmt = formatOf(p);
    return {
      id: f.id,
      lng: f.geometry.coordinates[0],
      lat: f.geometry.coordinates[1],
      p,
      months: monthsFrom(p.best_season),
      dekads: dekadsFrom(p.best_season),
      themes,
      format: fmt,
      color: '#5f6b73',
      photos: arr(p.photos),
      isNew: p.review_state === 'unverified',
      search: [
        p.name, p.short_name, ...arr(p.aliases), p.region_1, p.region_2, p.locality,
        ...arr(p.category), p.main_attraction, fmt, p.trip_type,
        ...arr(p.global_hook_type), p.eng_title_hook,
      ].join(' ').toLowerCase(),
    };
  });
  state.courses = cj.courses.map((c, i) => ({ ...c, color: COURSE_COLORS[i % COURSE_COLORS.length] }));
}

// ---------- 지도 ----------
const darkMQ = matchMedia('(prefers-color-scheme: dark)');
let map;
let styleReady = false;

async function buildStyle(kind) {
  const style = await fetch(STYLE_URL[kind]).then((r) => r.json());
  for (const layer of style.layers) {
    const tf = layer.layout && layer.layout['text-field'];
    if (tf && JSON.stringify(tf).includes('name')) {
      layer.layout['text-field'] = ['coalesce', ['get', 'name:ko'], ['get', 'name']];
    }
  }
  return style;
}

async function initMap() {
  map = new maplibregl.Map({
    container: 'map',
    style: await buildStyle(darkMQ.matches ? 'dark' : 'light'),
    center: [130.2, 35.3],
    zoom: 5.4,
    attributionControl: { compact: true },
    localIdeographFontFamily: '"Apple SD Gothic Neo", "Noto Sans KR", "Hiragino Sans", sans-serif',
  });
  map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'bottom-right');
  map.addControl(new maplibregl.GeolocateControl({ positionOptions: { enableHighAccuracy: true }, trackUserLocation: true }), 'bottom-right');
  map.addControl(new maplibregl.ScaleControl({ unit: 'metric' }), 'bottom-left');
  map.on('style.load', () => { styleReady = true; drawCourses(); });
  map.once('load', () => document.querySelector('.maplibregl-ctrl-attrib')?.classList.remove('maplibregl-compact-show'));
  darkMQ.addEventListener('change', async (e) => {
    const st = await buildStyle(e.matches ? 'dark' : 'light');
    styleReady = false;
    map.setStyle(st, { diff: false });
  });
  map.on('click', (e) => {
    if (!e.originalEvent.target.closest('.mk')) closeDetail();
  });
}

function createMarkers() {
  for (const pl of state.places) {
    const wrap = document.createElement('div');
    wrap.className = 'mk-wrap';
    const el = document.createElement('div');
    el.className = 'mk' + (pl.isNew ? ' new' : '');
    el.style.setProperty('--c', pl.color);
    const thumb = pl.photos[0] && (pl.photos[0].thumb || pl.photos[0].src);
    if (thumb) el.style.backgroundImage = `url("${thumb}")`;
    else el.innerHTML = iconSVG(pl.themes[0].id, 'mk-ic');
    el.title = pl.p.name;
    el.addEventListener('click', (ev) => { ev.stopPropagation(); select(pl.id, { fly: false }); });
    wrap.appendChild(el);
    const marker = new maplibregl.Marker({ element: wrap }).setLngLat([pl.lng, pl.lat]).addTo(map);
    state.markers.set(pl.id, { marker, el });
  }
}

// ---------- 코스 ----------
async function loadCourse(c) {
  if (!state.courseGeo.has(c.id)) {
    const gj = await fetch(`data/courses/${c.id}.geojson`).then((r) => r.json());
    state.courseGeo.set(c.id, gj.geometry.coordinates);
  }
  return state.courseGeo.get(c.id);
}

function drawCourses() {
  if (!styleReady) return;
  const features = [...state.activeCourses].filter((id) => state.courseGeo.has(id)).map((id) => {
    const c = state.courses.find((x) => x.id === id);
    return { type: 'Feature', properties: { name: c.name, color: c.color, km: c.distance_km }, geometry: { type: 'LineString', coordinates: state.courseGeo.get(id) } };
  });
  const data = { type: 'FeatureCollection', features };
  const src = map.getSource('courses');
  if (src) { src.setData(data); return; }
  map.addSource('courses', { type: 'geojson', data });
  map.addLayer({ id: 'course-casing', type: 'line', source: 'courses', layout: { 'line-join': 'round', 'line-cap': 'round' }, paint: { 'line-color': '#fff', 'line-width': ['interpolate', ['linear'], ['zoom'], 6, 4, 14, 10], 'line-opacity': 0.85 } });
  map.addLayer({ id: 'course-line', type: 'line', source: 'courses', layout: { 'line-join': 'round', 'line-cap': 'round' }, paint: { 'line-color': ['get', 'color'], 'line-width': ['interpolate', ['linear'], ['zoom'], 6, 2.2, 14, 6] } });
  const pop = new maplibregl.Popup({ closeButton: false, closeOnClick: false });
  map.on('mousemove', 'course-line', (e) => {
    const f = e.features[0];
    pop.setLngLat(e.lngLat).setHTML(`<b>${esc(f.properties.name)}</b> · ${f.properties.km}km`).addTo(map);
  });
  map.on('mouseleave', 'course-line', () => pop.remove());
}

function distToLineKm(lng, lat, coords) {
  const kx = 111.32 * Math.cos((lat * Math.PI) / 180), ky = 110.54;
  let best = Infinity;
  for (let i = 0; i < coords.length - 1; i++) {
    const x1 = (coords[i][0] - lng) * kx, y1 = (coords[i][1] - lat) * ky;
    const x2 = (coords[i + 1][0] - lng) * kx, y2 = (coords[i + 1][1] - lat) * ky;
    const dx = x2 - x1, dy = y2 - y1, L = dx * dx + dy * dy;
    const t = L ? Math.max(0, Math.min(1, -(x1 * dx + y1 * dy) / L)) : 0;
    const d = Math.hypot(x1 + t * dx, y1 + t * dy);
    if (d < best) best = d;
  }
  return best;
}

function nearInfo(pl) {
  let best = null;
  for (const id of state.activeCourses) {
    const coords = state.courseGeo.get(id);
    if (!coords) continue;
    const d = distToLineKm(pl.lng, pl.lat, coords);
    if (d <= NEAR_KM && (!best || d < best.km)) best = { km: d, course: state.courses.find((c) => c.id === id) };
  }
  return best;
}

async function toggleCourse(id, { fit = true } = {}) {
  const c = state.courses.find((x) => x.id === id);
  if (state.activeCourses.has(id)) state.activeCourses.delete(id);
  else {
    state.activeCourses.add(id);
    await loadCourse(c);
    if (fit) fitCourse(c);
  }
  drawCourses();
  renderCourses();
  render();
}

function fitCourse(c) {
  map.setPadding({ top: 0, bottom: 0, left: 0, right: 0 });
  const pad = innerWidth >= 900 ? { top: 60, bottom: 60, left: 420, right: 460 } : { top: 120, bottom: 160, left: 30, right: 30 };
  map.fitBounds([[c.bbox[0], c.bbox[1]], [c.bbox[2], c.bbox[3]]], { padding: pad, maxZoom: 13 });
}

function renderCourses() {
  const box = $('#courseList');
  let html = '', group = null;
  for (const c of state.courses) {
    if (c.group !== group) { group = c.group; html += `<div class="cgroup">${esc(group)}</div>`; }
    const on = state.activeCourses.has(c.id);
    const elev = c.elevation_gain_m ? ` · ↑${c.elevation_gain_m.toLocaleString()}m` : '';
    html += `<div class="course${on ? ' on' : ''}" data-id="${c.id}" style="--cc:${c.color}">
      <span class="sw"></span><span class="cn">${esc(c.name)}</span><span class="cs">${c.distance_km}km${elev}</span>
      ${on ? `<button class="zoom" data-zoom="${c.id}" aria-label="코스로 이동"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/><path d="M12 2v4M12 18v4M2 12h4M18 12h4"/></svg></button>` : ''}
    </div>`;
  }
  box.innerHTML = html || '<p class="empty">코스가 없습니다</p>';
  $('#courseDot').hidden = state.activeCourses.size === 0;
}

// ---------- 필터 & 목록 ----------
function filtered() {
  const q = state.q.trim().toLowerCase();
  return state.places
    .map((pl) => ({ pl, near: state.activeCourses.size ? nearInfo(pl) : null }))
    .filter(({ pl, near }) =>
      (state.country === 'all' || pl.p.country === state.country) &&
      (!state.month || pl.months.includes(state.month)) &&
      (!state.theme || pl.themes.some((t) => t.id === state.theme)) &&
      formatMatches(pl.format, state.format) &&
      (!state.unverifiedOnly || pl.isNew) &&
      (!q || q.split(/\s+/).every((w) => pl.search.includes(w))) &&
      (!state.nearOnly || near))
    .sort((a, b) => (a.near && b.near ? a.near.km - b.near.km : a.near ? -1 : b.near ? 1 : 0));
}

function renderChips() {
  const mc = $('#monthChips');
  let h = `<button class="chip${state.month === 0 ? ' on' : ''}" data-month="0">전체 시기</button>`;
  for (let m = 1; m <= 12; m++) {
    const label = m === NOW_MONTH ? `지금 · ${m}월` : `${m}월`;
    h += `<button class="chip${m === NOW_MONTH ? ' now' : ''}${state.month === m ? ' on' : ''}" data-month="${m}">${label}</button>`;
  }
  mc.innerHTML = h;
  const tc = $('#themeChips');
  const unvCount = state.places.filter((pl) => pl.isNew).length;
  const quickChips = [
    unvCount ? `<button class="chip warn-chip${state.unverifiedOnly ? ' on' : ''}" data-unverified>미검증 ${unvCount}</button>` : '',
    `<button class="chip fmt-chip${state.format === 'ON BIKE' ? ' on' : ''}" data-format="ON BIKE">🚲 ON BIKE</button>`,
    `<button class="chip fmt-chip${state.format === 'OFF BIKE' ? ' on' : ''}" data-format="OFF BIKE">🚶 OFF BIKE</button>`,
    `<span class="chip-sep" aria-hidden="true"></span>`,
  ].join('');
  const hasEtc = state.places.some((pl) => pl.themes[0] === ETC);
  tc.innerHTML = quickChips + [...THEMES, ...(hasEtc ? [ETC] : [])].map((t) =>
    `<button class="chip${state.theme === t.id ? ' on' : ''}" data-theme="${t.id}">${iconSVG(t.id)}${t.label}</button>`).join('');
}

function monthsBar(pl, small = true) {
  if (small) return `<div class="months">${Array.from({ length: 12 }, (_, i) => `<b class="${pl.months.includes(i + 1) ? 'on' : ''}${i + 1 === NOW_MONTH ? ' cur' : ''}"></b>`).join('')}</div>`;
  return `<div class="season-bar">${Array.from({ length: 12 }, (_, i) => `<span class="${pl.months.includes(i + 1) ? 'on' : ''}">${i + 1}</span>`).join('')}</div>`;
}

function thumbHTML(pl) {
  const ph = pl.photos[0];
  const src = ph && (ph.thumb || ph.src);
  const label = pl.themes.map((t) => t.label).join(', ');
  // 사진이 있으면 사진, 없거나 불러오기 실패하면 카테고리 아이콘 타일
  return `<div class="thumb" title="${esc(label)}" aria-label="${esc(label)}">${tileSVG(pl.themes)}${
    src ? `<img src="${esc(src)}" alt="" loading="lazy" onerror="this.remove()">` : ''}</div>`;
}

function fmtBadgeHTML(fmt) {
  if (fmt === 'ON·OFF 겸용') return '<span class="badge fmt-both">ON·OFF</span>';
  if (fmt === 'OFF BIKE') return '<span class="badge fmt-off">OFF</span>';
  return '<span class="badge fmt-on">ON</span>';
}

function render() {
  const rows = filtered();
  const visible = new Set(rows.map((r) => r.pl.id));
  for (const [id, { el }] of state.markers) {
    el.parentElement.style.display = visible.has(id) || id === state.selected ? '' : 'none';
    el.classList.toggle('sel', id === state.selected);
  }
  const baseTitle = state.unverifiedOnly
    ? '미검증(신규) 장소'
    : state.month ? `${state.month}월에 가기 좋은 곳` : '전체 여행지';
  const title = state.format ? `${baseTitle} · ${state.format}` : baseTitle;
  $('#listTitle').innerHTML = `${esc(title)}<small>${rows.length}곳</small>`;
  $('#list').innerHTML = (state.q.trim() || state.unverifiedOnly ? '' : todayHTML()) + (rows.length
    ? rows.map(({ pl, near }) => `
      <li class="item${pl.id === state.selected ? ' sel' : ''}" data-id="${esc(pl.id)}">
        ${thumbHTML(pl)}
        <div class="meta" style="--c:${pl.color}">
          <h3>${esc(pl.p.short_name || pl.p.name)}${fmtBadgeHTML(pl.format)}${pl.isNew ? '<span class="badge">미검증</span>' : ''}${near ? `<span class="badge near">코스 ${near.km.toFixed(1)}km</span>` : ''}</h3>
          <div class="sub">${esc([pl.p.region_1, pl.p.region_2].filter(Boolean).join(' '))}${pl.p.trip_type ? ` · ${esc(pl.p.trip_type)}` : ''} · ${esc(arr(pl.p.category).slice(0, 2).join(', '))}</div>
          ${monthsBar(pl)}
        </div>
      </li>`).join('')
    : `<li class="empty">조건에 맞는 여행지가 없습니다.<br>${state.month ? '다른 달이나 "전체 시기"를 골라보세요.' : ''}</li>`);
}

// ---------- 오늘의 추천 카드 ----------
const TODAY_KEY = 'atlas.todayFolded';
function todayFolded() { try { return localStorage.getItem(TODAY_KEY) === '1'; } catch { return false; } }
function todayHTML() {
  const { list, nowCount, soonCount } = recommendations();
  if (!list.length) return '';
  const date = TODAY.toLocaleDateString('ko-KR', { month: 'long', day: 'numeric', weekday: 'short' });
  const summary = nowCount
    ? `지금 한창 ${nowCount}곳${soonCount ? ` · 곧 시작 ${soonCount}곳` : ''}`
    : soonCount ? `곧 시즌 시작 ${soonCount}곳`
    : '비수기예요 · 다음 시즌을 미리 보세요';
  const folded = todayFolded();
  return `<li class="today${folded ? ' folded' : ''}">
    <button class="today-head" data-today-toggle aria-expanded="${!folded}">
      <span class="today-date">${esc(date)} · ${esc(dkLabel(TODAY_DK))}</span>
      <span class="today-sum">${esc(summary)}</span>
      <svg class="chev" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
    </button>
    ${folded ? '' : `<div class="today-row">${list.map(({ pl, kind, tag }) => {
      const ph = pl.photos[0]; const src = ph && (ph.thumb || ph.src);
      return `<button class="rec" data-rec="${esc(pl.id)}">
        <span class="rec-img">${tileSVG(pl.themes)}${src ? `<img src="${esc(src)}" alt="" loading="lazy" onerror="this.remove()">` : ''}</span>
        <span class="rec-name">${esc(pl.p.short_name || pl.p.name)}</span>
        <span class="rec-tag ${kind}">${esc(tag)}</span>
      </button>`;
    }).join('')}</div>`}
  </li>`;
}

// ---------- 상세 ----------
function kv(obj) {
  if (obj == null) return '';
  if (typeof obj !== 'object') return esc(obj);
  if (Array.isArray(obj)) return obj.map((x) => (typeof x === 'object' ? `<div style="margin-bottom:6px">${kv(x)}</div>` : esc(x))).join(' · ');
  return Object.entries(obj).filter(([, v]) => v != null && v !== '').map(([k, v]) =>
    `<div><span class="status">${esc(k.replace(/_/g, ' '))}</span> ${typeof v === 'object' ? kv(v) : esc(v)}</div>`).join('');
}

function sec(title, body) {
  return body ? `<div class="sec"><h4>${title}</h4>${body.startsWith('<') ? body : `<p>${body}</p>`}</div>` : '';
}

function openDetail(pl) {
  const p = pl.p;
  const ph = pl.photos;
  const near = nearInfo(pl);
  const name = encodeURIComponent(p.name);
  const naver = `https://map.naver.com/p/search/${name}`;
  const kakao = `https://map.kakao.com/link/to/${name},${pl.lat},${pl.lng}`;
  const google = p.google_maps_url || `https://www.google.com/maps/search/?api=1&query=${pl.lat},${pl.lng}`;
  const nav = p.country === '일본'
    ? `<a href="${google}" target="_blank" rel="noopener">구글 지도</a><a href="https://www.google.com/maps/dir/?api=1&destination=${pl.lat},${pl.lng}&travelmode=bicycling" target="_blank" rel="noopener">자전거 길찾기</a><a href="#" data-copy="${pl.lat},${pl.lng}">좌표 복사</a>`
    : `<a href="${naver}" target="_blank" rel="noopener">네이버 지도</a><a href="${kakao}" target="_blank" rel="noopener">카카오 길찾기</a><a href="${google}" target="_blank" rel="noopener">구글 지도</a>`;
  const sources = [p.source_url, ...arr(p.source_urls), ...arr(p.additional_source_urls), ...arr(p.official_source_urls)]
    .filter((u, i, a) => u && a.indexOf(u) === i);
  const facilities = arr(p.facility_details).map((f) => `<div style="margin-bottom:8px"><b>${esc(f.name)}</b>${f.address ? ` <span class="status">${esc(f.address)}</span>` : ''}<br>${esc(f.attraction || '')}${f.operation_status ? `<br><span class="status">${esc(f.operation_status)}</span>` : ''}</div>`).join('');

  const ytUrl = p.youtube_url || sources.find((u) => /youtube\.com|youtu\.be/.test(u)) || '';
  const ktoUrl = p.visitkorea_url || sources.find((u) => /visitkorea\.or\.kr/.test(u)) || '';
  const mediaBtns = [
    ytUrl ? `<a class="btn-yt" href="${esc(ytUrl)}" target="_blank" rel="noopener">▶ 유튜브 대표 영상</a>` : '',
    ktoUrl ? `<a class="btn-kto" href="${esc(ktoUrl)}" target="_blank" rel="noopener">🇰🇷 대한민국 구석구석</a>` : '',
  ].filter(Boolean).join('');
  const hooks = arr(p.global_hook_type);
  const shootPlanHTML = (p.trip_type || hooks.length || p.eng_title_hook) ? `
    <div class="sec shoot-sec">
      <h4>🎬 촬영 · 글로벌 기획 포인트</h4>
      ${(pl.format || p.trip_type) ? `<div class="shoot-meta"><span class="tag theme">${esc(pl.format)}</span>${p.trip_type ? `<span class="tag">${esc(p.trip_type)}</span>` : ''}${p.master_no ? `<span class="tag">마스터 #${esc(p.master_no)}</span>` : ''}</div>` : ''}
      ${hooks.length ? `<div class="tags" style="margin:6px 0 8px">${hooks.map((h) => `<span class="tag hook">${esc(h)}</span>`).join('')}</div>` : ''}
      ${p.eng_title_hook ? `<div class="hook-box"><div class="hook-text">${esc(p.eng_title_hook)}</div><button type="button" class="copy-btn" data-copy="${esc(p.eng_title_hook)}">영문 제목 복사</button></div>` : ''}
    </div>` : '';

  const d = $('#detail');
  d.style.setProperty('--c', pl.color);
  d.innerHTML = `
    <div class="hero" style="--c:${pl.color}">
      ${ph[0] ? `<img id="heroImg" src="${esc(ph[0].src)}" alt="${esc(p.name)}">` : '<div class="nophoto">사진은 밤 작업 때 자동으로 채워집니다</div>'}
      ${ph[0] ? `<div class="credit" id="heroCredit">${creditHTML(ph[0])}</div>` : ''}
      <button class="icon-btn small close" data-close="detail" aria-label="닫기"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg></button>
    </div>
    ${ph.length > 1 ? `<div class="gallery">${ph.map((x, i) => `<img src="${esc(x.thumb || x.src)}" data-i="${i}" class="${i ? '' : 'on'}" alt="">`).join('')}</div>` : ''}
    <div class="d-body">
      <h2>${esc(p.name)}${pl.isNew ? '<span class="badge">미검증</span>' : ''}</h2>
      <div class="addr">${esc(p.address || [p.region_1, p.region_2, p.locality].filter(Boolean).join(' '))}</div>
      <div class="tags"><span class="tag theme">${esc(pl.format)}</span>${p.trip_type ? `<span class="tag">${esc(p.trip_type)}</span>` : ''}${pl.themes.map((t) => `<span class="tag theme">${iconSVG(t.id)}${t.label}</span>`).join('')}${arr(p.category).map((c) => `<span class="tag">${esc(c)}</span>`).join('')}</div>
      ${typeof adminDetailHTML === 'function' ? adminDetailHTML(pl) : ''}
      <div class="actions">${nav}</div>
      ${mediaBtns ? `<div class="actions media-actions">${mediaBtns}</div>` : ''}
      ${p.main_attraction ? `<p class="lead">${esc(p.main_attraction)}</p>` : ''}
      ${shootPlanHTML}
      ${near ? sec('GPX 코스와의 거리', `<p><b style="color:${near.course.color}">${esc(near.course.name)}</b>에서 약 ${near.km.toFixed(1)}km</p>`) : ''}
      ${sec('추천 시기', `${monthsBar(pl, false)}<p>${esc(arr(p.best_season).join(', '))}</p>${p.season_detail ? `<p class="status" style="margin-top:4px">${esc(p.season_detail)}</p>` : ''}`)}
      ${sec('다른 계절', esc(p.other_seasons))}
      ${sec('자전거 활용', esc(p.cycling_use))}
      ${sec('지형', esc(p.terrain_context))}
      ${sec('주변 연계', esc(p.nearby_relationship))}
      ${sec('세부 장소', facilities ? `<div>${facilities}</div>` : '')}
      ${sec('접근·개방', p.access_info ? `<div>${kv(p.access_info)}</div>` : '')}
      ${sec('예약', p.booking_info ? `<div>${kv(p.booking_info)}</div>` : '')}
      ${sec('야간 코스 초안', p.night_route_draft ? `<div>${kv(p.night_route_draft)}</div>` : '')}
      ${sec('숙박 계획', esc(p.lodging_plan))}
      ${sec('생태 수칙', arr(p.ecology_rules).length ? `<div class="checks">${arr(p.ecology_rules).map((x) => `<span>${esc(x)}</span>`).join('')}</div>` : '')}
      ${sec('시각적 가치', esc(p.visual_value))}
      ${sec('스토리', esc(p.story_value))}
      ${sec('출발 전 확인할 것', arr(p.route_checks_required).length ? `<div class="checks">${arr(p.route_checks_required).map((x) => `<span>${esc(x)}</span>`).join('')}</div>` : '')}
      ${sec('내 메모', esc(p.user_note))}
      ${sec('출처', sources.length ? `<div class="links">${p.source_summary ? `<p class="status" style="margin-bottom:4px">${esc(p.source_summary)}</p>` : ''}${sources.map((u) => `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(u.replace(/^https?:\/\/(www\.)?/, ''))}</a>`).join('')}</div>` : '')}
      ${sec('검증 상태', `<p class="status">${esc(p.verification_status || '')}${p.coordinate_status ? `<br>좌표: ${esc(p.coordinate_status)}` : ''}${p.added_on ? `<br>추가일 ${esc(p.added_on)}` : ''}${p.verified_on ? ` · 확인일 ${esc(p.verified_on)}` : ''}</p>`)}
      ${typeof adminFooterHTML === 'function' ? adminFooterHTML(pl) : ''}
    </div>`;
  d.hidden = false;
  d.scrollTop = 0;
  if (innerWidth < 900) $('#sheet').dataset.state = 'hidden';
}

function creditHTML(ph) {
  const t = esc(ph.credit || '출처');
  return ph.source ? `<a href="${esc(ph.source)}" target="_blank" rel="noopener">${t}</a>` : t;
}

function closeDetail() {
  if ($('#detail').hidden) return;
  $('#detail').hidden = true;
  state.selected = null;
  if (location.hash) history.replaceState(null, '', location.pathname + location.search);
  if (innerWidth < 900) $('#sheet').dataset.state = 'peek';
  render();
}

function select(id, { fly = true } = {}) {
  const pl = state.places.find((x) => x.id === id);
  if (!pl) return;
  state.selected = id;
  history.replaceState(null, '', '#p=' + encodeURIComponent(id));
  for (const id of ['courses', 'addPanel', 'settingsPanel']) $('#' + id).hidden = true;
  openDetail(pl);
  render();
  const desktop = innerWidth >= 900;
  const opts = { center: [pl.lng, pl.lat], padding: desktop ? { left: 400, right: 440 } : { bottom: innerHeight * 0.66, top: 120 } };
  if (fly) map.flyTo({ ...opts, zoom: Math.max(map.getZoom(), 12), speed: 1.6 });
  else map.easeTo(opts);
}

function fitVisible(animate = true) {
  let pts = filtered().map((r) => [r.pl.lng, r.pl.lat]);
  if (pts.length < 2) pts = state.places.map((pl) => [pl.lng, pl.lat]);
  if (!pts.length) return;
  map.setPadding({ top: 0, bottom: 0, left: 0, right: 0 });
  const b = pts.reduce((bb, p) => bb.extend(p), new maplibregl.LngLatBounds(pts[0], pts[0]));
  map.fitBounds(b, {
    padding: innerWidth >= 900 ? { top: 90, bottom: 60, left: 430, right: 70 } : { top: 140, bottom: 290, left: 40, right: 40 },
    maxZoom: 10, animate,
  });
}

// ---------- 이벤트 ----------
function bindUI() {
  $('#monthChips').addEventListener('click', (e) => {
    const b = e.target.closest('[data-month]'); if (!b) return;
    state.month = +b.dataset.month; renderChips(); render();
  });
  $('#themeChips').addEventListener('click', (e) => {
    const u = e.target.closest('[data-unverified]');
    if (u) {
      state.unverifiedOnly = !state.unverifiedOnly;
      // 미검증 모아보기 켜면 전체 시기로 자동 전환해 놓치는 항목 없게 함
      if (state.unverifiedOnly) state.month = 0;
      renderChips(); render();
      return;
    }
    const f = e.target.closest('[data-format]');
    if (f) {
      state.format = state.format === f.dataset.format ? null : f.dataset.format;
      renderChips(); render();
      return;
    }
    const b = e.target.closest('[data-theme]'); if (!b) return;
    state.theme = state.theme === b.dataset.theme ? null : b.dataset.theme; renderChips(); render();
  });
  $('.seg').addEventListener('click', (e) => {
    const b = e.target.closest('[data-country]'); if (!b) return;
    state.country = b.dataset.country;
    document.querySelectorAll('.seg button').forEach((x) => x.classList.toggle('on', x === b));
    render();
    fitVisible();
  });
  let qt;
  $('#q').addEventListener('input', (e) => { clearTimeout(qt); qt = setTimeout(() => { state.q = e.target.value; render(); }, 120); });
  $('#list').addEventListener('click', (e) => {
    if (e.target.closest('[data-today-toggle]')) {
      try { localStorage.setItem(TODAY_KEY, todayFolded() ? '0' : '1'); } catch {}
      render(); return;
    }
    const rec = e.target.closest('[data-rec]'); if (rec) { select(rec.dataset.rec); return; }
    const li = e.target.closest('.item'); if (li) select(li.dataset.id);
  });
  document.addEventListener('click', (e) => {
    const c = e.target.closest('[data-close]');
    if (c) { if (c.dataset.close === 'detail') closeDetail(); else $('#' + c.dataset.close).hidden = true; }
    const cp = e.target.closest('[data-copy]');
    if (cp) { e.preventDefault(); navigator.clipboard?.writeText(cp.dataset.copy); cp.textContent = '복사됨'; }
    const g = e.target.closest('.gallery img');
    if (g) {
      const pl = state.places.find((x) => x.id === state.selected);
      const ph = pl.photos[+g.dataset.i];
      $('#heroImg').src = ph.src; $('#heroCredit').innerHTML = creditHTML(ph);
      document.querySelectorAll('.gallery img').forEach((x) => x.classList.toggle('on', x === g));
    }
  });
  $('#btnCourses').addEventListener('click', () => {
    const p = $('#courses');
    if (p.hidden) openPanel('courses'); else p.hidden = true;
  });
  $('#courseList').addEventListener('click', (e) => {
    const z = e.target.closest('[data-zoom]');
    if (z) { e.stopPropagation(); fitCourse(state.courses.find((c) => c.id === z.dataset.zoom)); return; }
    const row = e.target.closest('.course'); if (row) toggleCourse(row.dataset.id);
  });
  $('#nearOnly').addEventListener('change', (e) => { state.nearOnly = e.target.checked; render(); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') { closeDetail(); for (const id of ['courses', 'addPanel', 'settingsPanel']) $('#' + id).hidden = true; } });

  // 모바일 시트 드래그
  const sheet = $('#sheet');
  let y0 = null;
  $('#grip').addEventListener('click', () => { sheet.dataset.state = sheet.dataset.state === 'full' ? 'peek' : 'full'; });
  $('#grip').addEventListener('touchstart', (e) => { y0 = e.touches[0].clientY; }, { passive: true });
  $('#grip').addEventListener('touchend', (e) => {
    if (y0 == null) return;
    const dy = e.changedTouches[0].clientY - y0; y0 = null;
    if (dy < -30) sheet.dataset.state = 'full';
    else if (dy > 30) sheet.dataset.state = 'peek';
  });
  $('.sheet-head').addEventListener('click', (e) => { if (!e.target.closest('button') && sheet.dataset.state !== 'full') sheet.dataset.state = 'full'; });
}

// ---------- 시작 ----------
(async function main() {
  await Promise.all([loadData(), initMap()]);
  renderChips();
  createMarkers();
  renderCourses();
  render();
  bindUI();
  // 현재 월 칩이 보이도록 스크롤
  $('#monthChips .now')?.scrollIntoView({ inline: 'center', block: 'nearest' });
  const m = location.hash.match(/^#p=(.+)$/);
  if (m) select(decodeURIComponent(m[1]));
  else fitVisible(false);
  // 로컬 개발 중에는 서비스워커를 쓰지 않는다(옛 파일 캐시 방지)
  const isLocal = /^(localhost|127\.0\.0\.1)$/.test(location.hostname);
  if ('serviceWorker' in navigator && !isLocal) navigator.serviceWorker.register('sw.js').catch(() => {});
})();
