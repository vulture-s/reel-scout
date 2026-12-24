'use strict';
const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const e = s => String(s ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
const M = $('#m'), still = matchMedia('(prefers-reduced-motion:reduce)').matches;
const kf = id => id == null ? '' : `<img src="/keyframe/${encodeURIComponent(id)}" alt="" loading="lazy" draggable="false">`;
const sec = n => { n = +n || 0; return n < 60 ? `${Math.round(n * 10) / 10}\u00a0秒` : `${Math.floor(n / 60)}:${String(Math.floor(n % 60)).padStart(2, '0')}`; };
const INKS = ['#4aa3e0', '#ee8a45', '#cfe8b6', '#8fbbd6'];
const ink = id => INKS[[...String(id)].reduce((a, ch) => (a * 31 + ch.charCodeAt(0)) >>> 0, 7) % INKS.length];
// The set on the front page: picture, wall colour, and where its screen is (% of the picture).
const TVS = [['red', '#8fbbd6', '900/674', '7.2 15 63.7 67'], ['orange', '#cfe8b6', '900/749', '7.4 19 77.9 67.6'], ['trinitron', '#f6efe4', '900/845', '10.5 10.8 78.7 62.5']];
const by = c => [SRC[c.platform] || c.platform, c.uploader, sec(c.duration_sec)].filter(Boolean).map(e).join('，');
const SRC = {instagram: 'Instagram', youtube: 'YouTube', threads: 'Threads', tiktok: 'TikTok', local: '本機檔'};
const store = {get: k => { try { return localStorage.getItem(k); } catch (_) { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch (_) {} }};
let clips = [], view = [], sel = 0, shown = 24, board = null, boards = [], token = 0, onkey = null, sayT = 0;
const FOUND = {}; // word -> {said:Set, seen:Set}; stays empty when the lookup failed, so titles still match
const words = () => F.q.toLowerCase().split(/\s+/).filter(Boolean);
async function lookup() { const need = words().filter(w => !FOUND[w]); if (!need.length) return; try { const d = (await api('/api/find?q=' + encodeURIComponent(need.join(' ')))).words; for (const w in d) FOUND[w] = {said: new Set(d[w].said), seen: new Set(d[w].seen)}; } catch (x) { say('只查了片名和摘要：' + x.message); } }
const why = c => words().filter(w => !c.hay.includes(w)).map(w => FOUND[w]?.said.has(c.id) ? `片裡說到「${w}」` : `畫面裡有「${w}」`).join('，');
const F = {q: '', tab: 'all', group: ''};

function say(t, keep) { clearTimeout(sayT); $('#say').textContent = t; $('#say').classList.add('on'); if (!keep) sayT = setTimeout(() => $('#say').classList.remove('on'), 2600); }
async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(d.error || r.status), {status: r.status});
  return d;
}
function nav() { const h = location.hash; $('#nav').innerHTML = `<a href="#/" ${h.startsWith('#/make') ? '' : 'aria-current="page"'}>片庫</a><a href="#/make" ${h.startsWith('#/make') ? 'aria-current="page"' : ''}>我要做的${board && board.slots.length ? ' ' + board.slots.length : ''}</a>`; }

