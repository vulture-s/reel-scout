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
let clips = [], shelves = [], view = [], seq = [], refresh = null, sel = 0, shown = 24, board = null, boards = [], token = 0, onkey = null, sayT = 0;
const FOUND = {}; // word -> {said:Set, seen:Set}; stays empty when the lookup failed, so titles still match
const split = q => q.toLowerCase().split(/\s+/).filter(Boolean), words = () => split(F.q);
async function lookup(ws) {
  const need = [...new Set(ws)].filter(w => !FOUND[w]);
  for (let i = 0; i < need.length; i += 8) try { const d = (await api('/api/find?q=' + encodeURIComponent(need.slice(i, i + 8).join(' ')))).words; for (const w in d) FOUND[w] = {said: new Set(d[w].said), seen: new Set(d[w].seen)}; } catch (x) { say('這次只查了片名和摘要，片裡說的話沒查到：' + x.message); return; }
}
const match = (c, ws) => ws.every(w => c.hay.includes(w) || FOUND[w]?.said.has(c.id) || FOUND[w]?.seen.has(c.id));
// Where a word was found, strongest place first. Every result says why it is there.
const WHERE = [[(c, w) => c.title.toLowerCase().includes(w), '片名有'], [(c, w) => (c.note || '').toLowerCase().includes(w), '你的備註寫到'], [(c, w) => FOUND[w]?.said.has(c.id), '片裡說到'], [(c, w) => FOUND[w]?.seen.has(c.id), '畫面裡有'], [(c, w) => c.summary.toLowerCase().includes(w), '摘要提到'], [() => true, '相關資料有']];
const place = (c, w) => WHERE.findIndex(x => x[0](c, w)), reason = (c, ws) => ws.map(w => `${WHERE[place(c, w)][1]}「${w}」`).join('，');
const why = c => reason(c, words().filter(w => !c.title.toLowerCase().includes(w)));
const F = {q: '', tab: 'all', src: '', len: '', mon: ''};

/* ---- words: what the clips have in common, taken from titles, summaries and notes ---- */
const STOP = new Set('影片 视频 視頻 這段 這個 這些 這支 一段 一個 一個人 一位 一種 一些 一步 一系列 短片 片段 展示 討論 使用 強調 包括 包含 如何 以及 各種 各式各樣 重點 提供 內容 在於 過程 介紹 中的 效果 重要性 透過 詳細 解釋 結合 元素 可以 不同 功能 探討 主題 時刻 示範 說明 進行 教導 個人 最後 最終 建立 關於 問題 呈現 為什麼 概念 聚焦 影響 分享 提升 現代 比較 獨特 方法 專案 活動 指導 方面 開始 差異 建議 應用 錄影 創造 解決 捕捉 利用 作品 基本 方式 世界 他們 我們 你們 自己 使用者 專業 真實 鼓勵 時間 多個 整個 輕鬆 作為 人們 起來 特色 尋找 每個 重現 做了 專注 好處 名為 不用 之前 而不是 都是 長期 各個 適用於 吸引 理解 項目 偶爾 沒有 不是 就是 什麼 怎麼 其中 以下 並且 通過 通过 如果 因為 所以 需要 可能 能夠 特定 相關 主要 重要 技巧 場景 視覺 教學 製作 創作 觀眾 挑戰 表現 系列 例如 之間 旅程 成功 任務 有效 體驗 他的 她的 它們 你的 我的 都有 準備 步驟 能力 一部 改善 動作 物品 方向 關鍵 穿插 細節 方案 模式 價值 描述 一家 幫助 接著 用於 選擇 存在 處理 案例 深度 用來 內省 配有 技能 複雜 其他 高級 同時 全面 決定 一台 執行 正確 顯示 物件 調整 每種 搭配 演示 創建 現實 見解 來自 性的 對比 範例 快速 一隻 取代 任何 即時 融合 在一起 最近 引用 這種 完美 特性 不會 加入 移動 談論 成為 面臨 激烈 意義 期間 雙方 行動 及其 了解 概述 提出 播放 簡單 呈現出 有趣 特別 階段 常見 出現 讲解 介绍 增強 一項 新的 獲得更多 獲得 更多 表達 版本 轉變為 變化 程度 並從 並有 並在 第一 承諾 三個 層次 完全 理想 優點 了一 今天 儘管 正在 過去 這家 一場 涉及 背后 一切 反應 必看 結果 質疑 認為 不僅僅是 限制 消失 深入 態度 不在 觀看 等級 簡化 得到 一次 熱門 目標 完成 一下 參與 轉變 推出 適用 情況 做出 對於 這樣 原則 强调 想法 充滿 多樣化 个人 動感 示例 實現 輸出 特徵 不斷 的是 享受 原始 是否 周圍 繁忙 容易 適應 影響力 互動 風格 品質 環境 設定 when one use way see make get about pro feat via the and for with your this that how you from are what why not can its his her was all out into more will video videos shorts reels'.split(' '));
const seg = self.Intl?.Segmenter ? new Intl.Segmenter('zh-Hant', {granularity: 'word'}) : null, IDF = new Map(), PAIR = new Set();
function toks(text) { // [word, start, end]; words that nearly always sit together are read as one
  const out = []; if (!seg) return out; const low = text.toLowerCase(), t = low.length == text.length ? low : text;
  for (const x of seg.segment(t)) { if (!x.isWordLike) continue; const p = out[out.length - 1], end = x.index + x.segment.length, both = p && t.slice(p[1], end); if (p && x.index - p[2] <= 1 && PAIR.has(both)) { p[0] = both; p[2] = end; } else out.push([x.segment, x.index, end]); }
  return out;
}
const good = w => !STOP.has(w) && !/^[\d.,:%]+$/.test(w) && w.length >= (/^[\x00-\x7f]+$/.test(w) ? 3 : 2);
function learn() {
  const text = c => [c.title, c.summary, c.note].join('\n'), n = new Map(), pair = new Map(), add = (m, set) => set.forEach(w => m.set(w, (m.get(w) || 0) + 1));
  clips.forEach(c => { const t = text(c).toLowerCase(), k = toks(text(c)), P = new Map(); add(n, new Set(k.map(x => x[0]))); for (let i = 1; i < k.length; i++) if (k[i][1] - k[i - 1][2] <= 1 && good(k[i][0]) && good(k[i - 1][0])) P.set(t.slice(k[i - 1][1], k[i][2]), [k[i - 1][0], k[i][0]]); P.forEach((ab, w) => { const o = pair.get(w) || [0, ab]; o[0]++; pair.set(w, o); }); });
  pair.forEach(([k, [a, b]], w) => { if (k >= 3 && k >= .6 * Math.min(n.get(a), n.get(b)) && !/[\n\/、，。]/.test(w)) PAIR.add(w); });
  const df = new Map(); clips.forEach(c => { c.words = new Set(toks(text(c)).map(x => x[0]).filter(good)); add(df, c.words); });
  df.forEach((k, w) => { if (k > 1 && k <= Math.max(8, clips.length / 10)) IDF.set(w, Math.log(clips.length / k)); });
  clips.forEach(c => { c.words = new Set([...c.words].filter(w => IDF.has(w))); c.key = new Set(toks(c.title + '\n' + (c.note || '')).map(x => x[0]).filter(w => c.words.has(w))); });
}
const wordHref = w => '#/w/' + encodeURIComponent(w);
// Each word is a link once per block, so a page of speech does not turn into a page of underlines.
function linked(text, used) { let o = '', at = 0; for (const [w, a, z] of toks(text)) { if (!IDF.has(w) || used.has(w)) continue; used.add(w); o += e(text.slice(at, a)) + `<a class="w" href="${wordHref(w)}">${e(text.slice(a, z))}</a>`; at = z; } return o + e(text.slice(at)); }
function related(c) {
  const mine = onShelves(c), wt = (x, w) => IDF.get(w) * (1 + (c.key.has(w) ? .6 : 0) + (x.key.has(w) ? .6 : 0));
  return clips.filter(x => x != c).map(x => {
    const w = [...c.words].filter(v => x.words.has(v)).sort((a, b) => wt(x, b) - wt(x, a)), who = c.uploader && x.uploader == c.uploader, s = mine.find(k => k.set.has(x.id));
    if (w.length < 2 && !who && !(s && w.length)) return null;
    return {c: x, score: w.reduce((a, v) => a + wt(x, v), 0) / Math.sqrt(6 + x.words.size) + (who ? 1.2 : 0) + (s ? .7 : 0), why: [w.length ? '都提到' + w.slice(0, 2).map(v => `「${v}」`).join('') : '', who ? '同一位作者' : '', s ? `都在「${s.name}」架上` : ''].filter(Boolean).join('，')};
  }).filter(Boolean).sort((a, b) => b.score - a.score).slice(0, 6);
}

