const state = {
  tab: 'overview',
  kind: 'all',
  labels: [],
  labelOptions: [],
  lockedOnly: false,
  recItems: [],
  page: 1,
  pageSize: 20,
  total: 0,
  recIds: [],
  currentRec: null,
  usePreview: true,
  previewTaskId: null,
  timers: {},
  tasks: [],
  taskPage: 1,
  taskPageSize: 20,
  taskTotal: 0,
  shareToken: '',
  shareCode: '',
  shareItems: [],
  shareDraft: null,
  shareResult: null,
  shareLinks: [],
  authed: true,
  serviceEnabled: true,
  authEnabled: false,
};

const TYPE_NAMES = { event: '事件下载', range: '手动导出', scan: '事件扫描', preview: '转码预览' };
const STATUS_MAP = {
  queued: ['等待中', 'gray'],
  running: ['进行中', 'blue'],
  done: ['已完成', 'green'],
  failed: ['失败', 'red'],
  cancelled: ['已取消', 'orange'],
};

function $(id) { return document.getElementById(id); }
function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
const ICON = {
  play: '<svg class="ic" viewBox="0 0 24 24"><path d="M8 5v14l11-7z" fill="currentColor"/></svg>',
  download: '<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12"/><path d="M7 10l5 5 5-5"/><path d="M4 21h16"/></svg>',
  share: '<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="M8.6 13.5l6.8 4M15.4 6.5l-6.8 4"/></svg>',
  note: '<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>',
  trash: '<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M8 6V4h8v2"/><path d="M19 6l-1 14H6L5 6"/><path d="M10 11v6M14 11v6"/></svg>',
  more: '<svg class="ic" viewBox="0 0 24 24"><circle cx="5" cy="12" r="1.8" fill="currentColor"/><circle cx="12" cy="12" r="1.8" fill="currentColor"/><circle cx="19" cy="12" r="1.8" fill="currentColor"/></svg>',
};
function heartIcon(filled) {
  return '<svg class="ic heart-ic" viewBox="0 0 24 24" fill="' + (filled ? 'currentColor' : 'none') +
    '" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1-1.1a5.5 5.5 0 0 0-7.8 7.8l1.1 1L12 21l7.7-7.6 1.1-1a5.5 5.5 0 0 0 0-7.8z"/></svg>';
}
function fmtBytes(n) {
  n = Number(n || 0);
  if (n >= 1073741824) return (n / 1073741824).toFixed(2) + ' GB';
  if (n >= 1048576) return (n / 1048576).toFixed(1) + ' MB';
  if (n >= 1024) return (n / 1024).toFixed(0) + ' KB';
  return n + ' B';
}
function fmtDur(sec) {
  sec = Math.round(Number(sec || 0));
  if (sec < 60) return sec + ' 秒';
  if (sec < 3600) return Math.floor(sec / 60) + ' 分 ' + (sec % 60) + ' 秒';
  return Math.floor(sec / 3600) + ' 小时 ' + Math.floor((sec % 3600) / 60) + ' 分';
}
function fmtTs(ts) {
  if (!ts) return '-';
  const d = new Date(ts * 1000);
  const p = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}
function fmtTsS(ts) {
  if (!ts) return '-';
  const d = new Date(ts * 1000);
  const p = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}
function fmtClock(ts) {
  if (!ts) return '-';
  const d = new Date(ts * 1000);
  const p = n => String(n).padStart(2, '0');
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}
function fmtUptime(sec) {
  sec = Math.max(0, Math.floor(Number(sec || 0)));
  const d = Math.floor(sec / 86400), h = Math.floor((sec % 86400) / 3600), m = Math.floor((sec % 3600) / 60);
  if (d > 0) return `${d} 天 ${h} 小时 ${m} 分`;
  if (h > 0) return `${h} 小时 ${m} 分`;
  if (m > 0) return `${m} 分 ${sec % 60} 秒`;
  return `${sec} 秒`;
}
function todayStr(offset = 0) {
  const d = new Date(Date.now() + offset * 86400000);
  const p = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}
function toast(msg, ms = 2600) {
  const t = $('toast');
  t.textContent = msg;
  t.classList.remove('hidden');
  clearTimeout(toast._t);
  toast._t = setTimeout(() => t.classList.add('hidden'), ms);
}
async function api(path, opts = {}) {
  const headers = Object.assign({ 'Content-Type': 'application/json' }, opts.headers || {});
  const r = await fetch(path, Object.assign({ cache: 'no-store' }, opts, { headers }));
  const ct = r.headers.get('content-type') || '';
  let data = null;
  if (ct.includes('json')) data = await r.json();
  if (r.status === 401 && !path.startsWith('/api/auth/') && !path.startsWith('/api/share/')) {
    showLogin();
    const err = new Error('需要登录');
    err.auth = true;
    throw err;
  }
  if (!r.ok) {
    const msg = (data && (data.detail || data.message)) || ('请求失败 ' + r.status);
    throw new Error(typeof msg === 'string' ? msg : JSON.stringify(msg));
  }
  return data;
}

/* ---------- login / logout ---------- */
function showLogin() {
  state.authed = false;
  $('loginOverlay').classList.remove('hidden');
  $('logoutBtn').classList.add('hidden');
  setTimeout(() => { try { $('loginPass').focus(); } catch (e) { } }, 60);
}
function hideLogin() {
  $('loginOverlay').classList.add('hidden');
  $('loginError').classList.add('hidden');
}
async function checkAuth() {
  try {
    const s = await fetch('/api/auth/status', { cache: 'no-store' }).then(r => r.json());
    if (s.required && !s.authed) { showLogin(); return false; }
    state.authed = true;
    hideLogin();
    $('logoutBtn').classList.toggle('hidden', !s.required);
    return true;
  } catch (e) {
    state.authed = true;
    return true;
  }
}
async function submitLogin() {
  const pw = $('loginPass').value;
  const err = $('loginError');
  try {
    const r = await fetch('/api/auth/login', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ password: pw }),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) {
      err.textContent = (typeof d.detail === 'string' ? d.detail : '') || '密码不正确';
      err.classList.remove('hidden');
      return;
    }
    $('loginPass').value = '';
    hideLogin();
    state.authed = true;
    const s = await fetch('/api/auth/status', { cache: 'no-store' }).then(x => x.json()).catch(() => ({}));
    $('logoutBtn').classList.toggle('hidden', !s.required);
    switchTab(state.tab || 'overview');
  } catch (e) {
    err.textContent = '登录失败：' + e.message;
    err.classList.remove('hidden');
  }
}
async function logout() {
  try { await api('/api/auth/logout', { method: 'POST', body: '{}' }); } catch (e) { }
  state.authed = false;
  $('loginPass').value = '';
  showLogin();
}

/* ---------- tabs ---------- */
document.querySelectorAll('.tab').forEach(btn => {
  btn.addEventListener('click', () => switchTab(btn.dataset.tab));
});
function switchTab(tab) {
  state.tab = tab;
  document.querySelectorAll('.tab').forEach(b => b.classList.toggle('active', b.dataset.tab === tab));
  document.querySelectorAll('.page').forEach(p => p.classList.toggle('hidden', p.id !== 'page-' + tab));
  if (tab === 'overview') loadOverview();
  if (tab === 'library') loadRecordings();
  if (tab === 'timeline') loadTimeline();
  if (tab === 'tasks') loadTasks();
  if (tab === 'settings') loadSettings();
}