/* ---- find ---- */
const TABS = [['all', '全部', () => true], ['star', '★ 星號', c => c.starred], ['note', '寫過備註', c => c.note], ['visual', '畫面開場', c => c.opening_type == 'visual'], ['statement', '一句話開場', c => c.opening_type == 'statement'], ['question', '問題開場', c => c.opening_type == 'question']];
function filter() {
  const W = words(), t = TABS.find(x => x[0] == F.tab)[2];
  view = clips.filter(c => t(c) && (!F.group || c.group_name == F.group) && W.every(w => c.hay.includes(w) || FOUND[w]?.said.has(c.id) || FOUND[w]?.seen.has(c.id)));
  sel = 0; shown = 24;
}
function paintList() {
  $('.n').textContent = `${view.length} 筆`;
  $('.list').innerHTML = view.length ? view.map((c, i) => `<div class="r" role="option" id="r${i}" aria-selected="${i == sel}" data-i="${i}" style="--c:${ink(c.id)}"><span class="lb"><span class="no">${c.no}</span><span class="t">${e(c.title)}</span><i></i><span class="s">${sec(c.duration_sec)}</span></span></div>`).join('')
    : `<p class="empty">沒有符合的片。少打幾個字，或把上面的條件切回「全部」。</p>`;
  $('.list').scrollTop = 0; paintWall(); pick(0);
}
function paintWall() {
  $('.wall').hidden = !view.length;
  $('.wall').innerHTML = view.slice(0, shown).map(c => `<a href="#/v/${encodeURIComponent(c.id)}"><div class="im">${kf(c.keyframe_id)}</div><p class="cr">${by(c)}</p><h2>${e(c.title)}</h2></a>`).join('');
  $('#more').hidden = shown >= view.length;
}
// The set shows colour bars; changing tape gives a moment of snow.
let snowT = 0;
function snow() {
  const cv = $('.tv canvas'); if (still || !cv) return;
  const g = cv.getContext('2d'), im = g.createImageData(cv.width, cv.height), px = new Uint32Array(im.data.buffer);
  clearInterval(snowT); let n = 0;
  const draw = () => { for (let k = 0; k < px.length; k++) { const y = Math.random() * 230 | 0; px[k] = 0xff000000 | y << 16 | y << 8 | y; } g.putImageData(im, 0, 0); cv.hidden = ++n > 7; if (cv.hidden) clearInterval(snowT); };
  draw(); snowT = setInterval(draw, 45);
}
function pick(i, scroll) {
  const c = view[i]; $('#r' + sel)?.setAttribute('aria-selected', 'false'); sel = i;
  const r = $('#r' + i); r?.setAttribute('aria-selected', 'true');
  r ? $('.list').setAttribute('aria-activedescendant', 'r' + i) : $('.list').removeAttribute('aria-activedescendant');
  if (scroll) r?.scrollIntoView({block: 'nearest'});
  if (!c) { $('.scr').innerHTML = ''; return; }
  snow();
  $('.scr').innerHTML = `<h2>${e(c.title)}</h2><p>${why(c) ? e(why(c)) + '<br>' : ''}${by(c)}</p><a class="pill" href="#/v/${encodeURIComponent(c.id)}">打開這支</a>`;
}
function home() {
  const groups = [...new Set(clips.map(c => c.group_name).filter(Boolean))].sort();
  M.innerHTML = `<section class="hero"><div><label class="sr" for="q">找片</label><input id="q" type="search" autocomplete="off" placeholder="找一支片" value="${e(F.q)}"><p class="lead">片名、說過的話、畫面裡的東西，都找得到。</p><div class="set"><button class="tv" id="tv" aria-label="換一台電視" title="換一台電視"><span class="v"><canvas width="160" height="120" hidden></canvas></span><img alt=""></button><aside class="scr"></aside></div></div>
<div class="db"><p class="dh"><span class="n" role="status"></span><span class="kb">↑↓ 選　Enter 打開</span></p><div class="list" role="listbox" tabindex="0" aria-label="片庫"></div></div></section>
<div class="kinds" role="group" aria-label="篩選">${TABS.map(t => `<button data-t="${t[0]}" aria-pressed="${t[0] == F.tab}">${t[1]}</button>`).join('')}${groups.length ? `<select id="grp" aria-label="分組"><option value="">所有分組</option>${groups.map(g => `<option ${g == F.group ? 'selected' : ''}>${e(g)}</option>`).join('')}</select>` : ''}</div>
<section class="wall"></section><p class="mr"><button class="pill" id="more">再多看一些</button></p>`;
  const setTv = n => { const [k, wall, ar, box] = TVS[n], [l, t, w, h] = box.split(' ').map(x => x + '%'), b = $('#tv'); $('.hero').style.setProperty('--c', wall); b.style.aspectRatio = ar; b.lastChild.src = `/scout/tv-${k}.webp`; Object.assign(b.firstChild.style, {left: l, top: t, width: w, height: h}); };
  let tv = +store.get('scout-tv') || 0; if (!TVS[tv]) tv = 0; setTv(tv); $('#tv').onclick = () => { tv = (tv + 1) % TVS.length; store.set('scout-tv', tv); setTv(tv); };
  const open = () => { if (view[sel]) location.hash = '#/v/' + encodeURIComponent(view[sel].id); }, step = d => view.length && pick(Math.max(0, Math.min(view.length - 1, sel + d)), true);
  let t; const search = async v => { F.q = v; await lookup(); if (F.q != v || !$('.list')) return; filter(); paintList(); };
  $('#q').oninput = x => { clearTimeout(t); t = setTimeout(() => search(x.target.value), 160); };
  $$('[data-t]').forEach(b => b.onclick = () => { F.tab = b.dataset.t; $$('[data-t]').forEach(x => x.setAttribute('aria-pressed', x == b)); filter(); paintList(); });
  if ($('#grp')) $('#grp').onchange = x => { F.group = x.target.value; filter(); paintList(); };
  $('.list').onclick = x => { const r = x.target.closest('.r'); if (!r) return; if (+r.dataset.i == sel || innerWidth <= 820) { sel = +r.dataset.i; open(); } else pick(+r.dataset.i); };
  $('#more').onclick = () => { shown += 24; paintWall(); };
  onkey = k => {
    const typing = k.target.id == 'q', other = k.target.closest('button,a,select');
    if (k.key == 'ArrowDown' || k.key == 'ArrowUp') { if (k.target.tagName == 'SELECT') return; k.preventDefault(); step(k.key == 'ArrowDown' ? 1 : -1); }
    else if (k.key == 'PageDown' || k.key == 'PageUp') { if (!k.target.closest('.list')) return; k.preventDefault(); step(k.key == 'PageDown' ? 10 : -10); }
    else if (k.key == 'Enter' && !other) { k.preventDefault(); if (typing) { clearTimeout(t); if (F.q != $('#q').value) { search($('#q').value); return; } } open(); }
    else if (k.key == '/' && !typing) { k.preventDefault(); $('#q').focus(); }
    else if (k.key == 'Escape' && typing) { clearTimeout(t); $('#q').value = F.q = ''; filter(); paintList(); }
  };
  const keep = sel; filter(); paintList(); if (keep && view[keep]) pick(keep, true);
}