/* ---- shelves ---- */
const onShelves = c => shelves.filter(s => s.set.has(c.id)), shelfClips = s => clips.filter(c => s.set.has(c.id) || s.query && match(c, split(s.query)));
function keepShelf(d) { d.set = new Set(d.video_ids); const i = shelves.findIndex(s => s.id == d.id); if (i < 0) shelves.push(d); else shelves[i] = d; clips.forEach(hay); return d; }
async function shelve(s, c, on) {
  if (on && s.set.has(c.id)) { say(`本來就在「${s.name}」`); return; }
  try { keepShelf((await api(`/api/shelves/${s.id}/${on ? 'add' : 'remove'}`, {video_id: c.id})).shelf); say(on ? `已放到「${s.name}」` : `已從「${s.name}」拿下來`); refresh?.(); } catch (x) { say('沒有成功：' + x.message, true); }
}
async function newShelf(name, query, c) {
  name = name.trim(); if (!name) return null;
  if (shelves.some(s => s.name.toLowerCase() == name.toLowerCase())) { say(`已經有「${name}」這個架子`); return null; }
  try { const s = keepShelf((await api('/api/shelves', {name, query})).shelf); if (c) await shelve(s, c, true); else { say(`多了一個架子「${s.name}」`); refresh?.(); } return s; } catch (x) { say('沒有成功：' + x.message, true); return null; }
}
const newForm = '<form class="nf"><input maxlength="60" aria-label="新架子的名字" placeholder="新架子的名字"><button class="pill">新增</button></form>';
const wireForm = (f, c) => f.onsubmit = async ev => { ev.preventDefault(); if (await newShelf(f.firstChild.value, '', c)) { f.firstChild.value = ''; $('.dock')?.remove(); } };
const bySize = () => shelves.map(s => [s, shelfClips(s).length]).sort((a, b) => b[1] - a[1]);
// Any clip on screen can be picked up; the shelves come to the pointer.
addEventListener('dragstart', ev => { if (ev.target.closest?.('[data-id],[data-shelf]')) ev.preventDefault(); });
addEventListener('pointerdown', ev => {
  const el = ev.target.closest('[data-id]'), c = el && clips.find(x => x.id == el.dataset.id);
  if (!c || ev.button || ev.pointerType == 'touch' || ev.target.closest('button,input')) return;
  let g = null, over = null; $('.dock')?.remove();
  const dock = () => { const near = new Map(); related(c).forEach(x => onShelves(x.c).forEach(s => near.set(s.id, (near.get(s.id) || 0) + 1))); const d = document.createElement('div'); d.className = 'dock'; d.innerHTML = `<p>放到哪個架子？</p><div>${bySize().sort((a, b) => (near.get(b[0].id) || 0) - (near.get(a[0].id) || 0)).map(([s]) => `<span class="pill${s.set.has(c.id) ? ' in' : ''}" data-shelf="${s.id}">${e(s.name)}</span>`).join('')}<span class="pill new" data-shelf="new">開一個新架子</span></div>`; document.body.append(d); };
  const mv = m => {
    if (!g) { if (Math.hypot(m.clientX - ev.clientX, m.clientY - ev.clientY) < 7) return; g = document.createElement('div'); g.className = 'ghost'; g.textContent = c.title; document.body.append(g); document.body.classList.add('dragging'); dock(); }
    g.style.transform = `translate(${m.clientX + 12}px,${m.clientY - 62}px)`;
    const t = document.elementFromPoint(m.clientX, m.clientY)?.closest('[data-shelf]'); if (t != over) { over?.classList.remove('ov'); t?.classList.add('ov'); over = t; }
  };
  const end = ok => {
    removeEventListener('pointermove', mv); removeEventListener('pointerup', up); removeEventListener('pointercancel', no); removeEventListener('keydown', esc, true);
    if (!g) return; g.remove(); document.body.classList.remove('dragging'); over?.classList.remove('ov');
    const eat = k => { k.preventDefault(); k.stopPropagation(); }; addEventListener('click', eat, {capture: true, once: true}); setTimeout(() => removeEventListener('click', eat, true), 60);
    const to = ok && over?.dataset.shelf, d = $('.dock');
    if (to == 'new') { d.innerHTML = '<p>新架子叫什麼？</p>' + newForm; wireForm(d.lastChild, c); d.querySelector('input').focus(); d.onkeydown = k => { if (k.key == 'Escape') { k.stopPropagation(); d.remove(); } }; }
    else { d.remove(); const s = to && shelves.find(x => x.id == to); if (s) shelve(s, c, true); }
  };
  const up = () => end(true), no = () => end(false), esc = k => { if (g && k.key == 'Escape') { k.stopPropagation(); end(false); } };
  addEventListener('pointermove', mv); addEventListener('pointerup', up); addEventListener('pointercancel', no); addEventListener('keydown', esc, true);
});