/* ---------- overview ---------- */
async function loadOverview() {
  try {
    const d = await api('/api/overview');
    renderOverview(d);
  } catch (e) { /* silent */ }
}
function scanSummary(sc) {
  sc = sc || {};
  const badge = sc.running
    ? '<span class="badge blue">进行中</span>'
    : (!sc.enabled ? '<span class="badge gray">未启用</span>'
      : (sc.last_ok === false ? '<span class="badge red">最近失败</span>' : '<span class="badge green">自动扫描中</span>'));
  const last = sc.running ? '正在扫描…' : (sc.last_time ? fmtTsS(sc.last_time) : '尚未扫描');
  let result = '-';
  if (sc.running) result = sc.running_message || '正在扫描…';
  else if (sc.last_ok === false) result = '❌ ' + (sc.last_message || sc.last_error || '扫描失败');
  else if (sc.last_message) result = '✅ ' + sc.last_message;
  let next = '-';
  if (!sc.enabled) {
    if (!sc.service_enabled) next = '后台服务已暂停';
    else if (!sc.has_credentials) next = '未配置神眸账号';
    else next = '自动轮询已关闭';
  } else if (sc.running) next = '本轮完成后按间隔继续';
  else if (sc.next_time) next = fmtTsS(sc.next_time);
  else next = '即将开始';
  return { badge, last, result, next };
}
function retentionText(r) {
  r = r || {};
  const days = Number(r.days || 0), gb = Number(r.max_gb || 0);
  const a = days > 0 ? days + ' 天' : '';
  const b = gb > 0 ? gb + ' GB' : '';
  return (a && b) ? (a + ' / ' + b) : (a || b || '不限制');
}
function renderOverview(d) {
  const ev = d.counts.event || { count: 0, size: 0 };
  const cr = d.counts.range || { count: 0, size: 0 };
  const freePct = d.disk.total ? Math.round(d.disk.free / d.disk.total * 100) : 0;
  $('statsGrid').innerHTML = `
    <div class="card stat-card"><div class="label">全部录像</div><div class="value">${d.total_recordings}</div><div class="sub">占用 ${fmtBytes(d.total_size)}</div></div>
    <div class="card stat-card"><div class="label">事件片段</div><div class="value">${ev.count}</div><div class="sub">${fmtBytes(ev.size)}</div></div>
    <div class="card stat-card"><div class="label">手动时段</div><div class="value">${cr.count || 0}</div><div class="sub">${fmtBytes(cr.size || 0)}</div></div>
    <div class="card stat-card"><div class="label">磁盘剩余</div><div class="value">${fmtBytes(d.disk.free)}</div><div class="sub">共 ${fmtBytes(d.disk.total)} · 可用 ${freePct}%</div></div>`;

  const badge = $('taskBadge');
  badge.classList.toggle('show', !!d.running_task || d.queued_tasks > 0);

  if (d.running_task) {
    const t = d.running_task;
    $('runningBox').innerHTML = `
      <div class="task-line">
        <div class="top"><strong>${esc(t.title)}</strong><span class="badge blue">${TYPE_NAMES[t.type] || t.type}</span></div>
        <div class="progress"><div style="width:${Math.round((t.progress || 0) * 100)}%"></div></div>
        <div class="muted small" style="margin-top:4px">${esc(t.message || '')}</div>
      </div>`;
    $('taskSummary').textContent = `进行中 1 · 排队 ${d.queued_tasks}`;
  } else {
    $('runningBox').innerHTML = `<div class="muted" style="padding:14px 0">当前没有运行中的任务${d.queued_tasks ? `，排队 ${d.queued_tasks} 个` : ''}</div>`;
    $('taskSummary').textContent = d.queued_tasks ? `排队 ${d.queued_tasks}` : '空闲';
  }
  $('recentTasks').innerHTML = (d.recent_tasks || []).map(t => {
    const st = STATUS_MAP[t.status] || ['?', 'gray'];
    return `<div class="mini-item"><span class="badge ${st[1]}">${st[0]}</span><span class="t" title="${esc(t.title)}">${esc(TYPE_NAMES[t.type] || t.type)} · ${esc(t.title)}</span><span class="muted small">${fmtClock(t.created_at)}</span></div>`;
  }).join('') || '<div class="muted small">暂无任务</div>';

  const sch = d.config;
  const svcOn = d.service_enabled !== false;
  const sc = scanSummary(d.scan_status);
  $('scheduleBox').innerHTML = `
    <div class="k">后台服务</div><div>${svcOn ? '<span class="badge green">运行中</span>' : '<span class="badge orange">已暂停</span> <span class="muted small">可在“设置”中启动</span>'}</div>
    <div class="k">事件自动扫描</div><div>${sc.badge} ${sch.events.enabled ? `<span class="muted small">每 ${sch.events.interval_min} 分钟</span>` : ''}</div>
    <div class="k">最近扫描</div><div>${esc(sc.last)}</div>
    <div class="k">扫描结果</div><div>${esc(sc.result)}</div>
    <div class="k">下次扫描</div><div>${esc(sc.next)}</div>
    <div class="k">自动保留</div><div>${esc(retentionText(sch.retention))}</div>
    <div class="k">上次清理</div><div>${d.last_retention ? esc(fmtTs(d.last_retention.at) + ' · 删除 ' + d.last_retention.count + ' 条') : '暂无'}</div>`;
  $('brandSub').textContent = `设备 ${d.device_sn}`;
  const dev = d.device;
  $('deviceBox').innerHTML = dev
    ? `<span class="badge green">设备信息</span> ${esc(dev.devModel || '')} · ${esc(dev.deviceName || '')} · 固件 ${esc(dev.firmwareVersion || '-')}`
    : (d.account_configured ? '<span class="muted">点击“测试设备连接”获取设备信息</span>' : '<span style="color:#b45309">尚未配置神眸账号：请到“设置 → 账号与设备”填写手机号和密码并保存。</span>');
  renderReconcileBox(d.reconcile);
}
function renderReconcileBox(rc) {
  const box = $('reconcileBox');
  if (!rc || (!rc.missing && !rc.orphans)) { box.classList.add('hidden'); return; }
  box.classList.remove('hidden');
  const parts = [];
  if (rc.missing) parts.push(`<strong>${rc.missing}</strong> 条录像文件丢失`);
  if (rc.orphans) parts.push(`<strong>${rc.orphans}</strong> 个未登记文件（${fmtBytes(rc.orphan_bytes)}）`);
  box.innerHTML = `<span>启动对账发现：${parts.join('，')}</span><div class="spacer"></div>
    ${rc.missing ? '<button class="btn small" onclick="reconcileRemoveMissing()">清理丢失记录</button>' : ''}
    ${rc.orphans ? '<button class="btn small" onclick="reconcileCleanOrphans()">清理未登记文件</button>' : ''}`;
}
async function reconcileRemoveMissing() {
  if (!confirm('确定删除这些文件已丢失的录像记录吗？对应事件窗口会被标记，避免重复下载。')) return;
  try { const r = await api('/api/reconcile/remove-missing', { method: 'POST', body: '{}' }); toast(`已清理 ${r.removed} 条记录`); loadOverview(); loadRecordings(); }
  catch (e) { toast(e.message); }
}
async function reconcileCleanOrphans() {
  if (!confirm('确定删除磁盘上未登记在数据库中的文件吗？请确认这些文件不再需要。')) return;
  try { const r = await api('/api/reconcile/clean-orphans', { method: 'POST', body: '{}' }); toast(`已清理 ${r.removed} 个文件，释放 ${fmtBytes(r.freed)}`); loadOverview(); }
  catch (e) { toast(e.message); }
}
async function scanEvents() {
  try {
    await api('/api/scan', { method: 'POST', body: JSON.stringify({}) });
    toast('已开始扫描事件，可在任务中心查看进度');
    if (state.tab === 'tasks') loadTasks();
    else loadOverview();
  } catch (e) { toast(e.message); }
}
async function testDevice(fromSettings = false) {
  toast('正在连接神眸云端…');
  try {
    const body = {};
    if (fromSettings === true) {
      const u = $('stUser').value.trim();
      const p = $('stPass').value;
      if (!u) return toast('请先填写神眸账号（手机号）', 3500);
      body.account_user = u;
      if (p) body.account_password = p;
      body.device_sn = $('stSn').value.trim();
    }
    const r = await api('/api/test-device', { method: 'POST', body: JSON.stringify(body) });
    if (r.ok) {
      const dev = r.device;
      const tail = fromSettings === true ? '（尚未保存，请点下方“保存设置”）' : '';
      // 后端会在 SN/ProductKey 为空时自动回填，这里同步显示到表单（不重载整个设置页，避免清空未保存的账号密码）
      if (fromSettings === true && dev.deviceName && !$('stSn').value.trim()) $('stSn').value = dev.deviceName;
      if (fromSettings === true && dev.productKey && !$('stPk').value.trim()) $('stPk').value = dev.productKey;
      toast(`连接成功：${dev.devModel || ''} ${dev.deviceName || ''} 固件 ${dev.firmwareVersion || '-'}${tail}`, 4500);
      if (state.tab === 'overview') loadOverview();
    } else {
      toast('连接失败：' + r.error, 5000);
    }
  } catch (e) { toast(e.message, 5000); }
}