/* ---- clip ---- */
async function clipPage(id, my) {
  M.innerHTML = '<p class="empty px">讀取中</p>';
  let c; try { c = (await api('/api/clips/' + encodeURIComponent(id))).clip; } catch (x) { if (my == token) M.innerHTML = `<p class="empty">找不到這支片。<a href="#/">回片庫</a></p>`; return; }
  if (my != token) return;
  const has = k => board && board.slots.some(s => s.video_id == c.id && Math.abs(s.t_sec - k.t_sec) < .01);
  const web = /^https?:/i.test(c.url), at = view.findIndex(x => x.id == c.id), side = (x, t) => x ? `<a href="#/v/${encodeURIComponent(x.id)}" style="--c:${ink(x.id)}">${t}<b>${e(x.title)}</b></a>` : '<span></span>';
  M.innerHTML = `<section class="head" style="--c:${ink(c.id)}"><div><h1 class="${c.title.length > 22 ? 'long' : ''}">${e(c.title)}</h1><p class="q">${e(c.summary)}</p><p class="info">${by(c)}，${c.shot_count ? c.shot_count + ' 個鏡頭' : '還沒切鏡頭'}<br>${web ? `<a href="${e(c.url)}" target="_blank" rel="noopener noreferrer">看原本的影片</a>　` : ''}<a href="/inspect/${encodeURIComponent(c.id)}">完整分析</a></p>
<div class="note"><label for="nt">我為什麼留這支</label><textarea id="nt" maxlength="500" placeholder="這支要拿來做什麼？">${e(c.note)}</textarea></div></div>
${c.has_video ? `<video class="vid" id="v" src="/api/stream/${encodeURIComponent(c.id)}" ${c.cells[0] ? `poster="/keyframe/${c.cells[0].keyframe_id}"` : ''} controls playsinline preload="metadata"></video>` : `<div>${kf(c.cells[0]?.keyframe_id)}<p class="info">影片檔不在這台電腦上，只剩截圖。</p></div>`}</section>
<section class="beats"><h2>一格一格看</h2><div class="bg">${c.cells.map((k, i) => `<div class="bt"><button class="im" data-s="${k.start_sec}" aria-label="從 ${k.start_sec} 秒播放">${kf(k.keyframe_id)}</button><p class="cr">${sec(k.start_sec)}起，${k.measured ? '' : '約 '}${sec(k.dur_sec)}</p><p class="d" title="${e(k.description)}">${e(k.description)}</p><button class="pill" data-c="${i}" aria-pressed="${!!has(k)}">${has(k) ? '已加入' : '用這一格'}</button></div>`).join('') || '<p>這支片還沒有截圖。</p>'}</div></section>
${c.segments.length ? `<section class="segs"><h2>他說了什麼</h2><ol>${c.segments.map(s => `<li><button data-s="${s.start}"><span class="cr">${sec(s.start)}</span><span>${e(s.text)}</span></button></li>`).join('')}</ol></section>` : ''}
<nav class="pn" aria-label="前後兩支">${at < 0 ? '' : side(view[at - 1], '上一支') + side(view[at + 1], '下一支')}</nav>`;
  $$('[data-s]').forEach(b => b.onclick = () => { const v = $('#v'); if (!v) return; v.currentTime = +b.dataset.s; v.play().catch(() => {}); v.scrollIntoView({block: 'nearest'}); });
  let t, saved = c.note; const row = clips.find(x => x.id == c.id), nt = $('#nt');
  const put = async () => { clearTimeout(t); const v = nt.value; if (v == saved) return; try { await api('/api/annotate/' + encodeURIComponent(c.id), {note: v}); saved = v; if (row) { row.note = v.trim(); hay(row); } say('已存'); } catch (x) { say('沒有存到：' + x.message, true); } };
  nt.oninput = () => { clearTimeout(t); t = setTimeout(put, 600); }; nt.onblur = put;
  let line = Promise.resolve(); // one at a time: two quick clicks must not race on the board's rev
  $$('[data-c]').forEach(b => b.onclick = () => line = line.then(async () => {
    const k = c.cells[+b.dataset.c];
    try {
      await (dirty ? push() : saving);
      if (!has(k)) { if (!board) await newBoard(); board = (await api(`/api/boards/${board.id}/add`, {video_id: c.id, t_sec: k.t_sec, dur_sec: k.dur_sec, note: ''})).board; say('已加入「我要做的」'); }
      else { const i = board.slots.findIndex(s => s.video_id == c.id && Math.abs(s.t_sec - k.t_sec) < .01); if (board.slots[i].note) say('這一格你寫過字，到「我要做的」裡面移除'); else { board.slots.splice(i, 1); await push(); say('已拿掉'); } }
    } catch (x) { if (!blocked) say('沒有成功：' + x.message, true); }
    b.setAttribute('aria-pressed', !!has(k)); b.textContent = has(k) ? '已加入' : '用這一格'; nav();
  }));
  const i = view.findIndex(x => x.id == c.id), go = d => { if (view[i + d]) { sel = i + d; location.hash = '#/v/' + encodeURIComponent(view[i + d].id); } };
  const back = () => location.hash = '#/';
  onkey = k => { if (k.target.closest('textarea,input,video')) return; if (k.key == 'Escape') back(); else if (i >= 0 && k.key == 'ArrowLeft') go(-1); else if (i >= 0 && k.key == 'ArrowRight') go(1); };
}

