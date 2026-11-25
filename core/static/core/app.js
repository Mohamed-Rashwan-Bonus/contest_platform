(() => {
'use strict';
const $ = s => document.querySelector(s);
const sleep = ms => new Promise(r => setTimeout(r, ms));
const pad = n => String(n).padStart(2, '0');
const fmt = s => (s >= 3600 ? pad(Math.floor(s / 3600)) + ':' : '') + pad(Math.floor(s % 3600 / 60)) + ':' + pad(s % 60);
const cookie = n => (document.cookie.match('(?:^|; )' + n + '=([^;]*)') || [])[1] || '';

// ---------- تخزين محلي (IndexedDB مع بديل localStorage) ----------
const store = {
  db: null,
  async init() {
    try {
      this.db = await new Promise((res, rej) => {
        const r = indexedDB.open('contest', 1);
        r.onupgradeneeded = () => r.result.createObjectStore('kv');
        r.onsuccess = () => res(r.result); r.onerror = () => rej();
      });
    } catch (e) { this.db = null; }
  },
  async get(k) {
    if (!this.db) { try { return JSON.parse(localStorage.getItem(k) || 'null'); } catch (e) { return null; } }
    return new Promise(res => { const q = this.db.transaction('kv').objectStore('kv').get(k); q.onsuccess = () => res(q.result || null); q.onerror = () => res(null); });
  },
  async set(k, v) {
    if (!this.db) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} return; }
    return new Promise(res => { const tx = this.db.transaction('kv', 'readwrite'); tx.objectStore('kv').put(v, k); tx.oncomplete = res; tx.onerror = res; });
  },
};

// ---------- شبكة ----------
let online = true;
function setConn(ok) {
  online = ok;
  $('#conn').classList.toggle('off', !ok);
  $('#conn-t').textContent = ok ? 'متصل' : 'غير متصل، إجاباتك محفوظة على جهازك';
}
window.addEventListener('offline', () => setConn(false));
window.addEventListener('online', () => { setConn(true); if (dirty && !submitted) scheduleDraftSync(250); });
async function api(path, data) {
  const opt = data === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': cookie('csrftoken') }, body: JSON.stringify(data) };
  const ctl = new AbortController(); const to = setTimeout(() => ctl.abort(), 12000);
  try {
    const r = await fetch(path, { ...opt, signal: ctl.signal, credentials: 'same-origin' });
    const j = await r.json().catch(() => ({}));
    setConn(true);
    return { status: r.status, ...j };
  } catch (e) { setConn(false); return { status: 0, error: 'network' }; }
  finally { clearTimeout(to); }
}

// ---------- حالة ----------
let S = {}, offset = 0, Q = [], A = {}, R = {}, ackR = {}, M = {}, cur = 0, key = '', dirty = false, submitted = null, timerOn = false, stateSyncOn = false, autoDone = false, pendingAuto = false, pausedRemaining = null, syncTimer = null, syncingDraft = false;
const now = () => Date.now() + offset;
function screen(id) {
  document.querySelectorAll('.screen').forEach(e => e.classList.toggle('on', e.id === 's-' + id));
  $('#nav-main').classList.toggle('on', id !== 'rank'); $('#nav-rank').classList.toggle('on', id === 'rank');
  scrollTo(0, 0);
}
function applyState(st) {
  S = st; offset = st.server_time - Date.now();
  pausedRemaining = st.phase === 'paused' ? Math.max(0, (st.ends_at - st.server_time) / 1000) : null;
  const notice = $('#pause-notice');
  if (notice) {
    notice.classList.toggle('hide', st.phase !== 'paused');
    notice.textContent = st.phase === 'paused' ? 'المسابقة متوقفة مؤقتًا. الوقت متجمّد، والتسليم النهائي متاح بعد الاستئناف.' : '';
  }
  const submit = $('#rv-submit');
  if (submit) submit.disabled = st.phase === 'paused';
  if (st.title) { document.title = st.title; $('#title').textContent = st.title; }
}
async function persist(changedQid) {
  if (changedQid != null) {
    R[changedQid] = (R[changedQid] || 0) + 1;
    dirty = true;
  }
  if (key) await store.set(key, { A, R, ackR, M, cur });
  if (changedQid != null && !submitted) scheduleDraftSync(1200);
}
function scheduleDraftSync(delay) {
  if (syncTimer) clearTimeout(syncTimer);
  syncTimer = setTimeout(() => { syncTimer = null; syncDraftNow(); }, delay);
}
async function syncDraftNow() {
  if (syncingDraft || submitted || !dirty || !Q.length) return;
  syncingDraft = true;
  try {
    const snapA = { ...A }, snapR = { ...R };
    const r = await api('/api/draft', { answers: snapA, revisions: snapR });
    if (r.ok) {
      const srvRevs = r.revisions || snapR;
      const srvAns = r.answers || snapA;
      Object.keys(srvRevs).forEach(qid => {
        const sr = Number(srvRevs[qid]) || 0;
        if (sr > (ackR[qid] || 0)) ackR[qid] = sr;
        if (sr > (R[qid] || 0) && srvAns[qid] != null) {
          A[qid] = srvAns[qid];
          R[qid] = sr;
        }
      });
      dirty = Q.some(q => (R[q.id] || 0) > (ackR[q.id] || 0));
      if (key) await store.set(key, { A, R, ackR, M, cur });
      if (dirty && !submitted) scheduleDraftSync(1500);
    } else if (r.error === 'network' || r.error === 'throttled' || r.status === 0) {
      scheduleDraftSync(5000);
    }
  } finally {
    syncingDraft = false;
  }
}