/* ---------- library ---------- */
function initLibraryDefaults() {
  if (!$('dateFrom').value && !$('dateTo').value) {
    $('dateFrom').value = todayStr(0);
    $('dateTo').value = todayStr(0);
  }
}
document.querySelectorAll('#kindFilter .seg').forEach(b => b.addEventListener('click', () => {
  document.querySelectorAll('#kindFilter .seg').forEach(x => x.classList.remove('active'));
  b.classList.add('active');
  state.kind = b.dataset.kind;
  loadRecordings(1);
}));
$('dateFrom').addEventListener('change', () => loadRecordings(1));
$('dateTo').addEventListener('change', () => loadRecordings(1));
document.addEventListener('click', e => {
  const drop = $('labelDrop');
  if (drop && !drop.classList.contains('hidden') && !drop.contains(e.target)) {
    $('labelPop').classList.add('hidden');
  }
});
function toggleLabelDrop() {
  const pop = $('labelPop');
  if (pop.classList.contains('hidden')) renderLabelOptions();
  if (pop.classList.contains('hidden')) pop.classList.remove('hidden');
  else pop.classList.add('hidden');
}
function renderLabelOptions() {
  const cur = state.labels;
  $('labelOptions').innerHTML = (state.labelOptions || []).map(l =>
    `<label><input type="checkbox" value="${esc(l)}" ${cur.indexOf(l) >= 0 ? 'checked' : ''}> ${esc(l)}</label>`
  ).join('') || '<div class="muted small">暂无事件类型</div>';
}
function clearLabels() {
  state.labels = [];
  renderLabelOptions();
  updateLabelBtn();
  loadRecordings(1);
}
function applyLabels() {
  const boxes = $('labelOptions').querySelectorAll('input[type=checkbox]');
  state.labels = [];
  for (let i = 0; i < boxes.length; i++) if (boxes[i].checked) state.labels.push(boxes[i].value);
  $('labelPop').classList.add('hidden');
  updateLabelBtn();
  loadRecordings(1);
}
function updateLabelBtn() {
  const show = state.kind !== 'range';
  $('labelDrop').classList.toggle('hidden', !show);
  const n = state.labels.length;
  $('labelBtnText').textContent = n ? '事件类型 (' + n + ')' : '全部事件类型';
  $('labelBtn').classList.toggle('active', n > 0);
}
function setDateRange(mode) {
  if (mode === 'all') { $('dateFrom').value = ''; $('dateTo').value = ''; }
  else {
    const days = mode === 'today' ? 1 : (mode === '7d' ? 7 : 30);
    $('dateFrom').value = todayStr(-(days - 1));
    $('dateTo').value = todayStr(0);
  }
  loadRecordings(1);
}
function libraryParams(maxSize) {
  const p = new URLSearchParams();
  p.set('kind', state.kind);
  p.set('page_size', String(maxSize || state.pageSize));
  if ($('dateFrom').value) p.set('date_from', $('dateFrom').value);
  if ($('dateTo').value) p.set('date_to', $('dateTo').value);
  if (state.kind !== 'range' && state.labels.length) p.set('labels', state.labels.join(','));
  if (state.lockedOnly) p.set('locked', '1');
  return p;
}
function toggleFavFilter() {
  state.lockedOnly = !state.lockedOnly;
  $('favFilterBtn').classList.toggle('active', state.lockedOnly);
  loadRecordings(1);
}
async function loadRecordings(page) {
  const p = page || state.page || 1;
  state.page = p;
  const params = libraryParams();
  params.set('page', String(p));
  let d;
  try { d = await api('/api/recordings?' + params.toString()); } catch (e) { return; }
  state.total = d.total || 0;
  state.labelOptions = d.label_options || [];
  state.recItems = d.items || [];
  state.recIds = state.recItems.map(r => r.id);
  updateLabelBtn();
  if ($('labelPop').classList.contains('hidden')) renderLabelOptions();
  const grid = $('recGrid');
  if (!state.recItems.length) { grid.innerHTML = ''; $('recEmpty').classList.remove('hidden'); }
  else {
    $('recEmpty').classList.add('hidden');
    grid.innerHTML = state.recItems.map(r => {
      const kindBadge = r.kind === 'event' ? '<span class="badge blue">事件片段</span>' : (r.kind === 'full' ? '<span class="badge purple">全天录像</span>' : '<span class="badge orange">手动时段</span>');
      const labels = (r.labels || []).map(l => `<span class="badge gray">${esc(l)}</span>`).join('');
      const partialBadge = r.partial ? '<span class="badge orange">部分</span>' : '';
      const missingBadge = r.missing || !r.existing ? '<span class="badge red">文件丢失</span>' : '';
      const noteLine = r.note ? `<div class="rec-note muted small" title="${esc(r.note)}">备注：${esc(r.note)}</div>` : '';
      const thumb = r.thumb_url ? `<img src="${r.thumb_url}" loading="lazy" alt="">` : `<span>${r.kind === 'event' ? '事件片段' : '录像'}</span>`;
      return `<div class="rec-card">
        <div class="rec-thumb" onclick="openPlayer(${r.id})">${thumb}<div class="play-hint"><span>点击播放</span></div></div>
        <div class="rec-body">
          <div class="rec-title-row">${kindBadge}<div class="rec-title" title="${esc(r.title)}">${esc(recDisplayName(r))}</div></div>
          <div class="rec-meta rec-labels">${labels}${partialBadge}${missingBadge}</div>
          <div class="rec-meta"><span>${fmtDur(r.duration)}</span><span>·</span><span>${fmtBytes(r.size)}</span>${r.width ? `<span>·</span><span>${r.width}×${r.height}</span>` : ''}${r.has_preview ? '<span class="badge green">已转码预览</span>' : ''}</div>
          ${noteLine}
          <div class="rec-actions">
            <button class="btn small primary" onclick="openPlayer(${r.id})">${ICON.play}播放</button>
            <a class="btn small" href="${r.download_url}" download>${ICON.download}下载</a>
            <button class="btn small fav-btn ${r.locked ? 'active' : ''}" data-rid="${r.id}" onclick="toggleLock(${r.id}, this)">${heartIcon(r.locked)}收藏</button>
            <button class="btn small rec-more-btn" onclick="openRecMenu(event, ${r.id})">${ICON.more}更多</button>
          </div>
        </div>
      </div>`;
    }).join('');
  }
  renderPager();
}
function closeRecMenu() {
  const m = $('recMenu');
  if (m) m.classList.add('hidden');
}
function openRecMenu(ev, id) {
  ev.stopPropagation();
  const menu = $('recMenu');
  const openFor = menu.dataset.rid;
  if (openFor === String(id) && !menu.classList.contains('hidden')) { closeRecMenu(); return; }
  const rec = (state.recItems || []).find(x => x.id === id);
  if (!rec) return;
  menu.dataset.rid = String(id);
  menu.innerHTML = `
    <div class="rec-menu-item" onclick="closeRecMenu();shareRecordingById(${id})">${ICON.share}分享</div>
    <div class="rec-menu-item" onclick="closeRecMenu();editNote(${id})">${ICON.note}备注</div>
    <div class="rec-menu-item danger" onclick="closeRecMenu();deleteRecording(${id})">${ICON.trash}删除</div>`;
  menu.classList.remove('hidden');
  const btn = ev.currentTarget;
  const r = btn.getBoundingClientRect();
  const mw = menu.offsetWidth || 130;
  const mh = menu.offsetHeight || 120;
  let left = Math.min(r.right - mw, window.innerWidth - mw - 8);
  if (left < 8) left = 8;
  let top = r.bottom + 4;
  if (top + mh > window.innerHeight - 8) top = Math.max(8, r.top - mh - 4);
  menu.style.left = left + 'px';
  menu.style.top = top + 'px';
}
document.addEventListener('click', e => {
  const menu = $('recMenu');
  if (menu && !menu.classList.contains('hidden') && !menu.contains(e.target)) closeRecMenu();
});
window.addEventListener('scroll', closeRecMenu, true);
function renderPager() {
  const pages = Math.max(1, Math.ceil(state.total / state.pageSize));
  if (state.page > pages) { loadRecordings(pages); return; }
  $('recPager').innerHTML = `
    <span>共 ${state.total} 条 · 第 ${state.page} / ${pages} 页</span>
    <select id="recPageSize" class="input small-sel" onchange="changePageSize(this.value)">
      <option value="20" ${state.pageSize === 20 ? 'selected' : ''}>20 / 页</option>
      <option value="50" ${state.pageSize === 50 ? 'selected' : ''}>50 / 页</option>
      <option value="100" ${state.pageSize === 100 ? 'selected' : ''}>100 / 页</option>
    </select>
    <button class="btn small" onclick="loadRecordings(${state.page - 1})" ${state.page <= 1 ? 'disabled' : ''}>上一页</button>
    <button class="btn small" onclick="loadRecordings(${state.page + 1})" ${state.page >= pages ? 'disabled' : ''}>下一页</button>`;
}
function changePageSize(v) { state.pageSize = Number(v) || 20; loadRecordings(1); }
function recDisplayName(r) {
  if (r.kind === 'full') return (r.date || '') + ' 全天';
  if (!r.start_ts || !r.end_ts) return r.date || r.title || '';
  const st = fmtClock(r.start_ts), en = fmtClock(r.end_ts);
  const sd = new Date(r.start_ts * 1000).getDate();
  const ed = new Date(r.end_ts * 1000).getDate();
  if (sd !== ed) return (r.date || '') + ' ' + st + ' - 次日 ' + en;
  return (r.date || '') + ' ' + st + ' - ' + en;
}

