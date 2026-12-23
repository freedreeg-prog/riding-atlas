/* 라이딩 아틀라스 — GitHub 연동 (링크 대기열, 미검증 장소 검증·삭제, GPX 업로드)
 * 토큰은 이 기기 localStorage 에만 저장한다. 저장소에는 절대 들어가지 않는다. */
'use strict';

const GH_KEY = 'atlas.github';
const QUEUE_LABEL = 'add-place';
const QUEUE_MARK = '<!-- riding-atlas:add-place -->';
const PLACES_PATH = 'data/places.geojson';

// ---------- 설정 ----------
function ghConf() {
  let c = {};
  try { c = JSON.parse(localStorage.getItem(GH_KEY) || '{}'); } catch { c = {}; }
  // GitHub Pages 주소(계정.github.io/저장소)면 저장소 이름을 자동으로 채운다
  if (!c.repo && location.hostname.endsWith('.github.io')) {
    const owner = location.hostname.split('.')[0];
    const repo = location.pathname.split('/').filter(Boolean)[0];
    if (repo) c.repo = `${owner}/${repo}`;
  }
  return c;
}
function saveConf(c) { try { localStorage.setItem(GH_KEY, JSON.stringify(c)); } catch { /* 저장 불가 브라우저 */ } }
const hasToken = () => !!ghConf().token && !!ghConf().repo;

async function gh(path, opts = {}) {
  const c = ghConf();
  const headers = { Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28', ...(opts.headers || {}) };
  if (c.token) headers.Authorization = `Bearer ${c.token}`;
  const res = await fetch(`https://api.github.com/repos/${c.repo}${path}`, { ...opts, headers });
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).message || msg; } catch { /* 본문 없음 */ }
    const err = new Error(`${res.status} ${msg}`);
    err.status = res.status;
    throw err;
  }
  return res.status === 204 ? null : res.json();
}

// UTF-8 ↔ base64
function b64encode(str) {
  const bytes = new TextEncoder().encode(str);
  let bin = '';
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}
function b64encodeBytes(buf) {
  const bytes = new Uint8Array(buf);
  let bin = '';
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}
function b64decode(b64) {
  const bin = atob(b64.replace(/\s/g, ''));
  return new TextDecoder().decode(Uint8Array.from(bin, (ch) => ch.charCodeAt(0)));
}

function ghErrorText(e) {
  if (e.status === 401) return '토큰이 올바르지 않거나 만료됐습니다. 설정에서 다시 넣어주세요.';
  if (e.status === 403) return '권한이 부족합니다. 토큰에 Contents·Issues 쓰기 권한이 있는지 확인하세요.';
  if (e.status === 404) return '저장소를 찾지 못했습니다. 저장소 이름과 토큰 권한을 확인하세요.';
  if (e.status === 409) return '다른 변경과 겹쳤습니다. 잠시 후 다시 시도하세요.';
  return `GitHub 오류: ${e.message}`;
}

function setStatus(el, text, kind = '') {
  el.textContent = text;
  el.className = 'status' + (kind ? ' ' + kind : '');
}

// ---------- 패널 열고 닫기 ----------
function openPanel(id) {
  for (const p of ['courses', 'addPanel', 'settingsPanel']) $('#' + p).hidden = p !== id;
  if (!$('#detail').hidden) closeDetail();
}

// ---------- 링크 대기열 ----------
function parseQueueBody(body = '') {
  const url = (body.match(/^url:\s*(\S+)/m) || [])[1] || '';
  const memo = (body.match(/^memo:\s*([\s\S]*?)(?:\n<!--|$)/m) || [])[1] || '';
  return { url, memo: memo.trim() };
}

