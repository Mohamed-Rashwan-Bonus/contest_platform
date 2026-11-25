(() => {
const $ = s => document.querySelector(s);
const canManage = document.body.dataset.canManage === 'true';
const cookie = n => (document.cookie.match('(?:^|; )' + n + '=([^;]*)') || [])[1] || '';
const pad = n => String(n).padStart(2, '0');
const fmt = s => pad(Math.floor(s / 3600)) + ':' + pad(Math.floor(s % 3600 / 60)) + ':' + pad(s % 60);
const PH = { waiting: 'لم تبدأ', running: 'جارية الآن', paused: 'متوقفة مؤقتًا', closed: 'انتهت' };
let D = null, off = 0, filled = false;
function el(t, c, x) { const e = document.createElement(t); if (c) e.className = c; if (x != null) e.textContent = x; return e; }
async function call(data) {
  const r = await fetch('/api/admin/control', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': cookie('csrftoken') }, body: JSON.stringify(data) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) {
    const messages = {
      forbidden: 'حسابك لا يملك صلاحية هذا الإجراء.',
      settings_locked: 'لا يمكن تغيير إعدادات المسابقة أثناء تشغيلها أو إيقافها مؤقتًا.',
      reset_required: 'توجد بيانات من مسابقة سابقة. يجب على المشرف مسح بيانات التجربة أولًا.',
      not_ready: 'جهّز فريقًا واحدًا على الأقل وبنك أسئلة نشطًا قبل البدء.',
      confirm_required: 'أكد الإجراء في نافذة التأكيد ثم أعد المحاولة.'
    };
    alert(messages[j.error] || ('تعذر التنفيذ: ' + (j.error || r.status)));
  }
  await load(); return j;
}
function btn(label, fn, cls, confirmMsg) { const b = el('button', 'btn sm ' + (cls || ''), label); b.onclick = () => { if (!confirmMsg || confirm(confirmMsg)) fn(); }; return b; }
const act = (a, extra) => () => call({ action: a, ...(extra || {}) });
const local = ms => { const d = new Date(ms); return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + 'T' + pad(d.getHours()) + ':' + pad(d.getMinutes()); };

async function load() {
  const r = await fetch('/api/admin/overview'); if (!r.ok) return location.href = '/admin/login/?next=/dashboard/';
  D = await r.json(); off = D.server_time - Date.now(); draw();
}
function draw() {
  const c = D.config, s = D.stats, b = D.bank;
  $('#phase').textContent = 'الحالة: ' + PH[c.phase];
  // الخطوات
  const per = Math.min(c.per_team, b.total);
  $('#q-sum').textContent = b.total ? b.total + ' سؤال (سهل ' + b.easy + ' ، متوسط ' + b.medium + ' ، صعب ' + b.hard + ')' + (b.total < c.per_team ? ' — أقل من المطلوب، سيحصل كل فريق على ' + per + ' سؤال فقط' : '') : 'لا توجد أسئلة بعد. ارفع ملف CSV.';
  $('#st-q').classList.toggle('good', b.total >= c.per_team);
  $('#t-sum').textContent = s.teams ? s.teams + ' فريق جاهز، ويمكنك تحميل أكواد الدخول.' : 'لا توجد فرق بعد. اكتب العدد واضغط إنشاء.';
  $('#st-t').classList.toggle('good', s.teams > 0);
  $('#s-summary').textContent = 'المدة: ' + c.duration + ' دقيقة، عدد الأسئلة: ' + c.per_team + '، مهلة التسليم: ' + c.grace + ' ثانية.';
  if (!filled) { $('#s-dur').value = c.duration; $('#s-per').value = c.per_team; $('#s-grace').value = c.grace; if (c.start_at) $('#s-start').value = local(c.start_at); filled = true; }
  drawControl(); drawStats(); drawTeams();
  const lg = $('#logs'); lg.innerHTML = '';
  D.logs.forEach(l => lg.append(el('div', '', new Date(l.at).toLocaleTimeString('ar-EG') + ' — ' + l.actor + ' — ' + l.action + ' ' + l.detail)));
}
function drawControl() {
  const c = D.config, s = D.stats, b = D.bank, box = $('#ctl-card'); box.innerHTML = '';
  const wrap = el('div', 'hero-ctl'), left = el('div'), right = el('div', 'row');
  const ready = b.total > 0 && s.teams > 0;
  if (c.phase === 'running' || c.phase === 'paused') {
    left.append(el('p', 'lab', c.phase === 'paused' ? 'المسابقة متوقفة مؤقتًا' : 'المسابقة جارية، الوقت المتبقي'), Object.assign(el('div', 'big mono'), { id: 'rem' }));
    right.append(btn(c.status === 'paused' ? 'استئناف' : 'إيقاف مؤقت', act(c.status === 'paused' ? 'resume' : 'pause'), 'light'));
    right.append(btn('إنهاء المسابقة', act('end', { confirm: true }), 'red', 'إنهاء المسابقة الآن للجميع؟'));
  } else if (c.phase === 'closed') {
    left.append(el('p', 'lab', 'انتهت المسابقة'), el('h2', '', s.submitted + ' من ' + s.teams + ' فريق سلّموا'));
    right.append(btn(c.published ? 'إخفاء الترتيب' : 'نشر الترتيب للجميع', act(c.published ? 'unpublish' : 'publish'), c.published ? 'light' : ''));
    right.append(btn('تحديث الترتيب الآن', act('refresh_lb'), 'light'));
    const a = el('a', 'btn sm light', 'تحميل النتائج (CSV)'); a.href = '/dashboard/export.csv'; a.style.textDecoration = 'none'; right.append(a);
    const x = el('a', 'btn sm light', 'تحميل النتائج (Excel)'); x.href = '/dashboard/export.xlsx'; x.style.textDecoration = 'none'; right.append(x);
  } else {
    const sched = c.status === 'active' && c.start_at;
    left.append(el('p', 'lab', sched ? 'مجدولة' : 'جاهز للبدء؟'), el('h2', '', sched ? 'تبدأ ' + new Date(c.start_at).toLocaleString('ar-EG') : ready ? 'كل شيء جاهز' : 'أكمل الخطوات بالأسفل أولًا'));
    const go = btn('ابدأ المسابقة الآن', async () => {
      if (canManage) {
        const saved = await call({ action: 'settings', duration: +$('#s-dur').value, per_team: +$('#s-per').value, confirm: true });
        if (!saved.ok) return;
      }
      await call({ action: 'start_now', confirm: true });
    }, 'go', 'بدء المسابقة الآن لمدة ' + $('#s-dur').value + ' دقيقة؟');
    go.disabled = !ready; right.append(go);
    if (c.start_at && !sched) right.append(btn('تفعيل المسابقة المجدولة', act('activate', { confirm: true }), 'light', 'تفعيل المسابقة في الموعد المحفوظ؟'));
  }
  wrap.append(left, right); box.append(wrap);
}
function drawStats() {
  const s = D.stats, st = $('#stats'); st.innerHTML = '';
  [['الفرق', s.teams], ['بدأت', s.started], ['سلّمت', s.submitted], ['متصلة الآن', s.online], ['متوسط الدرجات', s.avg ?? '-']].forEach(([l, v]) => { const d = el('div', 'card'); d.append(el('b', '', v), el('span', '', l)); st.append(d); });
}
function drawTeams() {
  const f = $('#tq').value.trim().toLowerCase(), tb = $('#tt'); tb.innerHTML = '';
  D.teams.filter(t => (t.name + t.code).toLowerCase().includes(f)).forEach(t => {
    const tr = el('tr'); tr.append(el('td', '', t.name), el('td', 'mono', t.code));
    const chip = t.submitted ? ['سلّم' + (t.late ? ' (متأخر)' : '') + (t.by_admin ? ' (أدمن)' : ''), t.late ? 'o' : 'g'] : t.started ? ['يحل' + (t.online ? '' : ' (غير متصل)'), t.online ? '' : 'o'] : ['لم يبدأ', 'r'];
    const st = el('td'); st.append(el('span', 'chip ' + chip[1], chip[0])); tr.append(st, el('td', 'sc', t.score ?? '-'));
    const a = el('td'); a.append(btn('+5 د', act('extend', { team_id: t.id, minutes: 5, confirm: true }), 'light', 'إضافة 5 دقائق للفريق ' + t.name + '؟'));
    if (t.started && !t.submitted) a.append(' ', btn('قبول المسودة', act('accept_draft', { team_id: t.id, confirm: true }), 'light', 'تسليم إجابات ' + t.name + ' من آخر نسخة محفوظة؟'));
    tr.append(a); tb.append(tr);
  });
}
// عدّاد الوقت المتبقي
setInterval(() => { const e = $('#rem'); if (e && D && D.config.ends_at) e.textContent = fmt(Math.max(0, Math.ceil((D.config.ends_at - (Date.now() + off)) / 1000))); }, 500);

// رفع الأسئلة
$('#q-file').onchange = async e => {
  const f = e.target.files[0]; if (!f) return;
  const text = await f.text(), m = $('#q-msg'); m.textContent = 'جاري الرفع...';
  const j = await call({ action: 'import_questions', csv: text });
  m.textContent = j.imported != null ? 'تم استيراد ' + j.imported + ' سؤال' + (j.bad_rows && j.bad_rows.length ? ' ، وتخطي صفوف بها مشاكل: ' + j.bad_rows.join(', ') : '') : 'الملف غير صحيح، تأكد من الأعمدة (حمّل النموذج).';
  e.target.value = '';
};
// إنشاء فرق
async function mk(data) { const j = await call({ action: 'make_teams', ...data }); if (j.created) $('#t-msg').textContent = 'تم إنشاء ' + j.created + ' فريق. حمّل الأكواد من الرابط أعلاه.'; }
$('#t-make').onclick = () => mk({ count: +$('#t-count').value });
$('#t-make2').onclick = () => mk({ names: $('#t-names').value });
$('#s-save').onclick = async () => {
  if (!confirm('حفظ مدة المسابقة وعدد الأسئلة لكل فريق؟')) return;
  await call({ action: 'settings', duration: +$('#s-dur').value, per_team: +$('#s-per').value, confirm: true }); $('#s-msg').textContent = 'تم الحفظ';
};
$('#s-sched').onclick = () => {
  if (confirm('تغيير موعد بداية المسابقة؟')) call({ action: 'settings', start_at: $('#s-start').value, confirm: true });
};
$('#s-gsave').onclick = () => {
  if (confirm('تغيير مهلة التسليم بعد انتهاء الوقت؟')) call({ action: 'settings', grace: +$('#s-grace').value, confirm: true });
};
$('#reset').onclick = () => { if (confirm('سيتم حذف كل التسليمات وتوزيع الأسئلة وإعادة المسابقة لحالة "لم تبدأ". متأكد؟')) call({ action: 'reset', confirm: true }); };
$('#tq').oninput = () => D && drawTeams();
load(); setInterval(load, 10000);
})();