async function deleteRecording(id) {
  if (!confirm('确定删除这条录像吗？文件将从磁盘移除。')) return;
  try { await api('/api/recordings/' + id, { method: 'DELETE' }); toast('已删除'); loadRecordings(); if (state.tab === 'overview') loadOverview(); }
  catch (e) { toast(e.message); }
}
function applyFavButton(btn, on, animate) {
  if (!btn) return;
  btn.classList.toggle('active', !!on);
  btn.innerHTML = heartIcon(!!on) + '收藏';
  if (animate) {
    btn.classList.remove('pop');
    void btn.offsetWidth;
    btn.classList.add('pop');
  }
}
async function toggleLock(id, btn) {
  const rec = state.currentRec && state.currentRec.id === id ? state.currentRec : null;
  const item = (state.recItems || []).find(x => x.id === id) || null;
  const gridBtn = (btn && btn.classList && btn.classList.contains('fav-btn') && btn.closest('.rec-card'))
    ? btn
    : document.querySelector('.fav-btn[data-rid="' + id + '"]');
  const playerBtn = (rec && !$('playerModal').classList.contains('hidden')) ? $('playerLockBtn') : null;
  // 始终读取实时状态（不再使用渲染时写死在 onclick 里的旧值），保证连续点击正常切换
  const cur = rec ? !!rec.locked : (item ? !!item.locked : (gridBtn ? gridBtn.classList.contains('active') : false));
  const next = !cur;
  // 「查看收藏」筛选下取消收藏：该条不再符合筛选条件，界面即时淡出并刷新列表
  const removing = state.lockedOnly && !next && state.tab === 'library';
  const cardEl = gridBtn ? gridBtn.closest('.rec-card') : null;
  // 先立即更新界面并播放动画（乐观更新），失败再回滚
  if (rec) rec.locked = next;
  if (item) item.locked = next;
  applyFavButton(gridBtn, next, true);
  if (playerBtn) applyFavButton(playerBtn, next, true);
  if (removing && cardEl) cardEl.classList.add('rec-card-out');
  try {
    await api('/api/recordings/' + id + '/meta', { method: 'PUT', body: JSON.stringify({ locked: next }) });
    toast(next ? '已收藏，自动保留不会删除' : '已取消收藏');
    if (removing) loadRecordings(state.page);
  } catch (e) {
    if (rec) rec.locked = cur;
    if (item) item.locked = cur;
    applyFavButton(gridBtn, cur, false);
    if (playerBtn) applyFavButton(playerBtn, cur, false);
    if (cardEl) cardEl.classList.remove('rec-card-out');
    toast(e.message);
  }
}
async function editNote(id) {
  const rec = state.currentRec && state.currentRec.id === id ? state.currentRec : null;
  let cur = '';
  if (rec) cur = rec.note || '';
  else {
    try { const d = await api('/api/recordings/' + id); cur = d.note || ''; } catch (e) { toast(e.message); return; }
  }
  const val = prompt('备注（留空清除，最多 500 字）', cur);
  if (val === null) return;
  try {
    await api('/api/recordings/' + id + '/meta', { method: 'PUT', body: JSON.stringify({ note: val.trim() }) });
    if (rec) rec.note = val.trim();
    toast('备注已保存');
    loadRecordings();
  } catch (e) { toast(e.message); }
}
function togglePlayerLock() { if (state.currentRec) toggleLock(state.currentRec.id); }
function editPlayerNote() { if (state.currentRec) editNote(state.currentRec.id); }

/* ---------- read-only share ---------- */
function shareTargetName(rec) {
  if (!rec) return '录像';
  return recDisplayName(rec);
}
function openShareDialog(opts) {
  state.shareDraft = {
    scope: opts.scope,
    bodyBase: opts.bodyBase || { scope: opts.scope },
    targetText: opts.targetText || '录像',
    days: 7,
    needCode: false,
    code: '',
  };
  state.shareResult = null;
  $('shareTargetText').textContent = state.shareDraft.targetText;
  $('shareCreateStep1').classList.remove('hidden');
  $('shareCreateStep2').classList.add('hidden');
  setShareDays(7);
  setShareNeedCode(false);
  $('shareCreateModal').classList.remove('hidden');
}
function closeShareCreate() { $('shareCreateModal').classList.add('hidden'); }
function setShareDays(days) {
  if (!state.shareDraft) return;
  state.shareDraft.days = Number(days) || 0;
  document.querySelectorAll('#shareDaysOpts button').forEach(b => {
    b.classList.toggle('active', Number(b.dataset.days) === state.shareDraft.days);
  });
}
function genShareCode() {
  const chars = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789';
  let s = '';
  for (let i = 0; i < 4; i++) s += chars.charAt(Math.floor(Math.random() * chars.length));
  return s;
}
function setShareNeedCode(need) {
  if (!state.shareDraft) return;
  state.shareDraft.needCode = !!need;
  document.querySelectorAll('#shareCodeOpts button').forEach(b => {
    b.classList.toggle('active', (b.dataset.need === '1') === state.shareDraft.needCode);
  });
  if (state.shareDraft.needCode && !state.shareDraft.code) state.shareDraft.code = genShareCode();
  $('shareCodeText').textContent = state.shareDraft.code || '----';
  $('shareCodeRow').classList.toggle('hidden', !state.shareDraft.needCode);
}
function regenShareCode() {
  if (!state.shareDraft) return;
  state.shareDraft.code = genShareCode();
  $('shareCodeText').textContent = state.shareDraft.code;
}
async function submitShareCreate() {
  const d = state.shareDraft;
  if (!d) return;
  const btn = $('shareCreateBtn');
  btn.disabled = true;
  try {
    const body = Object.assign({}, d.bodyBase, { days: d.days, code: d.needCode ? d.code : '' });
    const r = await api('/api/share/create', { method: 'POST', body: JSON.stringify(body) });
    state.shareResult = { url: r.url, code: r.code || '', days: r.days || 0, permanent: !!r.permanent, targetText: d.targetText };
    $('shareSuccessExp').textContent = (r.permanent || !r.days) ? '永久有效' : (r.days + '天有效');
    let html = `我用神眸录像归档给你分享了「${esc(d.targetText)}」，点击链接或复制整段内容，打开浏览器即可查看。<br>链接：<a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.url)}</a>`;
    if (r.code) html += `<br>查看码：<strong>${esc(r.code)}</strong>`;
    $('shareResultBox').innerHTML = html;
    $('shareCopyBtn').textContent = r.code ? '复制链接及查看码' : '复制链接';
    $('shareCreateStep1').classList.add('hidden');
    $('shareCreateStep2').classList.remove('hidden');
    loadShareStats();
    if (!$('shareModal').classList.contains('hidden')) refreshShareManager();
  } catch (e) {
    if (!e.auth) toast(e.message, 4000);
  } finally {
    btn.disabled = false;
  }
}
function shareResultText(r) {
  if (!r) return '';
  if (!r.code) return r.url;
  return `我用神眸录像归档给你分享了「${r.targetText}」，点击链接或复制整段内容，打开浏览器即可查看。\n链接：${r.url}\n查看码：${r.code}`;
}
function copyText(text, label) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(() => toast((label || '内容') + '已复制'), () => prompt('复制内容：', text));
  } else {
    prompt('复制内容：', text);
  }
}
function copyShareResult() {
  const r = state.shareResult;
  if (!r) return;
  copyText(shareResultText(r), $('shareCopyBtn').textContent);
}
function shareRecording() {
  const rec = state.currentRec;
  if (!rec) return;
  openShareDialog({
    scope: 'recording',
    bodyBase: { scope: 'recording', rid: rec.id },
    targetText: shareTargetName(rec),
  });
}
function shareRecordingById(id) {
  const rec = (state.recItems || []).find(x => x.id === id) || null;
  openShareDialog({
    scope: 'recording',
    bodyBase: { scope: 'recording', rid: id },
    targetText: rec ? shareTargetName(rec) : ('录像 #' + id),
  });
}
function shareCurrentFilter() {
  const parts = [];
  const df = $('dateFrom').value, dt = $('dateTo').value;
  if (df || dt) parts.push((df || '…') + ' 至 ' + (dt || '…'));
  if (state.kind === 'event') parts.push('事件片段');
  else if (state.kind === 'range') parts.push('手动时段');
  if (state.lockedOnly) parts.push('已收藏');
  if (state.kind !== 'range' && state.labels.length) parts.push(state.labels.join('+'));
  const suffix = parts.length ? '（' + parts.join('，') + '）' : '';
  openShareDialog({
    scope: 'library',
    bodyBase: {
      scope: 'library',
      date_from: df || null,
      date_to: dt || null,
      kind: state.kind === 'all' ? null : state.kind,
      labels: state.labels.length ? state.labels.join(',') : null,
      locked: state.lockedOnly ? 1 : null,
    },
    targetText: '筛选结果' + suffix + ' 共 ' + (state.total || 0) + ' 条录像',
  });
}
function isShareActive(it, now) {
  const exp = Number(it.expires_at || 0);
  return !it.revoked && it.active !== false && (exp === 0 || exp > now);
}
async function revokeShares() {
  if (!confirm('确定撤销全部分享链接吗？已发出的只读链接会立即失效。')) return;
  try {
    const r = await api('/api/share/revoke', { method: 'POST', body: '{}' });
    toast(`已撤销全部 ${r.revoked || 0} 条分享链接`);
    loadShareStats();
    if (!$('shareModal').classList.contains('hidden')) refreshShareManager();
  } catch (e) { toast(e.message); }
}
async function deleteAllShares() {
  if (!confirm('确定删除全部分享链接吗？所有分享记录将被清除，已发出的链接立即失效。')) return;
  try {
    const r = await api('/api/share/delete-all', { method: 'POST', body: '{}' });
    toast(`已删除全部 ${r.deleted || 0} 条分享链接`);
    loadShareStats();
    if (!$('shareModal').classList.contains('hidden')) refreshShareManager();
  } catch (e) { toast(e.message); }
}
function shareScopeText(it) {
  const t = it.target || {};
  if (it.scope === 'recording') return '单条录像 #' + (t.rid || '-');
  const bits = [];
  if (t.date_from || t.date_to) bits.push((t.date_from || '…') + ' ~ ' + (t.date_to || '…'));
  if (t.kind) bits.push(t.kind === 'event' ? '仅事件片段' : '仅手动时段');
  if (t.labels) bits.push('类型: ' + t.labels);
  bits.push('最多 ' + ((t.rids || []).length) + ' 条');
  return '筛选分享（' + bits.join('，') + '）';
}
async function openShareManager() {
  $('shareModal').classList.remove('hidden');
  refreshShareManager();
}
function closeShareManager() { $('shareModal').classList.add('hidden'); }
async function refreshShareManager() {
  try {
    const d = await api('/api/share/links');
    const items = d.items || [];
    const now = d.server_time || Math.floor(Date.now() / 1000);
    $('shareModalSub').textContent = `共 ${items.length} 条链接，有效 ${items.filter(x => isShareActive(x, now)).length} 条`;
    const rows = items.map(it => {
      const active = isShareActive(it, now);
      const status = active ? '<span class="badge green">有效</span>'
        : (it.revoked ? '<span class="badge gray">已取消</span>' : '<span class="badge orange">已过期</span>');
      const visitText = `${it.visits || 0} 次<br><span class="muted small">${it.last_visit_at ? fmtTs(it.last_visit_at) : '未访问'}</span>`;
      const permanent = !Number(it.expires_at || 0);
      const daysLeft = permanent ? 0 : Math.max(0, Math.ceil((Number(it.expires_at) - now) / 86400));
      const expText = permanent ? '永久有效' : (fmtTs(it.expires_at) + '<br><span class="muted small">' + (active ? '剩余 ' + daysLeft + ' 天' : '-') + '</span>');
      return `<tr>
        <td>#${it.id}</td>
        <td><div title="${esc(it.url || '')}">${esc(shareScopeText(it))}</div><div class="share-link-url">${esc(it.url || '')}</div>${it.code ? `<div class="muted small">查看码：<strong>${esc(it.code)}</strong></div>` : ''}</td>
        <td>${expText}</td>
        <td>${visitText}</td>
        <td>${status}</td>
        <td class="ops">
          ${it.url ? `<button class="btn small" onclick="copyShareUrl(${it.id})">复制链接</button>` : ''}
          ${it.revoked ? '' : `<button class="btn small danger" onclick="revokeOneShare(${it.id})">取消</button>`}
          <button class="btn small danger" onclick="deleteShareLink(${it.id})">删除</button>
        </td>
      </tr>`;
    }).join('');
    $('shareRows').innerHTML = rows || '<tr><td colspan="6" class="muted" style="text-align:center;padding:24px">暂无分享链接</td></tr>';
    state.shareLinks = items;
  } catch (e) { toast(e.message); }
}
function copyShareUrl(id) {
  const it = (state.shareLinks || []).find(x => x.id === id);
  if (!it || !it.url) return;
  copyText(it.url, '链接');
}
async function revokeOneShare(id) {
  if (!confirm('确定取消这条分享链接吗？对方将立即无法访问。')) return;
  try {
    await api('/api/share/links/' + id, { method: 'PUT', body: JSON.stringify({ revoked: true }) });
    toast('已取消该分享链接');
    refreshShareManager();
    loadShareStats();
  } catch (e) { toast(e.message); }
}
async function deleteShareLink(id) {
  if (!confirm('确定删除这条分享记录吗？对应链接会同步失效。')) return;
  try {
    await api('/api/share/links/' + id, { method: 'DELETE' });
    toast('已删除分享记录');
    refreshShareManager();
    loadShareStats();
  } catch (e) { toast(e.message); }
}

