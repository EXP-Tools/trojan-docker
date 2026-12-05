'use strict';

const byId = id => document.getElementById(id);
const siteNames = ['Google', 'GitHub', 'ChatGPT', 'Claude', 'Instagram', 'YouTube', 'Netflix'];
const formatTime = timestamp => new Date(timestamp * 1000).toLocaleString('zh-CN', { hour12: false });
const certSources = { letsencrypt: "Let's Encrypt", manual: '手动导入', bootstrap: '临时自签' };
const buttons = [...document.querySelectorAll('[data-control]')];
let csrf = '';
let state = null;
let pollTimer;
let messageTimer;

async function api(path, method = 'GET', data = null) {
  const options = { method };
  if (method === 'POST') {
    options.headers = { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf };
    options.body = JSON.stringify(data ?? {});
  }
  const response = await fetch('/api/' + path, options);
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && path !== 'login') showLogin();
    throw new Error(payload.error || `请求失败（HTTP ${response.status}）`);
  }
  return payload;
}

function showLogin() {
  csrf = '';
  clearTimeout(pollTimer);
  byId('dashboard').hidden = true;
  byId('bar-actions').hidden = true;
  byId('login').hidden = false;
}

function showDashboard(token) {
  csrf = token;
  byId('login').hidden = true;
  byId('dashboard').hidden = false;
  byId('bar-actions').hidden = false;
  poll();
}

function announce(message) {
  byId('feedback').textContent = message;
  byId('feedback').hidden = false;
  clearTimeout(messageTimer);
  messageTimer = setTimeout(() => { byId('feedback').hidden = true; }, 5000);
}

function size(bytes) {
  const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB'];
  let i = 0;
  while (bytes >= 1024 && i < units.length - 1) {
    bytes /= 1024;
    i++;
  }
  return `${i ? bytes.toFixed(1) : bytes} ${units[i]}`;
}

function node(tag, value = '', className = '') {
  const element = document.createElement(tag);
  element.textContent = value;
  element.className = className;
  return element;
}

function action(label, handler, className = '') {
  const button = node('button', label, className);
  button.type = 'button';
  button.addEventListener('click', handler);
  return button;
}

function renderConnections() {
  const rows = state.sessions.map(session => {
    const row = node('tr');
    const controls = node('td');
    controls.append(
      action('断开', () => perform(`connections/${session.id}/disconnect`, null, '已请求断开此会话')),
      action('封禁', () => block(session.ip), 'danger'),
    );
    row.append(node('td', session.ip, 'mono'), node('td', formatTime(session.at)),
      node('td', size(session.down), 'mono'), node('td', size(session.up), 'mono'), controls);
    return row;
  });
  if (!rows.length) {
    const row = node('tr');
    const cell = node('td', '暂无连接', 'sub');
    cell.colSpan = 5;
    row.append(cell);
    rows.push(row);
  }
  // Avoid replacing a focused button while someone is using the table with a keyboard.
  if (!byId('sessions').contains(document.activeElement)) byId('sessions').replaceChildren(...rows);
  const rules = state.blocked.map(network => {
    const entry = node('li');
    entry.append(node('span', network, 'mono'),
      action('解除', () => perform('connections/unblock', { network }, '封禁已解除')));
    return entry;
  });
  if (!byId('blocked').contains(document.activeElement)) byId('blocked').replaceChildren(...rules);
}

function renderChart() {
  if (!state || byId('dashboard').hidden) return;
  const canvas = byId('chart');
  const context = canvas.getContext('2d');
  const { width, height } = canvas.getBoundingClientRect();
  const scale = window.devicePixelRatio || 1;
  canvas.width = width * scale;
  canvas.height = height * scale;
  context.scale(scale, scale);
  const max = Math.max(1, ...state.history.map(point => Math.max(point.up, point.down)));
  const css = getComputedStyle(canvas);
  context.lineWidth = 1;
  context.strokeStyle = css.getPropertyValue('--line');
  for (const ratio of [0.1, 0.5, 0.9]) {
    context.beginPath();
    context.moveTo(0, height * ratio);
    context.lineTo(width, height * ratio);
    context.stroke();
  }
  for (const [direction, color] of [['down', '--accent'], ['up', '--signal']]) {
    context.beginPath();
    context.strokeStyle = css.getPropertyValue(color);
    context.lineWidth = 1.75;
    state.history.forEach((point, index) => {
      const x = index / (state.history.length - 1) * width;
      const y = height * (0.9 - 0.8 * point[direction] / max);
      if (index === 0) context.moveTo(x, y);
      else context.lineTo(x, y);
    });
    context.stroke();
  }
}