/* ---- the path walked so far ---- */
let trail = [], swap = false; try { trail = JSON.parse(sessionStorage.getItem('scout-trail')) || []; } catch (_) {}
function walked(t) { const h = location.hash, i = trail.findIndex(x => x.h == h); if (i >= 0) trail.length = i + 1; else { if (swap) trail.pop(); trail.push({h, t}); trail = trail.slice(-12); } swap = false; keepTrail(); setTimeout(() => { const t = $('.trail'); if (t) t.scrollLeft = t.scrollWidth; }, 0); return `<nav class="trail" aria-label="走過的路"><a href="#/">片庫</a>${trail.map((x, k) => `<a href="${e(x.h)}" ${k == trail.length - 1 ? 'aria-current="page"' : ''}>${e(x.t)}</a>`).join('')}</nav>`; }
const keepTrail = () => { try { sessionStorage.setItem('scout-trail', JSON.stringify(trail)); } catch (_) {} }, stepBack = () => location.hash = trail.length > 1 ? trail[trail.length - 2].h : '#/';

function say(t, keep) { clearTimeout(sayT); $('#say').textContent = t; $('#say').classList.add('on'); if (!keep) sayT = setTimeout(() => $('#say').classList.remove('on'), 2600); }
async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(d.error || r.status), {status: r.status});
  return d;
}
function nav() { const h = location.hash; $('#nav').innerHTML = `<a href="#/" ${h.startsWith('#/make') ? '' : 'aria-current="page"'}>片庫</a><a href="#/make" ${h.startsWith('#/make') ? 'aria-current="page"' : ''}>我要做的${board && board.slots.length ? ' ' + board.slots.length : ''}</a>`; }

/* ---- find ---- */
const TABS = [['all', '全部', () => true], ['star', '★ 星號', c => c.starred], ['note', '寫過備註', c => c.note], ['used', '已排進要做的', c => c.used]];
const LENS = [['a', '30 秒內', 0, 30], ['b', '30 到 90 秒', 30, 90], ['c', '90 秒到 10 分鐘', 90, 600], ['d', '10 分鐘以上', 600, 1e9]];
const month = c => String(c.created_at || '').slice(0, 7);
function filter() {
  const W = words(), t = TABS.find(x => x[0] == F.tab)[2], L = LENS.find(x => x[0] == F.len);
  view = clips.filter(c => t(c) && (!F.src || c.platform == F.src) && (!L || c.duration_sec >= L[2] && c.duration_sec < L[3]) && (!F.mon || month(c) == F.mon) && match(c, W));
  seq = view; sel = 0; shown = 24;
}
function paintList() {
  $('.n').textContent = `${view.length} 筆`;
  $('.list').innerHTML = view.length ? view.map((c, i) => `<div class="r" role="option" id="r${i}" aria-selected="${i == sel}" data-i="${i}" data-id="${e(c.id)}" style="--c:${ink(c.id)}"><span class="lb"><span class="no">${c.no}</span><span class="t">${e(c.title)}</span><i></i><span class="s">${sec(c.duration_sec)}</span></span></div>`).join('')
    : `<p class="empty">沒有符合的片。少打幾個字，或把上面的條件切回「全部」。</p>`;
  $('.list').scrollTop = 0; paintWall(view, why); pick(0);
  $('#keep').hidden = !F.q || !view.length || shelves.some(s => s.query == F.q.trim());
}
const card = (c, t, off) => `<div class="cd" data-id="${e(c.id)}"><a href="#/v/${encodeURIComponent(c.id)}"><div class="im">${kf(c.keyframe_id)}</div><p class="cr">${by(c)}</p><h2>${e(c.title)}</h2>${t ? `<p class="why">${e(t)}</p>` : ''}</a>${off ? `<button class="pill off" data-off="${e(c.id)}">拿下來</button>` : ''}</div>`;
function paintWall(list, note, off) {
  $('.wall').hidden = !list.length;
  $('.wall').innerHTML = list.slice(0, shown).map(c => card(c, note?.(c), off?.(c))).join('');
  $('#more').hidden = shown >= list.length; $('#more').onclick = () => { shown += 24; paintWall(list, note, off); };
  $$('[data-off]').forEach(b => b.onclick = () => shelve(off.shelf, clips.find(c => c.id == b.dataset.off), false));
}
function paintShelves() { const g = $('.shg'); if (!g) return; g.innerHTML = bySize().map(([s, n], i) => `<a href="#/s/${s.id}" data-shelf="${s.id}" style="--c:${INKS[(i * 3 + (i / INKS.length | 0)) % INKS.length]}">${e(s.name)}<b>${n}</b></a>`).join('') + newForm; wireForm(g.lastChild); }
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
  trail = []; keepTrail(); refresh = () => { paintShelves(); $('#keep').hidden ||= shelves.some(s => s.query == F.q.trim()); };
  const count = (f, v) => clips.filter(c => f(c) == v).length, menu = (k, name, opts) => `<select data-f="${k}" aria-label="${name}"><option value="">${name}</option>${opts.map(([v, t, n]) => `<option value="${e(v)}" ${F[k] == v ? 'selected' : ''}>${e(t)}（${n}）</option>`).join('')}</select>`;
  const srcs = [...new Set(clips.map(c => c.platform))], mons = [...new Set(clips.map(month))].filter(Boolean).sort().reverse();
  M.innerHTML = `<section class="hero"><div><label class="sr" for="q">找片</label><input id="q" type="search" autocomplete="off" placeholder="找一支片" value="${e(F.q)}"><p class="lead">記得片名、聽過的一句話，或畫面裡有什麼，打幾個字就能找。</p><div class="set"><button class="tv" id="tv" aria-label="換一台電視" title="換一台電視"><span class="v"><canvas width="160" height="120" hidden></canvas></span><img alt=""></button><aside class="scr"></aside></div></div>
<div class="db"><p class="dh"><span><span class="n" role="status"></span><button class="lk" id="keep" hidden>把這個搜尋存成架子</button></span><span class="kb">↑↓ 選　Enter 打開</span></p><div class="list" role="listbox" tabindex="0" aria-label="片庫"></div></div></section>
<div class="kinds" role="group" aria-label="篩選">${TABS.map(t => `<button data-t="${t[0]}" aria-pressed="${t[0] == F.tab}">${t[1]}</button>`).join('')}${menu('src', '哪裡來的', srcs.map(v => [v, SRC[v] || v, count(c => c.platform, v)]))}${menu('len', '多長', LENS.map(l => [l[0], l[1], clips.filter(c => c.duration_sec >= l[2] && c.duration_sec < l[3]).length]))}${menu('mon', '什麼時候存的', mons.map(v => [v, v.replace(/-0?/, ' 年 ') + ' 月', count(month, v)]))}</div>
<section class="shv"><h2>架子</h2><p>想把幾支片放在一起，就把錄影帶或圖片拖到架子上。一支片可以放好幾個架子。</p><div class="shg"></div></section>
<section class="wall"></section><p class="mr"><button class="pill" id="more">再多看一些</button></p>`;
  paintShelves(); $('#keep').onclick = () => newShelf(F.q.trim().slice(0, 60), F.q.trim());
  const setTv = n => { const [k, wall, ar, box] = TVS[n], [l, t, w, h] = box.split(' ').map(x => x + '%'), b = $('#tv'); $('.hero').style.setProperty('--c', wall); b.style.aspectRatio = ar; b.lastChild.src = `/scout/tv-${k}.webp`; Object.assign(b.firstChild.style, {left: l, top: t, width: w, height: h}); };
  let tv = +store.get('scout-tv') || 0; if (!TVS[tv]) tv = 0; setTv(tv); $('#tv').onclick = () => { tv = (tv + 1) % TVS.length; store.set('scout-tv', tv); setTv(tv); };
  const open = () => { if (view[sel]) location.hash = '#/v/' + encodeURIComponent(view[sel].id); }, step = d => view.length && pick(Math.max(0, Math.min(view.length - 1, sel + d)), true);
  let t; const search = async v => { F.q = v; await lookup(words()); if (F.q != v || !$('.list')) return; filter(); paintList(); };
  $('#q').oninput = x => { clearTimeout(t); t = setTimeout(() => search(x.target.value), 160); };
  $$('[data-t]').forEach(b => b.onclick = () => { F.tab = b.dataset.t; if (F.tab == 'all') { F.src = F.len = F.mon = ''; $$('[data-f]').forEach(x => x.value = ''); } $$('[data-t]').forEach(x => x.setAttribute('aria-pressed', x == b)); filter(); paintList(); });
  $$('[data-f]').forEach(x => x.onchange = () => { F[x.dataset.f] = x.value; filter(); paintList(); });
  $('.list').onclick = x => { const r = x.target.closest('.r'); if (!r) return; if (+r.dataset.i == sel || innerWidth <= 820) { sel = +r.dataset.i; open(); } else pick(+r.dataset.i); };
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