/* ---------- logs ---------- */
function openLogs() { $('logModal').classList.remove('hidden'); refreshLogs(); }
function closeLogs() { $('logModal').classList.add('hidden'); }
async function refreshLogs() {
  try {
    const d = await api('/api/logs?lines=200');
    const lines = d.lines || [];
    $('logText').textContent = lines.length ? lines.join('\n') : '暂无日志';
    const box = $('logText');
    box.scrollTop = box.scrollHeight;
  } catch (e) { $('logText').textContent = '读取日志失败：' + e.message; }
}
function shareQuery() {
  let q = '?share=' + encodeURIComponent(state.shareToken);
  if (state.shareCode) q += '&code=' + encodeURIComponent(state.shareCode);
  return q;
}
function enterShareMode(token) {
  state.shareToken = token;
  state.shareCode = '';
  state.authed = true;
  document.querySelector('.topbar').classList.add('hidden');
  const mainEl = document.querySelector('main.container');
  if (mainEl) mainEl.classList.add('hidden');
  document.querySelectorAll('.page').forEach(p => p.classList.add('hidden'));
  $('page-share').classList.remove('hidden');
  $('logoutBtn').classList.add('hidden');
  initShareAccess();
}
async function initShareAccess() {
  $('shareGate').classList.add('hidden');
  $('shareGrid').classList.add('hidden');
  $('shareEmpty').classList.add('hidden');
  try {
    const meta = await api('/api/share/meta?share=' + encodeURIComponent(state.shareToken));
    if (meta.code_required) {
      $('shareGate').classList.remove('hidden');
      $('shareGateCode').value = '';
      $('shareGateError').classList.add('hidden');
      setTimeout(() => { try { $('shareGateCode').focus(); } catch (e) { } }, 80);
      return;
    }
    loadShare();
  } catch (e) {
    $('shareEmpty').textContent = e.message || '分享链接无效或已过期';
    $('shareEmpty').classList.remove('hidden');
  }
}
async function submitShareCode() {
  const code = $('shareGateCode').value.trim();
  const err = $('shareGateError');
  if (!code) { err.textContent = '请输入查看码'; err.classList.remove('hidden'); return; }
  try {
    await api('/api/share/verify', { method: 'POST', body: JSON.stringify({ share: state.shareToken, code }) });
    state.shareCode = code;
    $('shareGate').classList.add('hidden');
    loadShare();
  } catch (e) {
    err.textContent = e.message || '查看码不正确';
    err.classList.remove('hidden');
  }
}
async function loadShare() {
  try {
    const d = await api('/api/share/data' + shareQuery());
    state.shareItems = d.items || [];
    $('shareSub').textContent = (d.permanent || !d.expires) ? '只读访问 · 永久有效' : ('只读访问 · 有效期至 ' + fmtTs(d.expires));
    const grid = $('shareGrid');
    if (!state.shareItems.length) { grid.innerHTML = ''; grid.classList.add('hidden'); $('shareEmpty').classList.remove('hidden'); return; }
    $('shareEmpty').classList.add('hidden');
    grid.classList.remove('hidden');
    grid.innerHTML = state.shareItems.map(r => {
      const kindBadge = r.kind === 'event' ? '<span class="badge blue">事件片段</span>' : '<span class="badge orange">手动时段</span>';
      const labels = (r.labels || []).map(l => `<span class="badge gray">${esc(l)}</span>`).join('');
      const noteLine = r.note ? `<div class="rec-note muted small" title="${esc(r.note)}">备注：${esc(r.note)}</div>` : '';
      const thumb = r.share_thumb_url ? `<img src="${r.share_thumb_url}" loading="lazy" alt="">` : '<span>录像</span>';
      return `<div class="rec-card">
        <div class="rec-thumb" onclick="openPlayer(${r.id})">${thumb}<div class="play-hint"><span>点击播放</span></div></div>
        <div class="rec-body">
          <div class="rec-title-row">${kindBadge}<div class="rec-title" title="${esc(r.title)}">${esc(recDisplayName(r))}</div></div>
          <div class="rec-meta rec-labels">${labels}</div>
          <div class="rec-meta"><span>${fmtDur(r.duration)}</span><span>·</span><span>${fmtBytes(r.size)}</span></div>
          ${noteLine}
          <div class="rec-actions">
            <button class="btn small primary" onclick="openPlayer(${r.id})">${ICON.play}播放</button>
            <a class="btn small" href="${r.share_download_url}" download>${ICON.download}下载</a>
          </div>
        </div>
      </div>`;
    }).join('');
  } catch (e) {
    $('shareEmpty').textContent = e.message || '分享链接无效或已过期';
    $('shareEmpty').classList.remove('hidden');
  }
}