// ---------- تسجيل الدخول ----------
$('#btn-login').onclick = login;
$('#code').addEventListener('keydown', e => { if (e.key === 'Enter') login(); });
async function login() {
  const code = $('#code').value.trim(); if (!code) return;
  $('#btn-login').disabled = true;
  const r = await api('/api/login', { code });
  $('#btn-login').disabled = false;
  const er = $('#login-err');
  if (r.error) {
    er.textContent = r.error === 'bad_code' ? 'الكود غير صحيح، راجع الكود وحاول مرة أخرى.' : r.error === 'throttled' ? 'محاولات كثيرة، انتظر قليلًا.' : 'تعذر الاتصال بالخادم، تأكد من الإنترنت وحاول مرة أخرى.';
    er.classList.remove('hide'); return;
  }
  er.classList.add('hide'); applyState(r); route();
}

// ---------- التوجيه ----------
async function route() {
  if (S.submitted) return showReceipt(S.submitted.receipt);
  if (S.started || S.phase === 'running') return enterQuiz();
  if (S.phase === 'waiting' || S.phase === 'paused') return waitRoom();
  closedScreen();
}
function closedScreen(why) {
  const bad = why === 'no_questions';
  $('#c-h').textContent = bad ? 'لا توجد أسئلة جاهزة' : 'انتهى وقت المسابقة';
  $('#c-p').textContent = bad ? 'لم يتم تجهيز بنك الأسئلة بعد. أبلغ المنظمين، ثم أعد تحميل الصفحة.' : 'لم يتم تسجيل تسليم لفريقك. تواصل مع المنظمين.';
  screen('closed');
}
async function waitRoom() {
  $('#w-team').textContent = S.team; $('#w-q').textContent = S.questions_count + ' أسئلة مختلفة لفريقك';
  screen('wait');
  let jitter = Math.random() * 2500, polled = 0;
  while (document.querySelector('#s-wait.on')) {
    const left = S.start_at ? Math.max(0, Math.ceil((S.start_at - now()) / 1000)) : null;
    $('#w-cd').textContent = S.phase === 'paused' ? 'متوقفة مؤقتًا' : left === null ? 'بانتظار المنظمين' : fmt(left);
    const pollEvery = left === 0 ? 1500 : (left === null || S.phase === 'paused' ? 5000 : 15000);
    if (Date.now() - polled > pollEvery) {
        polled = Date.now();
        const st = await api('/api/state');
        if (st.error === 'replaced' || st.error === 'auth') return sessionLost(st.error);
        if (!st.error) { applyState(st); if (S.phase === 'running') { await sleep(jitter); return enterQuiz(); } if (S.phase === 'closed') return closedScreen(); }
    }
    await sleep(250);
  }
}
function sessionLost(why) {
  screen('login');
  const er = $('#login-err');
  er.textContent = why === 'replaced' ? 'تم فتح حسابك من جهاز آخر. أدخل الكود لاستعادة الجلسة، وإجاباتك محفوظة.' : 'انتهت الجلسة. أدخل الكود مرة أخرى، وإجاباتك محفوظة.';
  er.classList.remove('hide');
}