/* ---- a word, a maker or a shelf: one page, one list ---- */
async function listPage(kind, key, my) {
  let s = null, title = key, sub = '', list = [], note = null, acts = '', off = null; shown = 24;
  if (kind == 'w') {
    const ws = split(key); await lookup(ws); if (my != token) return;
    list = clips.filter(c => match(c, ws)); const rank = c => Math.max(...ws.map(w => place(c, w))); list = list.map(c => [rank(c), c]).sort((a, b) => a[0] - b[0]).map(x => x[1]);
    note = c => reason(c, ws); sub = `${list.length} 支片提到，每支都寫了在哪裡提到`; if (list.length && !shelves.some(x => x.query == key)) acts = '<button class="pill" id="mk">存成架子，之後有新的會自動出現</button>';
  } else if (kind == 'by') { list = clips.filter(c => c.uploader == key); sub = `片庫裡有這位作者的 ${list.length} 支片`; }
  else {
    s = shelves.find(x => x.id == key); if (!s) { M.innerHTML = '<p class="empty">找不到這個架子。<a href="#/">回片庫</a></p>'; return; }
    if (s.query) { await lookup(split(s.query)); if (my != token) return; }
    title = s.name; list = shelfClips(s); note = c => s.set.has(c.id) ? c.note : reason(c, split(s.query)); off = c => s.set.has(c.id); off.shelf = s;
    sub = `${list.length} 支片${s.query ? `。搜尋「${s.query}」找得到的會自動出現在這裡` : ''}`; acts = '<button class="pill" id="rn">改名</button><button class="pill" id="rmv">刪掉這個架子</button>'; refresh = () => { const y = scrollY; listPage(kind, key, token).then(() => scrollTo(0, y)); };
  }
  seq = list;
  M.innerHTML = walked(title) + `<section class="head one" style="--c:${ink(title)}"><h1>${e(title)}</h1><p class="q">${e(sub)}</p><div class="ps">${acts}</div></section><section class="wall"></section><p class="mr"><button class="pill" id="more">再多看一些</button></p>${list.length ? '' : `<p class="empty">${s ? '架子還是空的。到片庫把喜歡的片拖過來，或在單支片的頁面按架子的名字。' : '沒有找到。'}<a href="#/">回片庫</a></p>`}`;
  paintWall(list, note, off);
  if ($('#mk')) $('#mk').onclick = async () => { if (await newShelf(key.slice(0, 60), key)) $('#mk').remove(); };
  if ($('#rn')) $('#rn').onclick = () => { $('.head h1').innerHTML = `<input maxlength="60" aria-label="架子的名字" value="${e(s.name)}">`; const x = $('.head h1 input'); x.focus(); x.select(); let done = false; const save = async ok => { if (done) return; done = true; const v = x.value.trim(); if (ok && v && v != s.name) try { await api('/api/groups/' + s.id, {name: v}); s.name = v; clips.forEach(hay); trail[trail.length - 1].t = v; say('已改名'); } catch (q) { say(q.status == 409 ? `已經有「${v}」這個架子` : '沒有成功：' + q.message, true); } refresh?.(); }; x.onblur = () => save(true); x.onkeydown = k => { if (k.key == 'Enter' && !k.isComposing) save(true); else if (k.key == 'Escape') { k.stopPropagation(); save(false); } }; };
  if ($('#rmv')) $('#rmv').onclick = async ev => { const b = ev.target; if (!b.dataset.sure) { b.dataset.sure = 1; b.textContent = '確定刪掉？片都會留在片庫'; return; } try { await api('/api/groups/' + s.id, {delete: true}); shelves = shelves.filter(x => x != s); clips.forEach(hay); trail.pop(); say('架子刪掉了，片都還在片庫'); location.hash = '#/'; } catch (x) { say('沒有成功：' + x.message, true); } };
  onkey = k => { if (k.key == 'Escape' && !k.target.closest('input')) stepBack(); };
}