/* ---------- timeline ---------- */
function setTimelineToday() { $('tlDate').value = todayStr(0); loadTimeline(); }
function shiftTimeline(delta) {
  const cur = $('tlDate').value || todayStr(0);
  const d = new Date(cur + 'T00:00:00');
  d.setDate(d.getDate() + delta);
  const p = n => String(n).padStart(2, '0');
  $('tlDate').value = `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
  loadTimeline();
}
async function loadTimeline() {
  const date = $('tlDate').value || todayStr(0);
  $('tlDate').value = date;
  state.tlDate = date;
  try {
    const [days, data] = await Promise.all([
      api('/api/events/days'),
      api('/api/timeline?date=' + encodeURIComponent(date)),
    ]);
    renderTimelineDays(days.days || [], date);
    renderTimeline(data.items || []);
  } catch (e) { if (!e.auth) toast(e.message); }
}
function renderTimelineDays(days, active) {
  const byDate = {};
  (days || []).forEach(x => { byDate[x.date] = x.count; });
  if (!Object.keys(byDate).length) {
    for (let i = 0; i < 14; i++) byDate[todayStr(-i)] = 0;
  }
  const keys = Object.keys(byDate).sort().reverse().slice(0, 60);
  if (keys.indexOf(active) < 0) keys.unshift(active);
  $('tlDays').innerHTML = keys.map(d => {
    const dt = new Date(d + 'T00:00:00');
    const wd = ['日', '一', '二', '三', '四', '五', '六'][dt.getDay()];
    return `<div class="cal-day ${d === active ? 'active' : ''}" onclick="pickTimelineDate('${d}')">
      <div class="d">${dt.getMonth() + 1}/${dt.getDate()} 周${wd}</div>
      <div class="n">${byDate[d] || 0} 事件</div>
    </div>`;
  }).join('');
}
function pickTimelineDate(d) { $('tlDate').value = d; loadTimeline(); }
function renderTimeline(items) {
  $('tlSummary').textContent = `共 ${items.length} 条`;
  const box = $('tlList');
  if (!items.length) { box.innerHTML = ''; $('tlEmpty').classList.remove('hidden'); return; }
  $('tlEmpty').classList.add('hidden');
  box.innerHTML = items.map(it => {
    const time = it.start_ts ? fmtClock(it.start_ts) : esc(String(it.time || '').slice(11, 19) || '-');
    const dur = it.start_ts && it.end_ts ? fmtDur(it.end_ts - it.start_ts) : '';
    const shot = it.snapshot
      ? `<img class="tl-shot" src="${esc(it.snapshot)}" loading="lazy" alt="">`
      : '<div class="tl-shot-ph">无抓拍</div>';
    const tag = it.type === 'range' ? '<span class="badge orange">手动时段</span>' : `<span class="badge gray">${esc(it.label || '事件')}</span>`;
    return `<div class="timeline-item ${it.type === 'range' ? 'range' : ''}">
      ${shot}
      <div class="tl-info">
        <div class="tl-time">${time} ${tag}</div>
        <div class="tl-desc">${esc(it.title || it.label || '')}${dur ? ' · ' + dur : ''}</div>
      </div>
      ${it.recording_id
        ? `<button class="btn small primary" onclick="openPlayer(${it.recording_id})">播放</button>`
        : `<button class="btn small" onclick="exportTimelineRange(${it.start_ts || 0}, ${it.end_ts || 0})">补导出</button>`}
    </div>`;
  }).join('');
}
async function exportTimelineRange(st, en) {
  if (!st || !en || en <= st) return toast('该事件缺少起止时间，无法补导出');
  const date = state.tlDate || $('tlDate').value || todayStr(0);
  try {
    const r = await api('/api/export/range', {
      method: 'POST',
      body: JSON.stringify({ date: date, start_time: fmtClock(st), end_time: fmtClock(en) }),
    });
    toast('已加入补导出任务 #' + r.task_id);
    switchTab('tasks');
  } catch (e) { toast(e.message, 4000); }
}

/* ---------- player ---------- */
async function openPlayer(id) {
  try {
    let rec;
    if (state.shareToken) {
      rec = (state.shareItems || []).find(x => x.id === id);
      if (!rec) return toast('该录像不在分享范围内');
      state.recIds = state.shareItems.map(x => x.id);
    } else {
      rec = await api('/api/recordings/' + id);
    }
    if (!state.shareToken && (!state.recIds || state.recIds.indexOf(rec.id) < 0)) {
      try {
        const p = libraryParams(500);
        const d = await api('/api/recordings?' + p.toString());
        state.recIds = (d.items || []).map(r => r.id);
      } catch (e) { state.recIds = []; }
    }
    state.currentRec = rec;
    state.usePreview = !!rec.has_preview;
    state.previewTaskId = null;
    $('playerTitle').textContent = rec.title;
    $('playerMeta').textContent = `${rec.date} ${fmtClock(rec.start_ts)}-${fmtClock(rec.end_ts)} · ${fmtDur(rec.duration)} · ${fmtBytes(rec.size)}${rec.width ? ` · ${rec.width}×${rec.height} HEVC` : ''}`;
    $('playerDownload').href = state.shareToken ? rec.share_download_url : rec.download_url;
    $('playerDownload').setAttribute('download', '');
    $('playerNotice').classList.add('hidden');
    $('playerModal').classList.remove('hidden');
    applyPlayerSource(rec, state.usePreview, '');
    applyPlayerSpeed();
    checkAutoFullscreen();
  } catch (e) { if (!e.auth) toast(e.message); }
}
function applyPlayerSource(rec, usePreview, notice) {
  const video = $('playerVideo');
  video.onerror = () => showPlayerNotice(rec.has_preview
    ? '当前视频无法播放，可点“切换”尝试另一个版本。'
    : '当前浏览器可能不支持 HEVC(H.265) 直接播放。可点“生成兼容预览”转 720p H.264 后再播放（需等待转码）。');
  const base = usePreview && rec.has_preview
    ? (state.shareToken ? rec.share_preview_url : rec.preview_url)
    : (state.shareToken ? rec.share_stream_url : rec.stream_url);
  video.src = base + (base.indexOf('?') >= 0 ? '&' : '?') + 't=' + Date.now();
  video.load();
  updatePlayerControls(rec);
  if (notice) showPlayerNotice(notice, true);
}
function updatePlayerControls(rec) {
  const btn = $('playerPreviewBtn');
  const del = $('playerDeletePreviewBtn');
  const toggle = $('playerSourceToggle');
  const share = !!state.shareToken;
  ['playerPreviewBtn', 'playerDeletePreviewBtn', 'playerLockBtn', 'playerNoteBtn', 'playerShareBtn'].forEach(id => {
    $(id).classList.toggle('hidden', share);
  });
  if (share) {
    $('playerLockBtn').classList.add('hidden');
    $('playerNoteBtn').classList.add('hidden');
    $('playerShareBtn').classList.add('hidden');
    if (rec.has_preview) {
      toggle.classList.remove('hidden');
      toggle.disabled = false;
      toggle.textContent = state.usePreview ? '播放原文件' : '播放兼容预览';
    } else toggle.classList.add('hidden');
    const idx = state.recIds.indexOf(rec.id);
    $('playerPrevBtn').disabled = idx <= 0;
    $('playerNextBtn').disabled = idx < 0 || idx >= state.recIds.length - 1;
    btn.textContent = rec.has_preview ? '重新生成兼容预览 (720p H.264)' : '生成兼容预览 (720p H.264)';
    btn.disabled = false;
    return;
  }
  $('playerLockBtn').classList.toggle('active', !!rec.locked);
  $('playerLockBtn').innerHTML = heartIcon(rec.locked) + '收藏';
  btn.textContent = rec.has_preview ? '重新生成兼容预览 (720p H.264)' : '生成兼容预览 (720p H.264)';
  btn.disabled = false;
  del.disabled = !rec.has_preview;
  if (rec.has_preview) del.classList.remove('hidden');
  else del.classList.add('hidden');
  if (rec.has_preview) {
    toggle.classList.remove('hidden');
    toggle.disabled = false;
    toggle.textContent = state.usePreview ? '播放原文件' : '播放兼容预览';
  } else {
    toggle.classList.add('hidden');
  }
  const idx = state.recIds.indexOf(rec.id);
  $('playerPrevBtn').disabled = idx <= 0;
  $('playerNextBtn').disabled = idx < 0 || idx >= state.recIds.length - 1;
}
function togglePlayerSource() {
  const rec = state.currentRec;
  if (!rec || !rec.has_preview) return;
  state.usePreview = !state.usePreview;
  applyPlayerSource(rec, state.usePreview, state.usePreview ? '已切换到兼容预览。' : '已切换到原文件。');
}
function applyPlayerSpeed() {
  const v = parseFloat($('playerSpeed').value) || 1;
  try { $('playerVideo').playbackRate = v; } catch (e) { }
}
function stepPlayer(delta) {
  const idx = state.recIds.indexOf(state.currentRec ? state.currentRec.id : -1);
  const next = idx + delta;
  if (idx < 0 || next < 0 || next >= state.recIds.length) return;
  openPlayer(state.recIds[next]);
}
function checkAutoFullscreen() {
  const modal = $('playerModal');
  if (modal.classList.contains('hidden')) { state._autoFs = false; return; }
  const landscape = window.innerWidth > window.innerHeight && window.innerHeight <= 600;
  if (!landscape) { state._autoFs = false; return; }
  if (state._autoFs) return;
  state._autoFs = true;
  const v = $('playerVideo');
  try {
    if (typeof v.webkitEnterFullscreen === 'function') v.webkitEnterFullscreen();
    else if (typeof v.requestFullscreen === 'function') v.requestFullscreen();
    else if (typeof modal.requestFullscreen === 'function') modal.requestFullscreen();
  } catch (e) { /* 部分浏览器要求用户手势 */ }
}
window.addEventListener('orientationchange', () => setTimeout(checkAutoFullscreen, 250));
window.addEventListener('resize', () => setTimeout(checkAutoFullscreen, 200));
async function deletePreview() {
  const rec = state.currentRec;
  if (!rec) return;
  if (!confirm('确定删除这条录像的兼容预览吗？原录像不受影响，播放将切回原文件。')) return;
  const btn = $('playerDeletePreviewBtn');
  btn.disabled = true;
  try {
    await api('/api/recordings/' + rec.id + '/preview', { method: 'DELETE' });
    rec.has_preview = false;
    rec.preview = '';
    state.usePreview = false;
    applyPlayerSource(rec, false, '已删除兼容预览，当前播放原文件。');
    toast('已删除兼容预览');
    loadRecordings();
  } catch (e) {
    if (!e.auth) toast(e.message);
    btn.disabled = !rec.has_preview;
  }
}
function showPlayerNotice(text, isInfo = false) {
  const n = $('playerNotice');
  n.className = 'notice' + (isInfo ? ' info' : '');
  n.innerHTML = `<span>${esc(text)}</span>`;
  n.classList.remove('hidden');
}
function closePlayer() {
  const v = $('playerVideo');
  v.pause(); v.removeAttribute('src'); v.load();
  $('playerModal').classList.add('hidden');
  state.currentRec = null;
  state._autoFs = false;
}
async function requestPreview() {
  if (!state.currentRec) return;
  await requestPreviewFor(state.currentRec.id, $('playerPreviewBtn'), true);
}
async function requestPreviewFor(id, btn, fromPlayer = false) {
  try {
    if (btn) { btn.disabled = true; btn.textContent = '提交中…'; }
    const body = fromPlayer ? JSON.stringify({ regenerate: true }) : '{}';
    const r = await api(`/api/recordings/${id}/preview`, { method: 'POST', body });
    if (r.ready) {
      if (fromPlayer && state.currentRec && state.currentRec.id === id) {
        state.currentRec.has_preview = true;
        state.usePreview = true;
        applyPlayerSource(state.currentRec, true, '已切换到兼容预览。');
      }
      toast('预览已就绪');
      if (!fromPlayer) loadRecordings();
      return;
    }
    if (!fromPlayer) { toast('已加入转码任务 #' + r.task_id); loadTasks(); return; }
    showPlayerNotice('正在转码兼容预览（720p H.264），完成后自动播放…', true);
    const tid = r.task_id;
    const timer = setInterval(async () => {
      try {
        const t = await api('/api/tasks/' + tid);
        if (t.status === 'done') {
          clearInterval(timer);
          if (state.currentRec && state.currentRec.id === id) {
            state.currentRec.has_preview = true;
            state.usePreview = true;
            applyPlayerSource(state.currentRec, true, '兼容预览已生成并切换播放。');
          }
          loadRecordings();
        } else if (t.status === 'failed' || t.status === 'cancelled') {
          clearInterval(timer);
          showPlayerNotice('转码失败：' + (t.message || ''), false);
          if (btn) btn.disabled = false;
        } else {
          showPlayerNotice(`转码中：${t.message || t.status}（任务 #${tid}）`, true);
        }
      } catch (e) { /* ignore */ }
    }, 2000);
  } catch (e) {
    if (!e.auth) toast(e.message);
    if (btn) btn.disabled = false;
    if (state.currentRec) updatePlayerControls(state.currentRec);
    else if (btn) btn.textContent = '生成兼容预览 (720p H.264)';
  }
}