// ---------- المسابقة ----------
async function enterQuiz() {
  let r = await api('/api/start', {});
  for (let n = 0; r.error === 'network' && n < 5; n++) { await sleep(1500); r = await api('/api/start', {}); }
  if (r.error === 'auth' || r.error === 'replaced') return sessionLost(r.error);
  if (r.error) { if (r.error === 'waiting' || r.error === 'paused') return waitRoom(); return closedScreen(r.error); }
  applyState(r);
  if (r.submitted) return showReceipt(r.submitted.receipt);
  Q = r.questions; key = 'team:' + S.team;
  const local = (await store.get(key)) || {};
  const srvA = r.draft || {}, srvR = r.draft_revisions || {};
  const locA = local.A || {}, locR = local.R || {}, locAck = local.ackR || {};
  A = {}; R = {}; ackR = {}; dirty = false;
  Q.forEach(q => {
    const id = String(q.id);
    const sAns = srvA[id];
    const sRev = Number(srvR[id]) || (sAns != null ? 1 : 0);
    const lAns = locA[id];
    const lRev = Number(locR[id]) || (lAns != null ? 1 : 0);
    if (lAns != null && lRev > sRev) {
      A[id] = lAns; R[id] = lRev; ackR[id] = Math.max(Number(locAck[id]) || 0, sRev);
      dirty = true;
    } else if (sAns != null) {
      A[id] = sAns; R[id] = sRev; ackR[id] = sRev;
    }
  });
  M = local.M || {}; cur = Math.min(local.cur || 0, Q.length - 1);
  await store.set(key, { A, R, ackR, M, cur });
  drawQ(); screen('quiz');
  if (dirty) scheduleDraftSync(400);
  if (!timerOn) { timerOn = true; tick(); backupLoop(); }
  if (!stateSyncOn) { stateSyncOn = true; quizStateLoop(); }
}
function drawQ() {
  const q = Q[cur];
  $('#qn').textContent = 'السؤال ' + (cur + 1) + ' من ' + Q.length;
  $('#qd').textContent = q.difficulty_label + ' · ' + (q.difficulty === 1 ? '1 نقطة' : q.difficulty === 2 ? '2 نقطتان' : '3 نقاط');
  $('#qt').textContent = q.text;
  const c = $('#qc'); c.textContent = q.code || ''; c.classList.toggle('hide', !q.code);
  const o = $('#qo'); o.innerHTML = '';
  q.options.forEach((t, k) => {
    const b = document.createElement('button'); b.className = 'opt' + (A[q.id] === k ? ' sel' : '');
    const l = document.createElement('b'); l.textContent = 'ABCD'[k];
    const s = document.createElement('span'); s.dir = 'auto'; s.textContent = t;
    b.append(l, s); b.onclick = () => { A[q.id] = k; persist(q.id); drawQ(); }; o.append(b);
  });
  $('#mk').classList.toggle('on', !!M[q.id]); $('#mk').textContent = M[q.id] ? 'معلّم للمراجعة ✓' : 'علّم للمراجعة';
  const g = $('#gr'); g.innerHTML = '';
  Q.forEach((x, n) => {
    const b = document.createElement('button'); b.textContent = n + 1;
    b.className = (n === cur ? 'cur ' : A[x.id] != null ? 'done ' : '') + (M[x.id] ? 'mk' : '');
    b.onclick = () => { cur = n; persist(); drawQ(); }; g.append(b);
  });
  $('#cnt').textContent = 'أجبت على ' + Object.keys(A).length + ' من ' + Q.length;
  $('#pv').disabled = cur === 0; $('#nx').disabled = cur === Q.length - 1;
}
$('#pv').onclick = () => { cur--; persist(); drawQ(); };
$('#nx').onclick = () => { cur++; persist(); drawQ(); };
$('#mk').onclick = () => { const id = Q[cur].id; M[id] = !M[id]; persist(); drawQ(); };