/* ---- board ---- */
let saveT = 0, saving = Promise.resolve(), dirty = false, blocked = false;
const wire = b => ({rev: b.rev, title: b.title, slots: b.slots.map(s => ({video_id: s.video_id, t_sec: s.t_sec, dur_sec: s.dur_sec, note: s.note}))});
function push() {
  clearTimeout(saveT); const b = board; dirty = true;
  // Saves are chained so each one carries the rev the previous one returned.
  saving = saving.catch(() => {}).then(async () => {
    if (blocked || !dirty) return; dirty = false;
    try { b.rev = (await api('/api/boards/' + b.id, wire(b))).board.rev; const l = boards.find(x => x.id == b.id); if (l) l.title = b.title; }
    catch (x) { dirty = true; if (x.status == 409) { blocked = true; say('這份在別的視窗改過了。先複製你這邊的文字，再重新整理。', true); } else say('沒有存到：' + x.message, true); throw x; }
  });
  return saving;
}
const later = () => { dirty = true; clearTimeout(saveT); saveT = setTimeout(() => push().catch(() => {}), 500); };
const now = () => { push().catch(() => {}); nav(); };
async function useBoard(id) { board = (await api('/api/boards/' + id)).board; blocked = false; dirty = false; store.set('rsBoard', id); }
async function newBoard() { board = (await api('/api/boards', {title: ''})).board; blocked = false; dirty = false; boards.unshift({id: board.id, title: ''}); store.set('rsBoard', board.id); }
addEventListener('beforeunload', x => { if (dirty) x.preventDefault(); });