async function loadQueue() {
  const list = $('#queueList');
  if (!ghConf().repo) {
    list.innerHTML = '<li class="status">GitHub 연결 후 대기열이 보입니다.</li>';
    $('#queueCount').textContent = '';
    return;
  }
  try {
    const issues = await gh(`/issues?state=open&labels=${QUEUE_LABEL}&per_page=50`);
    $('#queueCount').textContent = `${issues.length}건`;
    $('#queueDot').hidden = issues.length === 0;
    list.innerHTML = issues.length
      ? issues.map((it) => {
        const { url, memo } = parseQueueBody(it.body);
        const when = new Date(it.created_at).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
        return `<li data-issue="${it.number}"><a href="${esc(url || it.html_url)}" target="_blank" rel="noopener">${esc(url || it.title)}</a>
          <div class="when">${esc(when)} · <a href="${esc(it.html_url)}" target="_blank" rel="noopener">#${it.number}</a></div>
          ${memo ? `<div class="memo">${esc(memo)}</div>` : ''}
          ${it.comments ? '<div class="q-note" hidden></div>' : ''}
          <div class="q-actions"><button type="button" class="link-btn danger" data-qdel>삭제</button></div></li>`;
      }).join('')
      : '<li class="status">대기 중인 링크가 없습니다.</li>';
    issues.filter((it) => it.comments).forEach(showLatestNote);
  } catch (e) {
    list.innerHTML = `<li class="status err">${esc(ghErrorText(e))}</li>`;
  }
}

// 밤 작업이 남긴 마지막 코멘트(처리 못 한 이유 등)를 대기 항목 아래에 보여 준다
async function showLatestNote(it) {
  try {
    const cs = await gh(`/issues/${it.number}/comments?per_page=100`);
    const last = cs[cs.length - 1];
    const box = $(`#queueList li[data-issue="${it.number}"] .q-note`);
    if (!last || !box) return;
    const when = new Date(last.created_at).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
    box.innerHTML = `<b>처리 메모 · ${esc(when)}</b>${esc(last.body)}`;
    box.hidden = false;
  } catch { /* 메모를 못 불러와도 목록은 그대로 */ }
}

// 대기 링크 삭제: 한 번 더 물어본 뒤 Issue 를 '처리 안 함'으로 닫는다 (밤 작업은 열린 것만 처리)
function askDeleteQueue(li) {
  const box = li.querySelector('.q-actions');
  box.innerHTML = `<span class="q-ask">이 링크를 대기열에서 정말 삭제할까요?</span>
    <button type="button" class="q-yes" data-qdel-yes>삭제</button>
    <button type="button" class="q-no" data-qdel-no>취소</button>`;
}
async function deleteQueue(li) {
  if (!hasToken()) { openPanel('settingsPanel'); setStatus($('#settingsStatus'), '먼저 GitHub 연결을 설정해 주세요.', 'err'); return; }
  const n = li.dataset.issue;
  const box = li.querySelector('.q-actions');
  box.innerHTML = '<span class="status">삭제하는 중…</span>';
  try {
    await gh(`/issues/${n}/comments`, { method: 'POST', body: JSON.stringify({ body: '앱에서 대기열에서 삭제했습니다.' }) });
    await gh(`/issues/${n}`, { method: 'PATCH', body: JSON.stringify({ state: 'closed', state_reason: 'not_planned' }) });
    loadQueue();
  } catch (e) {
    box.innerHTML = `<span class="status err">${esc(ghErrorText(e))}</span> <button type="button" class="link-btn danger" data-qdel>다시 시도</button>`;
  }
}

async function submitLink(ev) {
  ev.preventDefault();
  const st = $('#addStatus');
  if (!hasToken()) { openPanel('settingsPanel'); setStatus($('#settingsStatus'), '먼저 GitHub 연결을 설정해 주세요.', 'err'); return; }
  const url = $('#addUrl').value.trim();
  const memo = $('#addMemo').value.trim();
  const dup = state.places.find((pl) => [pl.p.source_url, ...arr(pl.p.source_urls), ...arr(pl.p.additional_source_urls)].includes(url));
  if (dup && !confirm(`이미 등록된 링크입니다: ${dup.p.name}\n그래도 대기열에 넣을까요?`)) return;
  const btn = $('#addSubmit');
  btn.disabled = true;
  setStatus(st, '대기열에 넣는 중…');
  try {
    let host = url;
    try { host = new URL(url).hostname.replace(/^www\./, ''); } catch { /* 형식 오류는 서버가 아니라 Claude가 판단 */ }
    const it = await gh('/issues', {
      method: 'POST',
      body: JSON.stringify({
        title: `[장소추가] ${memo ? memo.slice(0, 40) : host}`,
        body: `${QUEUE_MARK}\nurl: ${url}\nmemo: ${memo}\n`,
        labels: [QUEUE_LABEL],
      }),
    });
    setStatus(st, `대기열 #${it.number}에 넣었습니다. 오늘 밤 처리됩니다.`, 'ok');
    $('#addForm').reset();
    loadQueue();
  } catch (e) {
    setStatus(st, ghErrorText(e), 'err');
  } finally {
    btn.disabled = false;
  }
}