/* ---- clip ---- */
const PAINT = {close: '#ee8a45', mcu: '#cfe8b6', mid: '#8fbbd6', wide: '#4aa3e0', none: '#ddd8cc'};
// Known before the page is drawn, so late pictures do not push the sections around.
const shape = id => id == null ? 0 : new Promise(ok => { const i = new Image(); i.onload = () => ok(i.naturalWidth / i.naturalHeight); i.onerror = () => ok(0); setTimeout(ok, 600, 0); i.src = '/keyframe/' + encodeURIComponent(id); });
const spoke = c => c.segments.length || c.speech;
function jumps(c, rel) {
  const to = [[c.how.shots.length || c.has_video, 'tl', '整支的節奏'], [c.cells.length, 'beats', '一格一格看'], [rel.length, 'rel', '接著看'], [c.how.facts.length || c.how.score, 'made', '怎麼做的'], [spoke(c), 'segs', '片裡說了什麼'], [c.post, 'post', '原本的貼文']].filter(x => x[0]);
  return to.length > 1 ? `<nav class="kinds jump" aria-label="這一頁">${to.map(x => `<button data-to="p-${x[1]}">${x[2]}</button>`).join('')}</nav>` : '';
}
// The whole clip on one line: cuts coloured by framing, the sound under it, marks, and a stretch you can take out.
function share(list, key, names) { // by screen time, so a run of flash cuts does not outweigh one long shot
  const sum = {}; let all = 0; list.forEach(s => { const k = s[key]; if (!k) return; const d = Math.max(0, s.end - s.start); sum[k] = (sum[k] || 0) + d; all += d; });
  return all ? Object.entries(sum).sort((a, b) => b[1] - a[1]).map(([k, d]) => [k, names ? names[k] : k, Math.round(100 * d / all)]) : [];
}
function rhythm(c) {
  const S = c.how.shots, D = c.duration_sec || 1, fams = c.how.families, sized = S.some(s => fams[s.family]), [ok, all] = c.how.sized; if (!S.length && !c.has_video) return '';
  const fam = sized ? share(S.map(s => ({...s, family: fams[s.family] ? s.family : 'none'})), 'family', {...fams, none: '看不出來'}) : [], mov = share(S, 'move');
  return `<section class="tl" id="p-tl"><h2>整支的節奏</h2><p class="lead">${S.length ? `${S.length} 個鏡頭，平均一個 ${sec(D / S.length)}。` : ''}${c.has_video ? '點一下就跳到那個地方。想留下其中一段，在聲音上拖拉就能選起來。' : ''}</p>
<div class="tr0" id="tr0">${S.length ? `<div class="cuts">${S.map((s, i) => `<i data-s="${s.start}" style="left:${100 * s.start / D}%;width:${100 * (s.end - s.start) / D}%;background:${sized ? PAINT[s.family] || PAINT.none : INKS[i % 2 ? 2 : 3]}" title="${e([`${sec(s.start)}起，${sec(s.end - s.start)}`, s.size, s.move].filter(Boolean).join('，'))}"></i>`).join('')}</div>` : ''}
${c.has_video ? '<div class="snd" id="snd"><svg viewBox="0 0 200 60" preserveAspectRatio="none" aria-hidden="true"></svg><b id="cut"></b></div>' : ''}${c.how.marks.map(m => `<u style="left:${100 * m.t / D}%" title="${e(m.label)}"></u>`).join('')}<s id="hd"></s></div>
<p class="ax"><span>0:00</span><span>${sec(D)}</span></p>
${fam.length ? `<p class="key">${fam.map(([k, n, p]) => `<span><i style="background:${PAINT[k]}"></i>${e(n)} ${p}%</span>`).join('')}</p>${ok * 2 < all ? `<p class="fine">景別的比例，是用 ${ok} 張看得出遠近的截圖算的，這支總共有 ${all} 張。</p>` : ''}` : S.length ? '<p class="fine">一塊顏色是一個鏡頭。這支還沒標出哪些是遠景、哪些是特寫。</p>' : ''}
${mov.length ? `<p class="key"><span>鏡頭怎麼動</span>${mov.map(([, n, p]) => `<span>${e(n)} ${p}%</span>`).join('')}</p>` : ''}
${c.has_video ? `<div class="ps io"><button class="pill" data-io="a">從這裡開始</button><button class="pill" data-io="b">到這裡結束</button><span id="ioT">還沒選段落</span><button class="pill" data-io="x" hidden>取消這一段</button>${c.segments.length ? '<button class="pill" data-io="srt">下載字幕檔</button>' : ''}</div>` : ''}
${c.how.marks.length ? `<ol class="mks">${c.how.marks.map(m => `<li><button data-s="${m.t}" class="cr">${sec(m.t)}</button><span data-s="${m.t}"><b>${e(m.label)}</b>${m.note ? ' ' + e(m.note) : ''}</span></li>`).join('')}</ol>` : ''}</section>`;
}
const clock = (t, dot) => { const ms = Math.round(Math.max(0, t) * 1000), p = (n, w) => String(n).padStart(w, '0'); return `${p(Math.floor(ms / 36e5), 2)}:${p(Math.floor(ms / 6e4) % 60, 2)}:${p(Math.floor(ms / 1000) % 60, 2)}${dot}${p(ms % 1000, 3)}`; };
function wireRhythm(c, my) {
  $$('[data-to]').forEach(b => b.onclick = () => $('#' + b.dataset.to).scrollIntoView());
  const v = $('#v'), snd = $('#snd'), D = c.duration_sec || 1; let a = null, b = null; if (!v) return;
  const io = () => { const on = a != null || b != null, lo = a ?? 0, hi = b ?? D; if (!snd) return; $('#cut').style.cssText = on ? `left:${100 * lo / D}%;width:${100 * (hi - lo) / D}%` : 'display:none'; $('#ioT').textContent = on ? `${sec(lo)} 到 ${sec(hi)}` : '還沒選段落'; $('[data-io=x]').hidden = !on; const s = $('[data-io=srt]'); if (s) s.textContent = on ? '下載這一段的字幕檔' : '下載字幕檔'; };
  $$('[data-io]').forEach(x => x.onclick = () => {
    const k = x.dataset.io, t = v.currentTime;
    if (k == 'a') { a = t; if (b != null && b <= a) b = null; } else if (k == 'b') { b = t; if (a != null && a >= b) a = null; } else if (k == 'x') a = b = null;
    else {
      const lo = a ?? 0, hi = b ?? Infinity, L = c.segments.filter(s => s.end > lo && s.start < hi); if (!L.length) { say('這一段沒有人說話'); return; }
      const l = document.createElement('a'); l.href = URL.createObjectURL(new Blob([L.map((s, i) => `${i + 1}\n${clock(Math.max(s.start, lo) - lo, ',')} --> ${clock(Math.min(s.end, hi) - lo, ',')}\n${s.zh || s.text}\n`).join('\n')], {type: 'text/plain'})); l.download = `${c.id}.srt`; l.click(); setTimeout(() => URL.revokeObjectURL(l.href), 1000);
    }
    io();
  });
  io();
  fetch(`/api/waveform/${encodeURIComponent(c.id)}?bins=200`).then(r => r.json()).then(d => { if (my == token) $('#snd svg').innerHTML = d.peaks.map((p, i) => { const h = Math.max(1, p * 56); return `<rect x="${i + .15}" y="${(60 - h) / 2}" width=".7" height="${h}"/>`; }).join(''); }).catch(() => {});
  snd.onpointerdown = ev => {
    if (ev.button) return; const R = snd.getBoundingClientRect(), at = x => Math.max(0, Math.min(1, (x - R.left) / R.width)) * D, t0 = at(ev.clientX); let far = false; snd.setPointerCapture(ev.pointerId);
    snd.onpointermove = m => { if (!far && Math.abs(m.clientX - ev.clientX) < 5) return; far = true; const t = at(m.clientX); a = Math.min(t0, t); b = Math.max(t0, t); io(); };
    snd.onpointerup = snd.onpointercancel = up => { snd.onpointermove = snd.onpointerup = snd.onpointercancel = null; if (up.type == 'pointerup') { v.currentTime = far ? a : t0; if (!far) v.play().catch(() => {}); } };
  };
  const spans = $$('.segs li'), beats = $$('.bt'), last = (L, f, t) => { let k = -1; L.forEach((x, i) => { if (f(x) <= t + .01) k = i; }); return k; };
  v.ontimeupdate = () => {
    const t = v.currentTime, s = c.segments.findIndex(x => t >= x.start && t < x.end), k = last(c.cells, x => x.start_sec, t); $('#hd').style.left = 100 * Math.min(1, t / D) + '%';
    spans.forEach((x, i) => x.classList.toggle('on', i == s)); beats.forEach((x, i) => x.classList.toggle('on', i == k));
  };
  // Speech as captions, in the player's own caption menu.
  const vtt = f => 'WEBVTT\n\n' + c.segments.map(s => `${clock(s.start, '.')} --> ${clock(Math.max(s.end, s.start + .001), '.')}\n${f(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')}\n`).join('\n');
  const track = (label, lang, f) => { const t = document.createElement('track'); t.kind = 'subtitles'; t.label = label; t.srclang = lang; t.src = URL.createObjectURL(new Blob([vtt(f)], {type: 'text/vtt'})); v.append(t); };
  if (c.segments.length) { if (c.segments.some(s => s.zh)) track('中文', 'zh-Hant', s => s.zh || s.text); track('原文', 'und', s => s.text); }
}
function made(c) {
  const H = c.how, S = H.score; if (!H.facts.length && !S) return '';
  return `<section class="made" id="p-made"><h2>怎麼做的</h2><div class="mg">${H.facts.length ? `<dl>${H.facts.map(([k, v]) => `<div><dt>${e(k)}</dt><dd>${e(v)}</dd></div>`).join('')}</dl>` : ''}
${S ? `<div class="sc"><p class="big"><b id="ov">${(+S.overall || 0).toFixed(1)}</b><span>AI 看開場、畫面、節奏和結構打的分數，滿分 10。你在意的不一樣，可以自己調比重。</span></p>${S.dims.map(d => `<p class="mt1"><span>${e(d.label)}</span><i><b style="width:${Math.max(0, Math.min(100, d.value * 10))}%"></b></i><span>${(+d.value).toFixed(1)}</span></p>`).join('')}${S.reasoning ? `<p class="rs">${e(S.reasoning)}</p>` : ''}
<details><summary>換成我在意的比重</summary>${S.dims.map(d => `<label class="mt1"><span>${e(d.label)}</span><input type="range" min="0" max="100" value="${Math.round(d.weight * 100)}" data-w="${d.key}"><span></span></label>`).join('')}<button class="pill" id="wr">改回原本的比重</button></details></div>` : ''}</div></section>`;
}
function wireMade(c) {
  const S = c.how.score, W = $$('[data-w]'); if (!S) return;
  const go = () => { const sum = W.reduce((n, x) => n + +x.value, 0), same = W.every((x, i) => +x.value == Math.round(S.dims[i].weight * 100)); W.forEach(x => x.nextElementSibling.textContent = sum ? Math.round(100 * x.value / sum) + '%' : '0%'); $('#ov').textContent = same && S.overall != null ? (+S.overall).toFixed(1) : sum ? W.reduce((n, x, i) => n + S.dims[i].value * x.value / sum, 0).toFixed(1) : '—'; };
  W.forEach(x => x.oninput = go); $('#wr').onclick = () => { W.forEach((x, i) => x.value = Math.round(S.dims[i].weight * 100)); go(); }; go();
}
function posted(c) {
  const p = c.post; if (!p) return ''; const br = t => e(t).replace(/\n/g, '<br>');
  const state = m => m.clip_id == c.id ? '就是這一支' : m.clip_id ? `<a href="#/v/${encodeURIComponent(m.clip_id)}">打開這支</a>` : m.request == 'pending' ? '已排隊等分析' : `${m.request == 'failed' ? `上次沒成功${m.error ? '：' + e(m.error) : ''}<br>` : ''}<button class="pill" data-rq="${m.idx}">也分析這支</button>`;
  return `<section class="post" id="p-post"><h2>原本的貼文</h2>${p.caption ? `<p class="cap">${br(p.caption)}</p>` : ''}${p.thread.map(t => `<p class="cap">${br(t)}</p>`).join('')}
${p.counts.length ? `<p class="cr">${p.counts.map(([n, k]) => `${n} ${(+k).toLocaleString()}`).join('，')}${p.fetched_at ? `（${e(String(p.fetched_at).slice(0, 10))} 的數字）` : ''}</p>` : ''}
${p.media.length ? `<div class="pmg">${p.media.map(m => `<div>${m.image_id != null ? `<img src="/api/post-media/${encodeURIComponent(m.image_id)}" alt="" loading="lazy">` : ''}<p>${m.kind == 'image' ? '照片' : `影片，${state(m)}`}</p></div>`).join('')}</div>` : ''}</section>`;
}
function wirePosted(c) {
  $$('[data-rq]').forEach(b => b.onclick = async () => { b.disabled = true; try { await api(`/api/request-analysis/${encodeURIComponent(c.post.id)}/${b.dataset.rq}`, {}); b.replaceWith('已排隊等分析'); } catch (x) { b.disabled = false; say('沒有成功：' + x.message, true); } });
}
async function clipPage(id, my) {
  M.innerHTML = '<p class="empty px">讀取中</p>';
  let c; try { c = (await api('/api/clips/' + encodeURIComponent(id))).clip; } catch (x) { if (my == token) M.innerHTML = `<p class="empty">找不到這支片。<a href="#/">回片庫</a></p>`; return; }
  const ar = await shape(c.cells[0]?.keyframe_id);
  if (my != token) return;
  const has = k => board && board.slots.some(s => s.video_id == c.id && Math.abs(s.t_sec - k.t_sec) < .01);
  const web = /^https?:/i.test(c.url), at = seq.findIndex(x => x.id == c.id), row = clips.find(x => x.id == c.id), rel = row ? related(row) : [], top = row ? [...row.words].sort((a, b) => row.key.has(b) - row.key.has(a) || IDF.get(b) - IDF.get(a)).slice(0, 10) : [], side = (x, t) => x ? `<a data-side href="#/v/${encodeURIComponent(x.id)}" style="--c:${ink(x.id)}">${t}<b>${e(x.title)}</b></a>` : '<span></span>';
  const seen = new Set(), said = new Set(), maker = row && clips.filter(x => x.uploader && x.uploader == c.uploader).length > 1;
  const info = [SRC[c.platform] || c.platform, c.uploader].filter(Boolean).map(e); if (maker) info[1] = `<a href="#/by/${encodeURIComponent(c.uploader)}">${info[1]}</a>`; info.push(sec(c.duration_sec));
  M.innerHTML = walked(c.title) + `<section class="head${ar > 1 ? ' wide' : ''}" style="--c:${ink(c.id)}"><div><h1 class="${c.title.length > 22 ? 'long' : ''}">${e(c.title)}</h1><p class="q">${linked(c.summary, new Set())}</p><p class="info">${info.join('，')}，${c.shot_count ? c.shot_count + ' 個鏡頭' : '還沒切鏡頭'}${web ? `<br><a href="${e(c.url)}" target="_blank" rel="noopener noreferrer">看原本的影片</a>` : ''}</p>
${top.length ? `<p class="tw"><span>從這些詞找</span>${top.map(w => `<a href="${wordHref(w)}">${e(w)}</a>`).join('')}</p>` : ''}
${row ? `<button class="pill" id="star" aria-pressed="${!!row.starred}">${row.starred ? '★ 已加星號' : '★ 加星號'}</button>` : ''}
<div class="note"><label for="nt">我為什麼留這支</label><textarea id="nt" maxlength="500" placeholder="這支要拿來做什麼？">${e(c.note)}</textarea></div>${row ? '<div class="onsh"></div>' : ''}</div>
${c.has_video ? `<video class="vid" id="v" src="/api/stream/${encodeURIComponent(c.id)}" ${c.cells[0] ? `poster="/keyframe/${c.cells[0].keyframe_id}"` : ''} controls playsinline preload="metadata"></video>` : `<div>${kf(c.cells[0]?.keyframe_id)}<p class="info">影片檔不在這台電腦上，只剩截圖。</p></div>`}</section>
${jumps(c, rel)}${rhythm(c)}
<section class="beats" id="p-beats"><h2>一格一格看</h2><div class="bg" style="--ar:${ar || 'auto'}">${c.cells.map((k, i) => `<div class="bt"><button class="im" data-s="${k.start_sec}" aria-label="從 ${k.start_sec} 秒播放">${kf(k.keyframe_id)}</button><p class="cr">${sec(k.start_sec)}起，${k.measured ? '' : '約 '}${sec(k.dur_sec)}${k.look.length ? '<br>' + k.look.map(e).join('，') : ''}</p><p class="d" title="${e(k.description)}">${linked(k.description, seen)}</p><button class="pill" data-c="${i}" aria-pressed="${!!has(k)}">${has(k) ? '已加入' : '用這一格'}</button></div>`).join('') || '<p>這支片還沒有截圖。</p>'}</div></section>
${rel.length ? `<section class="rel" id="p-rel"><h2>接著看</h2><div class="rg">${rel.map(x => card(x.c, x.why)).join('')}</div></section>` : ''}
${made(c)}
${c.segments.length ? `<section class="segs" id="p-segs"><h2>片裡說了什麼</h2><ol>${c.segments.map(s => `<li><button data-s="${s.start}" class="cr" aria-label="從 ${sec(s.start)} 播放">${sec(s.start)}</button><span data-s="${s.start}" ${s.zh ? `title="${e(s.text)}"` : ''}>${linked(s.zh || s.text, said)}</span></li>`).join('')}</ol></section>` : `<section class="segs" id="p-segs"><h2>片裡說了什麼</h2><p class="lead">${c.speech ? linked(c.speech, said) : '這支沒有逐字稿，可能只有音樂。'}</p></section>`}
${posted(c)}
<nav class="pn" aria-label="前後兩支">${at < 0 ? '' : side(seq[at - 1], '上一支') + side(seq[at + 1], '下一支')}</nav>`;
  wireRhythm(c, my); wireMade(c); wirePosted(c);
  $$('[data-side]').forEach(a => a.onclick = () => swap = true);
  $$('[data-s]').forEach(b => b.onclick = ev => { if (ev.target.closest('a')) return; const v = $('#v'); if (!v) return; v.currentTime = +b.dataset.s; v.play().catch(() => {}); v.scrollIntoView({block: 'nearest'}); });
  const panel = () => {
    const box = $('.onsh'); if (!box) return; const on = onShelves(row), auto = shelves.filter(s => !s.set.has(row.id) && s.query && match(row, split(s.query))), n = s => rel.filter(x => s.set.has(x.c.id)).length;
    const rest = bySize().map(x => x[0]).filter(s => !on.includes(s)), hint = rest.filter(s => !auto.includes(s) && n(s)).sort((a, b) => n(b) - n(a)).slice(0, 3), open = box.querySelector('details')?.open;
    box.innerHTML = `<p class="lb2">放在哪個架子</p><div class="ps">${on.map(s => `<span class="mem"><a href="#/s/${s.id}">${e(s.name)}</a><button data-rm="${s.id}" aria-label="從「${e(s.name)}」拿下來" title="拿下來">×</button></span>`).join('')}${auto.map(s => `<span class="mem"><a href="#/s/${s.id}" title="搜尋「${e(s.query)}」自動放進來的">${e(s.name)}（自動）</a></span>`).join('')}${hint.map(s => `<button class="pill" data-ad="${s.id}">放到「${e(s.name)}」，那裡有 ${n(s)} 支相近的片</button>`).join('')}</div><details ${open ? 'open' : ''}><summary>其他架子</summary><div class="ps">${rest.filter(s => !hint.includes(s)).map(s => `<button class="pill" data-ad="${s.id}">${e(s.name)}</button>`).join('')}${newForm}</div></details>`;
    box.querySelectorAll('[data-ad],[data-rm]').forEach(b => b.onclick = () => shelve(shelves.find(s => s.id == (b.dataset.ad || b.dataset.rm)), row, !!b.dataset.ad)); wireForm(box.querySelector('form'), row);
  };
  panel(); refresh = panel;
  if ($('#star')) $('#star').onclick = async () => { const on = !row.starred; try { await api('/api/annotate/' + encodeURIComponent(c.id), {starred: on}); row.starred = on; $('#star').setAttribute('aria-pressed', on); $('#star').textContent = on ? '★ 已加星號' : '★ 加星號'; } catch (x) { say('沒有成功：' + x.message, true); } };
  let t, saved = c.note; const nt = $('#nt');
  const put = async () => { clearTimeout(t); const v = nt.value; if (v == saved) return; try { await api('/api/annotate/' + encodeURIComponent(c.id), {note: v}); saved = v; if (row) { row.note = v.trim(); hay(row); } say('已存'); } catch (x) { say('沒有存到：' + x.message, true); } };
  nt.oninput = () => { clearTimeout(t); t = setTimeout(put, 600); }; nt.onblur = put;
  let line = Promise.resolve(); // one at a time: two quick clicks must not race on the board's rev
  $$('[data-c]').forEach(b => b.onclick = () => line = line.then(async () => {
    const k = c.cells[+b.dataset.c];
    try {
      await (dirty ? push() : saving);
      if (!has(k)) { if (!board) await newBoard(); if (row) row.used = 1; board = (await api(`/api/boards/${board.id}/add`, {video_id: c.id, t_sec: k.t_sec, dur_sec: k.dur_sec, note: ''})).board; say('已加入「我要做的」'); }
      else { const i = board.slots.findIndex(s => s.video_id == c.id && Math.abs(s.t_sec - k.t_sec) < .01); if (board.slots[i].note) say('這一格有你寫的字，要拿掉請到「我要做的」'); else { board.slots.splice(i, 1); await push(); say('已拿掉'); } }
    } catch (x) { if (!blocked) say('沒有成功：' + x.message, true); }
    b.setAttribute('aria-pressed', !!has(k)); b.textContent = has(k) ? '已加入' : '用這一格'; nav();
  }));
  const go = d => { const x = seq[at + d]; if (x) { if (seq == view) sel = at + d; swap = true; location.hash = '#/v/' + encodeURIComponent(x.id); } };
  onkey = k => { if (k.target.closest('textarea,input,video')) return; if (k.key == 'Escape') stepBack(); else if (at >= 0 && k.key == 'ArrowLeft') go(-1); else if (at >= 0 && k.key == 'ArrowRight') go(1); };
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
const hay = c => c.hay = [c.title, c.raw_title, c.uploader, c.note, c.summary, ...onShelves(c).map(s => s.name)].join(' ').toLowerCase();
function go() {
  const my = ++token; if (dirty && !blocked) push().catch(() => {}); stop(); clearInterval(snowT); $('.dock')?.remove(); onkey = refresh = null; M.style.minHeight = ''; nav(); const h = location.hash;
  if (h.startsWith('#/make')) make(); else if (h.startsWith('#/v/')) clipPage(decodeURIComponent(h.slice(4)), my); else if (/^#\/(w|by|s)\/./.test(h)) { const [, k, v] = h.match(/^#\/(\w+)\/(.*)/); listPage(k, decodeURIComponent(v), my); } else home(); scrollTo(0, 0);
}
addEventListener('keydown', k => { if (onkey && !k.metaKey && !k.ctrlKey && !k.altKey && !k.isComposing) onkey(k); });
(async () => {
  M.innerHTML = '<p class="empty px">讀取中</p>';
  try {
    const [a, b, d] = await Promise.all([api('/api/clips'), api('/api/boards'), api('/api/shelves')]); clips = a.clips; boards = b.boards;
    clips.forEach((c, i) => c.no = clips.length - i); d.shelves.forEach(s => { s.set = new Set(s.video_ids); shelves.push(s); }); clips.forEach(hay); learn();
    const id = +store.get('rsBoard'), pickId = boards.some(x => x.id == id) ? id : boards[0]?.id; if (pickId) await useBoard(pickId);
  } catch (x) { M.innerHTML = `<p class="empty">片庫讀不到：${e(x.message)}</p>`; return; }
  filter(); addEventListener('hashchange', go); go();
  lookup(shelves.flatMap(s => split(s.query))).then(() => refresh?.());
})();