function move(i, j) { const [x] = board.slots.splice(i, 1); board.slots.splice(j, 0, x); now(); make(); say(`移到第 ${j + 1} 格，共 ${board.slots.length} 格`); }
// The grabbed item follows the pointer, the others make room, and nothing is written until release.
function sortable(items, handles, Y) {
  items.forEach((el, i) => (handles ? [...el.querySelectorAll(handles)] : [el]).forEach(h => h.onpointerdown = ev => { if (!ev.target.closest('.tr')) start(ev, el, i, h); }));
  function start(ev, el, i, h) {
    if (ev.button) return; ev.preventDefault(); stop(); h.focus?.({preventScroll: true});
    const box = $('.strip'), sc = () => Y ? scrollY : box.scrollLeft, R = items.map(x => { const r = x.getBoundingClientRect(); return Y ? [r.top, r.height] : [r.left, r.width]; });
    const gap = items.length > 1 ? Math.max(0, R[1][0] - R[0][0] - R[0][1]) : 0, p0 = Y ? ev.clientY : ev.clientX, s0 = sc();
    let p = p0, to = i, raf = 0, moved = false; h.setPointerCapture(ev.pointerId);
    const paint = () => {
      const lim = Y ? [70, innerHeight - 70] : [60, innerWidth - 60], v = p < lim[0] ? -9 : p > lim[1] ? 9 : 0; if (v) Y ? scrollBy(0, v) : box.scrollLeft += v;
      const d = p - p0 + sc() - s0, a = R[i][0] + d, z = a + R[i][1];
      to = R.filter((r, k) => k != i && r[0] + r[1] / 2 < (k < i ? a : z)).length;
      const T = n => n ? (Y ? `translateY(${n}px)` : `translateX(${n}px)`) : ''; el.style.transform = T(d);
      items.forEach((x, k) => { if (k != i) x.style.transform = T((k > i && k <= to ? -1 : k < i && k >= to ? 1 : 0) * (R[i][1] + gap)); }); raf = requestAnimationFrame(paint);
    };
    h.onpointermove = m => { p = Y ? m.clientY : m.clientX; if (!moved && Math.abs(p - p0) > 4) { moved = true; el.classList.add('dg'); items.forEach(x => x != el && x.classList.add('mv')); paint(); } };
    const end = ok => { cancelAnimationFrame(raf); h.onpointermove = h.onpointerup = h.onpointercancel = null; removeEventListener('keydown', esc, true); items.forEach(x => { x.style.transform = ''; x.classList.remove('dg', 'mv'); }); if (ok && moved && to != i) move(i, to); else if (ok && !moved) show(i); };
    const esc = k => { if (k.key == 'Escape') { k.stopPropagation(); end(false); } }; addEventListener('keydown', esc, true); h.onpointerup = () => end(true); h.onpointercancel = () => end(false);
  }
}
let timer = 0;
function show(i) { const s = board?.slots[i]; if (!s || !$('.mon')) return; $('.mon').innerHTML = kf(s.keyframe_id) + (s.note ? `<p><span>${e(s.note)}</span></p>` : ''); $$('.cl').forEach((c, k) => c.classList.toggle('now', k == i)); }
function stop() { clearTimeout(timer); timer = 0; if ($('#pl')) $('#pl').textContent = '照秒數播一次'; }
function play() { if (timer) return stop(); let i = 0; const st = () => { if (i >= board.slots.length) { stop(); show(0); return; } show(i); $$('.cl')[i]?.scrollIntoView({block: 'nearest', inline: 'nearest'}); timer = setTimeout(st, Math.max(.1, board.slots[i].dur_sec) * 1000); i++; }; $('#pl').textContent = '停止'; st(); }
const total = () => board.slots.reduce((a, s) => a + s.dur_sec, 0);
function asText() { return [board.title || '我要做的', ...board.slots.map((s, i) => `${i + 1}. ${s.dur_sec} 秒　${s.note || '（還沒寫）'}\n   參考：${s.title || ''}（${s.uploader || ''}）${s.t_sec} 秒 ${s.url}`), `共 ${total().toFixed(1)} 秒`].join('\n'); }
function asJson() { let at = 0; return JSON.stringify({title: board.title, beats: board.slots.map((s, i) => { const o = {index: i, start: +at.toFixed(2), end: +(at + s.dur_sec).toFixed(2), dur_sec: s.dur_sec, text: s.note, ref: {video_id: s.video_id, t_sec: s.t_sec, url: s.url}}; at += s.dur_sec; return o; })}, null, 2); }
function make() {
  stop(); onkey = k => { if (k.key == 'Escape' && !k.target.closest('input,textarea,select')) location.hash = '#/'; };
  const picker = `<div class="pick">${boards.length > 1 ? `<select id="bd" aria-label="換一份" style="margin:0">${boards.map(b => `<option value="${b.id}" ${board && b.id == board.id ? 'selected' : ''}>${e(b.title || '未命名 ' + b.id)}</option>`).join('')}</select>` : ''}<button class="pill" id="nb">另開一份</button></div>`;
  const wirePick = () => { $('#nb').onclick = async () => { try { if (dirty) await push(); await newBoard(); nav(); make(); } catch (x) { say('沒有成功：' + x.message, true); } }; if ($('#bd')) $('#bd').onchange = async x => { try { if (dirty) await push(); await useBoard(+x.target.value); nav(); } catch (q) { say('沒有成功：' + q.message, true); } make(); }; };
  const head = `<h1>我要做的</h1>${board ? picker : ''}<div class="note"><label for="pr">產品或題目</label><input id="pr" maxlength="120" value="${e(board?.title)}" placeholder="這次要拍什麼？"></div>`;
  const wireTitle = () => { $('#pr').oninput = async x => { const v = x.target.value; if (!board) { try { await (make.creating ||= newBoard()); } catch (q) { say('沒有成功：' + q.message, true); return; } finally { make.creating = null; } } board.title = $('#pr')?.value ?? v; later(); }; };
  if (!board || !board.slots.length) { M.style.minHeight = ''; M.innerHTML = `<div class="mk" style="min-height:60vh">${head}<p style="margin:26px 0 16px;max-width:36em">這份還是空的。到片庫打開一支片，在喜歡的那一格按「用這一格」，就會排到這裡。</p><a class="pill" href="#/">去片庫挑</a></div>`; wireTitle(); if (board) wirePick(); return; }
  const y = scrollY, sl = $('.strip')?.scrollLeft || 0, S = board.slots; M.style.minHeight = M.offsetHeight + 'px';
  M.innerHTML = `<div class="mk"><div class="mt"><div>${head}</div><div><div class="mon"></div><div class="pl"><button class="pill" id="pl">照秒數播一次</button><span class="tt"></span></div></div></div>
<div class="strip">${S.map(s => `<div class="cl" style="--c:${ink(s.video_id)}">${kf(s.keyframe_id)}<span></span><i class="tr" title="拉這裡改秒數"></i></div>`).join('')}</div>
<p class="hint">左右拖可以換順序，拉每一格的右邊可以改秒數。下面的清單也能上下拖。</p>
${S.map((s, i) => `<div class="slot" style="--c:${ink(s.video_id)}"><button class="grip" aria-label="第 ${i + 1} 格。拖拉換順序，或按上下方向鍵"><svg viewBox="0 0 14 26" aria-hidden="true">${[1, 11, 21].map(q => `<path d="M1 ${q}h4v4H1zM9 ${q}h4v4H9z"/>`).join('')}</svg></button><div class="th">${kf(s.keyframe_id)}</div><div class="ed"><label for="x${i}">第 ${i + 1} 格，換成我的畫面</label><textarea id="x${i}" data-x maxlength="1000" placeholder="我這邊要拍什麼？">${e(s.note)}</textarea><p class="cr">參考 <a href="#/v/${encodeURIComponent(s.video_id)}">${e(clips.find(c => c.id == s.video_id)?.title || s.title)}</a></p></div><div class="se"><label for="s${i}">秒數</label><input type="number" id="s${i}" data-n min="0" max="3600" step="0.1" value="${s.dur_sec}"></div><button class="pill rm" aria-label="移除第 ${i + 1} 格">移除</button></div>`).join('')}
<div class="sum2"><b id="tot"></b><button class="pill" id="cp">複製文字</button><button class="pill" id="js">下載 JSON</button><button class="pill" id="pt">列印</button></div></div>`;
  const st = $('.strip'), W = st.clientWidth - 2 * parseFloat(getComputedStyle(st).paddingLeft), pps = Math.max(14, W * .86 / Math.max(total(), 3));
  const lay = () => { $$('.cl').forEach((c, i) => { c.style.width = S[i].dur_sec * pps + 'px'; c.querySelector('span').textContent = sec(S[i].dur_sec); }); $('#tot').textContent = $('.tt').textContent = `共 ${total().toFixed(1)} 秒`; };
  lay(); show(0); scrollTo(0, y); st.scrollLeft = sl; requestAnimationFrame(() => M.style.minHeight = '');
  wireTitle(); wirePick(); sortable($$('.cl'), '', false); sortable($$('.slot'), '.grip,.th', true);
  $$('.tr').forEach((h, i) => h.onpointerdown = ev => { ev.preventDefault(); ev.stopPropagation(); stop(); show(i); h.setPointerCapture(ev.pointerId); const x0 = ev.clientX, s0 = S[i].dur_sec; h.onpointermove = m => { S[i].dur_sec = +Math.min(3600, Math.max(.2, s0 + (m.clientX - x0) / pps)).toFixed(1); $('#s' + i).value = S[i].dur_sec; lay(); }; h.onpointerup = h.onpointercancel = () => { h.onpointermove = h.onpointerup = h.onpointercancel = null; now(); }; });
  $$('.grip').forEach((g, i) => g.onkeydown = k => { const j = i + ({ArrowUp: -1, ArrowDown: 1}[k.key] || 0); if (j == i || j < 0 || j >= S.length) return; k.preventDefault(); move(i, j); $$('.grip')[j].focus(); });
  $('#pl').onclick = play;
  $$('[data-x]').forEach((b, i) => { b.oninput = () => { S[i].note = b.value; later(); if (!timer) show(i); }; b.onfocus = () => { if (!timer) show(i); }; });
  $$('[data-n]').forEach((b, i) => b.oninput = () => { S[i].dur_sec = Math.min(3600, Math.max(0, +b.value || 0)); lay(); later(); });
  $$('.rm').forEach((b, i) => b.onclick = () => { if (S[i].note && !b.dataset.sure) { b.dataset.sure = 1; b.textContent = '確定移除？'; return; } S.splice(i, 1); now(); make(); });
  $('#cp').onclick = async () => { try { await navigator.clipboard.writeText(asText()); } catch (_) { const t = document.createElement('textarea'); t.value = asText(); document.body.append(t); t.select(); const ok = document.execCommand('copy'); t.remove(); if (!ok) { say('瀏覽器不讓我複製', true); return; } } say('已複製'); };
  $('#js').onclick = () => { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([asJson()], {type: 'application/json'})); a.download = 'board.json'; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000); };
  $('#pt').onclick = () => print();
}