// ---------- places.geojson 직접 수정 (검증 완료·삭제) ----------
async function editPlaces(message, mutate) {
  const meta = await gh(`/contents/${PLACES_PATH}`);
  const text = meta.content ? b64decode(meta.content) : b64decode((await gh(`/git/blobs/${meta.sha}`)).content);
  const data = JSON.parse(text);
  mutate(data);
  await gh(`/contents/${PLACES_PATH}`, {
    method: 'PUT',
    body: JSON.stringify({ message, content: b64encode(JSON.stringify(data, null, 1) + '\n'), sha: meta.sha }),
  });
}

const today = () => new Date().toLocaleDateString('sv-SE'); // YYYY-MM-DD

async function verifyPlace(id, btn) {
  if (!hasToken()) { openPanel('settingsPanel'); return; }
  btn.disabled = true; btn.textContent = '저장 중…';
  try {
    await editPlaces(`검증 완료: ${id}`, (data) => {
      const f = data.features.find((x) => x.id === id);
      if (!f) throw new Error('장소를 찾지 못했습니다');
      f.properties.review_state = 'verified';
      f.properties.verified_on = today();
    });
    const pl = state.places.find((x) => x.id === id);
    pl.p.review_state = 'verified'; pl.p.verified_on = today(); pl.isNew = false;
    state.markers.get(id)?.el.classList.remove('new');
    openDetail(pl); renderChips(); render();
  } catch (e) {
    btn.disabled = false; btn.textContent = '검증 완료';
    alert(e.status ? ghErrorText(e) : e.message);
  }
}

async function deletePlace(id, btn) {
  if (!hasToken()) { openPanel('settingsPanel'); return; }
  const pl = state.places.find((x) => x.id === id);
  if (!confirm(`"${pl.p.name}"을(를) 지도에서 삭제할까요?\n저장소 기록(git)에는 남아 있어 나중에 되살릴 수 있습니다.`)) return;
  btn.disabled = true; btn.textContent = '삭제 중…';
  try {
    await editPlaces(`장소 삭제: ${id}`, (data) => { data.features = data.features.filter((x) => x.id !== id); });
    state.places = state.places.filter((x) => x.id !== id);
    state.markers.get(id)?.marker.remove();
    state.markers.delete(id);
    closeDetail(); renderChips(); render();
  } catch (e) {
    btn.disabled = false; btn.textContent = '삭제';
    alert(ghErrorText(e));
  }
}

// 상세 카드에 들어가는 부분 (app.js 의 openDetail 이 호출)
function adminDetailHTML(pl) {
  if (!pl.isNew) return '';
  return `<div class="review"><b>미검증 — 자동으로 정리·추가된 장소입니다</b>
    <span>내용을 확인한 뒤 표시를 바꿔주세요.</span>
    <button class="ok" data-verify="${esc(pl.id)}">검증 완료</button>
    <button class="del" data-delete="${esc(pl.id)}">삭제</button></div>`;
}
function adminFooterHTML(pl) {
  if (pl.isNew) return '';
  return `<div class="d-foot"><button class="link-btn danger" data-delete="${esc(pl.id)}">이 장소 삭제</button></div>`;
}