function render() {
  byId('domain').textContent = state.domain;
  byId('proxy-status').textContent = state.online ? '正在运行' : state.desired ? '等待代理恢复' : '已停止';
  byId('proxy-dot').className = 'status-dot ' + (state.online ? 'online' : 'offline');
  if (!buttons.some(button => button.dataset.busy)) {
    buttons.find(button => button.dataset.control === 'start').disabled = state.online;
    buttons.find(button => button.dataset.control === 'stop').disabled = !state.desired;
  }
  byId('traffic-down').textContent = size(state.traffic.down);
  byId('traffic-up').textContent = size(state.traffic.up);
  byId('session-count').textContent = state.sessions.length;
  byId('connection-summary').textContent = `${state.sessions.length} 个活动 TCP 会话`;
  byId('stats-since').textContent = `统计自 ${formatTime(state.since)}，含 TLS 开销和回落流量。`;
  const cert = state.certificate;
  byId('cert-source').textContent = certSources[cert.source];
  const days = Math.ceil((cert.expires * 1000 - Date.now()) / 86400000);
  byId('cert-days').textContent = days > 0 ? `剩余 ${days} 天` : '已到期';
  byId('cert-expiry').textContent = `到期时间 ${formatTime(cert.expires)}`;
  byId('refresh-cert').disabled = cert.running;
  byId('cert-result').textContent = cert.running ? '正在检查证书…' : cert.result?.message ||
    (cert.source === 'bootstrap' ? '当前使用临时证书，请配置公开签发或导入证书。' : '');
  byId('cert-result').classList.toggle('bad', !cert.running && cert.result?.ok === false);
  renderConnections();
  renderChart();
  renderProbes(state.probes);
  byId('probe').disabled = !state.online || state.probes.running;
}

async function poll() {
  clearTimeout(pollTimer);
  if (!csrf) return;
  try {
    state = await api('status');
    render();
  } catch (error) {
    if (csrf) announce(error.message);
  } finally {
    if (csrf) pollTimer = setTimeout(poll, 4000);
  }
}

async function perform(path, data, success) {
  try {
    await api(path, 'POST', data);
    announce(success);
    await poll();
    return true;
  } catch (error) {
    announce(error.message);
    return false;
  }
}

async function block(network) {
  if (!window.confirm(`封禁 ${network} 并断开匹配的连接？`)) return false;
  return perform('connections/block', { network }, '来源已封禁');
}

function renderProbes({ results = [], running = false, error = '' } = {}) {
  byId('probe-error').textContent = error || '';
  byId('probes').replaceChildren(...siteNames.map(name => {
    const result = results.find(entry => entry.name === name);
    const entry = node('li', name);
    const label = !result ? (running ? '测试中…' : '待测试') : result.code === 0 ? '连接失败' :
      `${result.ok ? '可访问' : '站点返回错误'} · HTTP ${result.code} · ${result.ms} ms`;
    entry.append(node('span', label, !result ? 'sub' : result.ok ? 'good' : 'bad'));
    return entry;
  }));
}

byId('login-form').addEventListener('submit', async event => {
  event.preventDefault();
  const submit = event.target.querySelector('button');
  submit.disabled = true;
  byId('login-error').textContent = '';
  try {
    const data = Object.fromEntries(new FormData(event.target));
    const result = await api('login', 'POST', data);
    event.target.reset();
    showDashboard(result.csrf);
  } catch (error) {
    byId('login-error').textContent = error.message;
  } finally {
    submit.disabled = false;
  }
});
byId('logout').addEventListener('click', async () => {
  try {
    await api('logout', 'POST');
    state = null;
    renderProbes();
    showLogin();
  } catch (error) { announce(error.message); }
});
for (const button of buttons) {
  button.addEventListener('click', async () => {
    const command = button.dataset.control;
    if (command !== 'start' && !window.confirm('这会断开当前代理会话。继续？')) return;
    button.dataset.busy = 'true';
    for (const control of buttons) control.disabled = true;
    await perform('proxy/' + command, null, '代理操作已完成');
    delete button.dataset.busy;
    for (const control of buttons) control.disabled = false;
    if (state) render();
  });
}
byId('refresh-cert').addEventListener('click', () => perform('certificates/refresh', null, '已请求刷新证书'));
byId('clear').addEventListener('click', () => {
  if (window.confirm('清空累计流量和最近 60 分钟的统计？')) perform('traffic/clear', null, '流量统计已清空');
});
byId('block-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (await block(byId('network').value.trim())) event.target.reset();
});
byId('probe').addEventListener('click', async event => {
  const button = event.currentTarget;
  button.disabled = true;
  if (!await perform('probes', null, '已开始连通性测试')) button.disabled = false;
});
window.addEventListener('resize', renderChart);
renderProbes();
api('session').then(result => showDashboard(result.csrf)).catch(showLogin);