/* ---- boot ---- */
const hay = c => c.hay = [c.title, c.raw_title, c.uploader, c.note, c.summary, c.group_name].join(' ').toLowerCase();
function go() {
  const my = ++token; if (dirty && !blocked) push().catch(() => {}); stop(); clearInterval(snowT); onkey = null; M.style.minHeight = ''; nav(); const h = location.hash;
  if (h.startsWith('#/make')) make(); else if (h.startsWith('#/v/')) clipPage(decodeURIComponent(h.slice(4)), my); else home(); scrollTo(0, 0);
}
addEventListener('keydown', k => { if (onkey && !k.metaKey && !k.ctrlKey && !k.altKey && !k.isComposing) onkey(k); });
(async () => {
  M.innerHTML = '<p class="empty px">讀取中</p>';
  try {
    const [a, b] = await Promise.all([api('/api/clips'), api('/api/boards')]); clips = a.clips; boards = b.boards;
    clips.forEach((c, i) => { c.no = clips.length - i; hay(c); });
    const id = +store.get('rsBoard'), pickId = boards.some(x => x.id == id) ? id : boards[0]?.id; if (pickId) await useBoard(pickId);
  } catch (x) { M.innerHTML = `<p class="empty">片庫讀不到：${e(x.message)}</p>`; return; }
  filter(); addEventListener('hashchange', go); go();
})();