function tick() {
  if (submitted) return;
  const remaining = S.phase === 'paused' && pausedRemaining != null
    ? pausedRemaining : (S.ends_at - now()) / 1000;
  const rem = Math.max(0, Math.ceil(remaining));
  const total = Math.max(1, (S.ends_at - S.start_at) / 1000), p = Math.min(100, rem / total * 100);
  $('#tm').textContent = fmt(rem); $('#fl').style.width = p + '%';
  $('#fl').style.background = p < 10 ? '#d64545' : p < 25 ? '#e08a00' : '#1B3A7A';
  $('#tm').style.background = p < 10 ? '#d64545' : p < 25 ? '#c77700' : '#161d2f';
  if (rem === 0 && S.phase !== 'paused' && !autoDone) { autoDone = true; setTimeout(() => sendSubmit(true), Math.random() * 2500); }
  setTimeout(tick, 250);
}
async function quizStateLoop() {
  while (!submitted) {
    await sleep(5000);
    if (!document.querySelector('#s-quiz.on, #s-review.on')) continue;
    const st = await api('/api/state');
    if (st.error === 'replaced' || st.error === 'auth') { sessionLost(st.error); stateSyncOn = false; return; }
    if (!st.error) {
      applyState(st);
      if (st.submitted) { showReceipt(st.submitted.receipt); return; }
      if (pendingAuto && st.phase !== 'paused') {
        pendingAuto = false;
        sendSubmit(true);
      }
    }
  }
}

async function backupLoop() {
  while (!submitted) {
    await sleep(30000 + Math.random() * 10000);
    if (dirty && !submitted) await syncDraftNow();
  }
}

// ---------- المراجعة والتسليم ----------
$('#go-review').onclick = review;
$('#rv-back').onclick = () => screen('quiz');
function review() {
  const un = Q.filter(q => A[q.id] == null).length, mk = Q.filter(q => M[q.id]).length;
  $('#rv-sum').textContent = 'أجبت على ' + (Q.length - un) + ' من ' + Q.length + (un ? ' ، وبقي ' + un + ' بدون إجابة' : '') + (mk ? ' ، و' + mk + ' معلّمة للمراجعة' : '') + '.';
  const ul = $('#rv'); ul.innerHTML = '';
  Q.forEach((q, n) => {
    const li = document.createElement('li');
    const num = document.createElement('span'); num.className = 'num'; num.textContent = n + 1;
    const tx = document.createElement('span'); tx.className = 'tx'; tx.textContent = q.text;
    li.append(num, tx);
    const tag = (t, c) => { const s = document.createElement('span'); s.className = 'tag ' + c; s.textContent = t; li.append(s); };
    if (A[q.id] == null) tag('بدون إجابة', 'no'); else tag('تمت الإجابة', '');
    if (M[q.id]) tag('للمراجعة', 'mk');
    li.onclick = () => { cur = n; drawQ(); screen('quiz'); }; ul.append(li);
  });
  $('#rv-note').classList.remove('hide'); screen('review');
}
$('#rv-submit').onclick = () => { if (confirm('تأكيد التسليم النهائي؟ لا يمكن التعديل بعده.')) sendSubmit(false); };
$('#r-retry').onclick = () => sendSubmit(false);