/* ---------- export ---------- */
function initExportDefaults() {
  if (!$('exDate').value) $('exDate').value = todayStr(0);
}
function setExportPreset(a, b) { $('exStart').value = a; $('exEnd').value = b; }
async function submitRangeExport() {
  const date = $('exDate').value;
  let start = $('exStart').value;
  let end = $('exEnd').value;
  if (!date) return toast('请选择日期');
  if (!start || !end) return toast('请选择开始和结束时间');
  const isMidnight = (t) => t === '00:00' || t === '00:00:00';
  if (isMidnight(end) && !isMidnight(start)) end = '24:00:00';
  try {
    const r = await api('/api/export/range', { method: 'POST', body: JSON.stringify({ date, start_time: start, end_time: end }) });
    toast(`已加入导出任务 #${r.task_id}`);
    switchTab('tasks');
  } catch (e) { toast(e.message, 4000); }
}

/* ---------- tasks ---------- */
['tfType', 'tfStatus', 'tfRange'].forEach(id => $(id).addEventListener('change', () => loadTasks(1)));
$('tfQ').addEventListener('input', () => {
  clearTimeout(state._tfT);
  state._tfT = setTimeout(() => loadTasks(1), 350);
});

async function loadTasks(page) {
  const p = page || state.taskPage || 1;
  state.taskPage = p;
  const params = new URLSearchParams();
  params.set('limit', String(state.taskPageSize));
  params.set('offset', String((p - 1) * state.taskPageSize));
  params.set('type', $('tfType').value);
  params.set('status', $('tfStatus').value);
  params.set('range', $('tfRange').value);
  const q = $('tfQ').value.trim();
  if (q) params.set('q', q);
  try {
    const d = await api('/api/tasks?' + params.toString());
    state.tasks = d.items || [];
    state.taskTotal = d.total || 0;
    renderTasks();
    renderTaskPager();
  } catch (e) { /* ignore */ }
  loadScanStatus();
}
function renderTaskPager() {
  const pages = Math.max(1, Math.ceil(state.taskTotal / state.taskPageSize));
  if (state.taskPage > pages) { loadTasks(pages); return; }
  $('taskPager').innerHTML = `
    <span>共 ${state.taskTotal} 条 · 第 ${state.taskPage} / ${pages} 页</span>
    <select id="taskPageSize" class="input small-sel" onchange="changeTaskPageSize(this.value)">
      <option value="20" ${state.taskPageSize === 20 ? 'selected' : ''}>20 / 页</option>
      <option value="50" ${state.taskPageSize === 50 ? 'selected' : ''}>50 / 页</option>
      <option value="100" ${state.taskPageSize === 100 ? 'selected' : ''}>100 / 页</option>
    </select>
    <button class="btn small" onclick="loadTasks(${state.taskPage - 1})" ${state.taskPage <= 1 ? 'disabled' : ''}>上一页</button>
    <button class="btn small" onclick="loadTasks(${state.taskPage + 1})" ${state.taskPage >= pages ? 'disabled' : ''}>下一页</button>`;
}
function changeTaskPageSize(v) { state.taskPageSize = Number(v) || 20; loadTasks(1); }
async function loadScanStatus() {
  try {
    const sc = await api('/api/scan/status');
    renderScanCard(sc);
  } catch (e) { /* ignore */ }
}
function renderScanCard(sc) {
  const s = scanSummary(sc);
  const badge = $('scanBadge');
  badge.textContent = sc.running ? '扫描中' : (!sc.enabled ? '未启用' : (sc.last_ok === false ? '最近失败' : '自动扫描中'));
  badge.className = 'badge ' + (sc.running ? 'blue' : (!sc.enabled ? 'gray' : (sc.last_ok === false ? 'red' : 'green')));
  $('scanLast').textContent = s.last;
  $('scanResult').textContent = s.result;
  $('scanNext').textContent = s.next;
}
function taskOps(t) {
  if (t.status === 'running' || t.status === 'queued') {
    return `<button class="btn small danger" onclick="cancelTask(${t.id})">取消</button>`;
  }
  if (t.status === 'failed') {
    if (t.result && t.result.auto_retried) {
      return `<span class="muted small" title="已自动重新排队">已自动重试${t.result.retry_task_id ? ' #' + t.result.retry_task_id : ''}</span>`;
    }
    return `<button class="btn small" onclick="retryTask(${t.id})">重试</button>`;
  }
  const rid = t.result && (t.result.recording_id || (t.result.recording_id === 0 ? 0 : null));
  if (t.status === 'done' && rid) {
    return `<button class="btn small primary" onclick="openPlayer(${rid})">播放</button>`;
  }
  return '';
}
function renderTasks() {
  const rows = state.tasks.map(t => {
    const st = STATUS_MAP[t.status] || [t.status, 'gray'];
    const pct = Math.round((t.progress || 0) * 100);
    return `<tr>
      <td>#${t.id}</td>
      <td>${esc(TYPE_NAMES[t.type] || t.type)}</td>
      <td>${esc(t.title)}</td>
      <td><span class="badge ${st[1]}">${st[0]}</span></td>
      <td><div class="progress-cell"><div class="progress" style="flex:1"><div style="width:${pct}%"></div></div><span class="small muted">${pct}%</span></div></td>
      <td class="msg">${esc(t.message || '')}</td>
      <td class="small muted">${fmtTs(t.created_at)}</td>
      <td class="ops">${taskOps(t)}</td>
    </tr>`;
  }).join('');
  $('taskRows').innerHTML = rows || '<tr><td colspan="8" class="muted" style="text-align:center;padding:30px">暂无符合条件的任务</td></tr>';
  const active = state.tasks.some(t => t.status === 'running' || t.status === 'queued');
  $('taskBadge').classList.toggle('show', active);
}
async function cancelTask(id) {
  try { const r = await api(`/api/tasks/${id}/cancel`, { method: 'POST', body: '{}' }); toast(r.ok ? '已发送取消请求' : (r.message || '无法取消')); loadTasks(); }
  catch (e) { toast(e.message); }
}
async function retryTask(id) {
  try { const r = await api(`/api/tasks/${id}/retry`, { method: 'POST', body: '{}' }); toast('已重新加入任务 #' + r.task_id); loadTasks(); }
  catch (e) { toast(e.message); }
}
async function clearFinished() {
  try { await api('/api/tasks/clear-finished', { method: 'POST', body: '{}' }); toast('已清理'); loadTasks(); }
  catch (e) { toast(e.message); }
}

/* ---------- settings ---------- */
function describeToken(k) {
  k = (k || '').trim();
  if (!k) return '在 pushplus.plus 微信扫码登录，复制“一对一推送”中的 Token 填到这里。';
  return `已填写 PushPlus Token（${k.length} 位）`;
}
$('stPushToken').addEventListener('input', e => { $('pushTokenHint').textContent = describeToken(e.target.value); });