// ---------- GPX 업로드 ----------
async function uploadGpx(file) {
  const st = $('#gpxStatus');
  if (!hasToken()) { openPanel('settingsPanel'); setStatus($('#settingsStatus'), '먼저 GitHub 연결을 설정해 주세요.', 'err'); return; }
  const text = await file.text();
  if (!/<gpx[\s>]/i.test(text) || !/<(trkpt|rtept)\b/i.test(text)) { setStatus(st, 'GPX 경로가 들어 있는 파일이 아닙니다.', 'err'); return; }
  const safe = file.name.replace(/[\\/:*?"<>|#%]+/g, '_').replace(/\.gpx$/i, '');
  const path = `data/courses/uploads/${today()}_${safe}.gpx`;
  setStatus(st, '올리는 중…');
  try {
    await gh(`/contents/${encodeURI(path)}`, {
      method: 'PUT',
      body: JSON.stringify({ message: `GPX 업로드: ${file.name}`, content: b64encodeBytes(await file.arrayBuffer()) }),
    });
    setStatus(st, '올렸습니다. 1~2분 뒤 코스 목록에 나타납니다.', 'ok');
  } catch (e) {
    setStatus(st, e.status === 422 ? '같은 이름의 파일이 이미 있습니다.' : ghErrorText(e), 'err');
  }
}

// ---------- 공유로 열기 (?url= / ?text=) ----------
function handleSharedLink() {
  const q = new URLSearchParams(location.search);
  const raw = q.get('url') || q.get('text') || '';
  const m = raw.match(/https?:\/\/\S+/);
  if (!m) return;
  openPanel('addPanel');
  $('#addUrl').value = m[0];
  if (q.get('title')) $('#addMemo').value = q.get('title');
  history.replaceState(null, '', location.pathname + location.hash);
  loadQueue();
}

// ---------- 이벤트 ----------
function bindAdmin() {
  $('#btnAdd').addEventListener('click', () => {
    const p = $('#addPanel');
    if (p.hidden) { openPanel('addPanel'); loadQueue(); setTimeout(() => $('#addUrl').focus(), 50); } else p.hidden = true;
  });
  $('#addForm').addEventListener('submit', submitLink);
  $('#queueList').addEventListener('click', (e) => {
    const li = e.target.closest('li[data-issue]'); if (!li) return;
    if (e.target.closest('[data-qdel]')) askDeleteQueue(li);
    else if (e.target.closest('[data-qdel-yes]')) deleteQueue(li);
    else if (e.target.closest('[data-qdel-no]')) li.querySelector('.q-actions').innerHTML = '<button type="button" class="link-btn danger" data-qdel>삭제</button>';
  });
  $('#btnSettings').addEventListener('click', () => {
    const c = ghConf();
    $('#ghRepo').value = c.repo || '';
    $('#ghToken').value = c.token || '';
    openPanel('settingsPanel');
  });
  $('#settingsForm').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const st = $('#settingsStatus');
    const repo = $('#ghRepo').value.trim().replace(/^https:\/\/github\.com\//, '').replace(/\.git$|\/$/g, '');
    saveConf({ repo, token: $('#ghToken').value.trim() });
    setStatus(st, '연결 확인 중…');
    try {
      const r = await gh('');
      if (!r.permissions?.push) throw Object.assign(new Error('쓰기 권한 없음'), { status: 403 });
      setStatus(st, `${r.full_name}에 연결됐습니다.`, 'ok');
      loadQueue();
    } catch (e) {
      setStatus(st, ghErrorText(e), 'err');
    }
  });
  $('#btnForget').addEventListener('click', () => {
    const c = ghConf(); delete c.token; saveConf(c);
    $('#ghToken').value = '';
    setStatus($('#settingsStatus'), '이 기기에서 토큰을 지웠습니다.', 'ok');
  });
  $('#gpxFile').addEventListener('change', (e) => { const f = e.target.files[0]; if (f) uploadGpx(f); e.target.value = ''; });
  $('#detail').addEventListener('click', (e) => {
    const v = e.target.closest('[data-verify]'); if (v) verifyPlace(v.dataset.verify, v);
    const d = e.target.closest('[data-delete]'); if (d) deletePlace(d.dataset.delete, d);
  });
}

bindAdmin();
handleSharedLink();
if (ghConf().repo) loadQueue();