let sending = false;
async function sendSubmit(auto) {
  if (sending || submitted) return; sending = true;
  screen('receipt'); setReceipt('sending');
  for (let n = 1; ; n++) {
    const r = await api('/api/submit', { answers: A, auto });
    if (r.ok) { sending = false; return showReceipt(r.receipt); }
    if (r.error === 'closed') { sending = false; return setReceipt('closed'); }
    if (r.error === 'auth' || r.error === 'replaced') { sending = false; setReceipt('auth'); return; }
    if (r.error === 'paused') {
      pendingAuto = pendingAuto || auto;
      sending = false;
      screen(auto ? 'quiz' : 'review');
      const notice = $('#pause-notice');
      if (notice) { notice.classList.remove('hide'); notice.textContent = 'المسابقة متوقفة مؤقتًا. تم حفظ إجاباتك كمسودة، وسيُستأنف التسليم بعد عودة المسابقة.'; }
      return;
    }
    setReceipt('retry', n); await sleep(Math.min(2000 + n * 1000, 10000));
  }
}
function setReceipt(mode, n) {
  const T = $('#r-tick'), H = $('#r-h'), P = $('#r-p');
  $('#r-rc').classList.add('hide'); $('#r-retry').classList.add('hide');
  T.style.background = '#e8eefb'; T.style.color = '#1B3A7A'; T.textContent = '…';
  if (mode === 'sending') { H.textContent = 'جاري الإرسال'; P.textContent = 'لا تُغلق الصفحة حتى يظهر رقم الإيصال.'; }
  if (mode === 'retry') { H.textContent = 'تعذر الإرسال، نعيد المحاولة'; P.textContent = 'المحاولة رقم ' + n + '. إجاباتك محفوظة على جهازك ولن تضيع، تأكد من الاتصال بالشبكة.'; }
  if (mode === 'closed') { T.style.background = '#fde4e4'; T.style.color = '#a02727'; T.textContent = '!'; H.textContent = 'انتهى وقت التسليم'; P.textContent = 'تواصل مع المنظمين فورًا وأخبرهم باسم فريقك، إجاباتك محفوظة.'; }
  if (mode === 'auth') { T.textContent = '!'; H.textContent = 'انتهت الجلسة'; P.textContent = 'أعد الدخول بكود الفريق ثم أعد التسليم. إجاباتك محفوظة على جهازك.'; $('#r-retry').classList.remove('hide'); }
}
function showReceipt(code) {
  submitted = code; screen('receipt');
  const T = $('#r-tick'); T.style.background = '#dcf3e4'; T.style.color = '#1b7a45'; T.textContent = '✓';
  $('#r-h').textContent = 'تم استلام إجاباتك'; $('#r-p').textContent = 'يمكنك إغلاق الصفحة الآن. ستظهر النتائج في صفحة الترتيب عند نشرها.';
  $('#r-code').textContent = code; $('#r-rc').classList.remove('hide'); $('#r-retry').classList.add('hide');
}

// ---------- الترتيب ----------
let rows = [];
$('#nav-rank').onclick = () => { screen('rank'); loadRank(); };
$('#nav-main').onclick = () => { if (S.team) route(); else screen('login'); };
async function loadRank() {
  const r = await api('/api/leaderboard');
  $('#rk-off').classList.toggle('hide', !!r.published); $('#rk-on').classList.toggle('hide', !r.published);
  if (!r.published) return;
  rows = r.rows;
  const pod = $('#podium'); pod.innerHTML = '';
  [rows[1], rows[0], rows[2]].forEach((x, i) => {
    const d = document.createElement('div'); d.className = 'pod p' + [2, 1, 3][i] + (x ? '' : ' empty');
    if (!x) { pod.append(d); return; }
    const n = document.createElement('div'); n.className = 'n'; n.textContent = x.rank;
    const t = document.createElement('div'); t.className = 't'; t.textContent = x.name;
    const s = document.createElement('div'); s.className = 's'; s.textContent = x.score;
    d.append(n, t, s); pod.append(d);
  });
  drawRows(); $('#rk-up').textContent = 'آخر تحديث ' + new Date(r.updated_at).toLocaleTimeString('ar-EG') + ' ، ويتجدد كل 3 دقائق';
}
function drawRows() {
  const f = $('#sr').value.trim().toLowerCase(), tb = $('#tb'); tb.innerHTML = '';
  rows.filter(r => r.name.toLowerCase().includes(f)).forEach(r => {
    const tr = document.createElement('tr');
    [[r.rank, 'r'], [r.name, ''], [r.score, 'sc'], [r.seconds == null ? '' : fmt(r.seconds), 'sc']].forEach(([v, c]) => { const td = document.createElement('td'); td.className = c; td.textContent = v; if (!c) td.dir = 'auto'; tr.append(td); });
    tb.append(tr);
  });
}
$('#sr').oninput = drawRows;
setInterval(() => { if (document.querySelector('#s-rank.on')) loadRank(); }, 180000);

// ---------- بدء التشغيل ----------
(async () => {
  await store.init();
  const st = await api('/api/state');
  if (st.error === 'network') return screen('login');
  if (st.error) { if (location.hash === '#rank') { screen('rank'); loadRank(); } return; }
  applyState(st); route();
})();
})();