async function loadSettings() {
  try {
    const c = await api('/api/config');
    $('stUser').value = (c.account && c.account.user) || '';
    $('stPass').value = '';
    $('stPass').placeholder = (c.account && c.account.has_password) ? '已设置，留空表示不修改' : '请输入密码';
    $('stSn').value = c.device_sn || '';
    $('stPk').value = c.product_key || '';
    $('stEvEnabled').checked = !!c.events.enabled;
    $('stEvInterval').value = c.events.interval_min;
    $('stEvDays').value = c.events.lookback_days;
    $('stPadB').value = c.events.pad_before;
    $('stPadA').value = c.events.pad_after;
    $('stMergeGap').value = c.events.merge_gap;
    $('stAutoPreview').checked = !!(c.preview && c.preview.auto_event);
    $('stAutoRetry').value = (c.retry && c.retry.max_auto) || 0;
    $('stKeepDays').value = (c.retention && c.retention.days) || 0;
    $('stKeepGB').value = (c.retention && c.retention.max_gb) || 0;
    const push = c.push || {};
    $('stPushToken').value = '';
    $('stPushToken').placeholder = push.has_token ? `已设置（${push.provider || 'PushPlus'}），留空表示不修改` : '请输入 PushPlus Token';
    $('stPushChannel').value = push.channel === 'app' ? 'app' : 'wechat';
    $('pushTokenHint').textContent = push.has_token
      ? `当前已配置：${push.provider || 'PushPlus'}（留空保持，输入新 Token 可更换）`
      : describeToken('');
    $('stBaseUrl').value = push.base_url || location.origin;
    $('stPushRec').checked = push.notify_recording !== false;
    $('stPushFail').checked = push.notify_failure !== false;
    $('stPushDisk').checked = push.notify_disk_warning !== false;
    state.serviceEnabled = !c.service || c.service.enabled !== false;
    renderServiceCard();
    state.authEnabled = !!(c.auth && c.auth.enabled);
    $('stAuthStatus').textContent = state.authEnabled
      ? '当前状态：已启用平台访问密码（打开平台需先输入密码）。'
      : '当前状态：未设置密码，任何能访问该地址的人都可以打开平台。建议设置访问密码。';
    $('stAuthCurRow').classList.toggle('hidden', !state.authEnabled);
    $('authBtn').textContent = state.authEnabled ? '修改密码' : '设置密码';
    $('stAuthCur').value = '';
    $('stAuthNew').value = '';
    $('stAuthConfirm').value = '';
    $('envNote').textContent = '账号密码仅保存在服务端的配置文件中（密码以 MD5 存储），无需再改 .env。';
    $('verService').innerHTML = `<span class="badge blue">v${esc(c.version || '-')}</span>`;
    const up = c.started_at ? Math.max(0, Math.floor(Date.now() / 1000 - c.started_at)) : 0;
    $('verUptime').textContent = c.started_at ? fmtUptime(up) : '-';
    $('verDataDir').textContent = c.data_dir || '-';
    loadShareStats();
  } catch (e) { if (!e.auth) toast(e.message); }
}
async function loadShareStats() {
  try {
    const d = await api('/api/share/links');
    const items = d.items || [];
    const now = Math.floor(Date.now() / 1000);
    const active = items.filter(x => isShareActive(x, now));
    const visits = items.reduce((s, x) => s + (Number(x.visits) || 0), 0);
    const last = items.reduce((m, x) => Math.max(m, Number(x.last_visit_at) || 0), 0);
    $('shareStatActive').textContent = active.length + ' 条';
    $('shareStatVisits').textContent = visits + ' 次';
    $('shareStatLast').textContent = last ? fmtTs(last) : '暂无访问';
  } catch (e) { /* ignore */ }
}
function renderServiceCard() {
  const on = state.serviceEnabled !== false;
  const st = $('svcStatus');
  st.textContent = on ? '运行中' : '已暂停';
  st.className = 'badge ' + (on ? 'green' : 'orange');
  $('svcDesc').textContent = on
    ? '正在按设置自动轮询事件并维护自动保留策略。暂停后不再发起自动任务，手动导出和已有的录像不受影响。'
    : '后台自动任务已暂停：不会自动扫描事件，也不会执行自动清理。手动导出、录像库播放仍可正常使用。';
  $('svcBtn').textContent = on ? '暂停后台服务' : '启动后台服务';
  $('svcBtn').className = 'btn ' + (on ? 'danger' : 'primary');
}
async function toggleService() {
  const next = !(state.serviceEnabled !== false);
  try {
    await api('/api/service/state', { method: 'POST', body: JSON.stringify({ enabled: next }) });
    state.serviceEnabled = next;
    renderServiceCard();
    toast(next ? '后台服务已启动' : '后台服务已暂停');
  } catch (e) { toast(e.message, 4000); }
}
async function saveAccount() {
  const user = $('stUser').value.trim();
  if (!user) return toast('请先填写神眸账号（手机号）', 3500);
  const body = {
    device_sn: $('stSn').value.trim(),
    product_key: $('stPk').value.trim(),
    account_user: user,
  };
  const pw = $('stPass').value;
  if (pw) body.account_password = pw;
  try {
    await api('/api/config', { method: 'PUT', body: JSON.stringify(body) });
    toast('账号与设备已保存');
    if (pw) $('stPass').value = '';
    loadSettings();
  } catch (e) { if (!e.auth) toast(e.message, 4000); }
}
async function saveEvents() {
  const body = {
    events: {
      enabled: $('stEvEnabled').checked,
      interval_min: Number($('stEvInterval').value || 5),
      lookback_days: Number($('stEvDays').value || 2),
      pad_before: Number($('stPadB').value || 0),
      pad_after: Number($('stPadA').value || 0),
      merge_gap: Number($('stMergeGap').value || 0),
    },
    preview: { auto_event: $('stAutoPreview').checked },
    retry: { max_auto: Number($('stAutoRetry').value || 0) },
  };
  try {
    await api('/api/config', { method: 'PUT', body: JSON.stringify(body) });
    toast('事件自动导出设置已保存');
    loadSettings();
  } catch (e) { if (!e.auth) toast(e.message, 4000); }
}
async function saveStorage() {
  const body = {
    retention: {
      days: Number($('stKeepDays').value || 0),
      max_gb: Number($('stKeepGB').value || 0),
    },
  };
  try {
    await api('/api/config', { method: 'PUT', body: JSON.stringify(body) });
    toast('自动清理设置已保存');
    loadSettings();
  } catch (e) { if (!e.auth) toast(e.message, 4000); }
}
async function savePush() {
  const body = {
    push: {
      token: $('stPushToken').value.trim(),
      channel: $('stPushChannel').value,
      base_url: $('stBaseUrl').value.trim(),
      notify_recording: $('stPushRec').checked,
      notify_failure: $('stPushFail').checked,
      notify_disk_warning: $('stPushDisk').checked,
    },
  };
  try {
    const r = await api('/api/config', { method: 'PUT', body: JSON.stringify(body) });
    let msg = '推送设置已保存';
    if (r && r.push_test) {
      msg += r.push_test.ok ? '；测试推送已发送，请查看 PushPlus 消息' : ('；测试推送失败：' + r.push_test.message);
    }
    toast(msg, (r && r.push_test && !r.push_test.ok) ? 7000 : 4200);
    loadSettings();
  } catch (e) { if (!e.auth) toast(e.message, 4000); }
}
async function sendTestPush() {
  try {
    const r = await api('/api/push/test', { method: 'POST', body: '{}' });
    toast(r.ok ? '测试推送已发送，请查看 PushPlus 消息' : ('测试推送失败：' + r.message), r.ok ? 3500 : 6500);
  } catch (e) { if (!e.auth) toast(e.message, 5000); }
}
async function changePassword() {
  const cur = $('stAuthCur').value;
  const np = $('stAuthNew').value.trim();
  const cf = $('stAuthConfirm').value.trim();
  if (np.length < 4) return toast('新密码至少 4 位', 3500);
  if (np !== cf) return toast('两次输入的新密码不一致', 3500);
  try {
    await api('/api/auth/password', { method: 'POST', body: JSON.stringify({ current_password: cur, new_password: np }) });
    toast('平台访问密码已更新，其他设备需重新登录', 4200);
    $('logoutBtn').classList.remove('hidden');
    loadSettings();
  } catch (e) { if (!e.auth) toast(e.message, 4000); }
}

/* ---------- polling ---------- */
setInterval(() => {
  if (state.shareToken || document.hidden || !state.authed) return;
  if (state.tab === 'overview') loadOverview();
  else if (state.tab === 'tasks') loadTasks();
}, 3000);
setInterval(() => {
  if (state.shareToken || document.hidden || !state.authed) return;
  if (state.tab === 'timeline') loadTimeline();
}, 30000);
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') { closePlayer(); closeShareCreate(); closeShareManager(); }
});

/* init */
(async function init() {
  const m = location.pathname.match(/^\/share\/([^/]+)$/);
  if (m) { enterShareMode(decodeURIComponent(m[1])); return; }
  initLibraryDefaults();
  initExportDefaults();
  if ('serviceWorker' in navigator) {
    try { navigator.serviceWorker.register('/sw.js').catch(() => { }); } catch (e) { }
  }
  const ok = await checkAuth();
  if (!ok) return;
  const initialTab = (location.hash || '').replace('#', '');
  if (['overview', 'library', 'timeline', 'tasks', 'settings'].includes(initialTab)) switchTab(initialTab);
  else loadOverview();
})();
