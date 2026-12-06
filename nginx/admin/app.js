'use strict';

const byId = id => document.getElementById(id);
const siteNames = ['Google', 'GitHub', 'ChatGPT', 'Claude', 'Instagram', 'YouTube', 'Netflix'];
const formatTime = timestamp => new Date(timestamp * 1000).toLocaleString('zh-CN', { hour12: false });
const regionNames = typeof Intl.DisplayNames === 'function' ? new Intl.DisplayNames(['zh-CN'], { type: 'region' }) : null;
const certSources = { letsencrypt: "Let's Encrypt", manual: '手动导入', bootstrap: '临时自签' };
const buttons = [...document.querySelectorAll('[data-control]')];
const familyButtons = [...document.querySelectorAll('[data-family]')];
const menu = [...document.querySelectorAll('[data-section]')];
const views = [...document.querySelectorAll('[data-view]')];
const clientForm = byId('client-form');
const addressSelect = byId('client-address');
const userSelect = byId('client-user');
const createClient = clientForm.querySelector('button');
const sponsorButtons = [...document.querySelectorAll('[data-sponsor]')];
const billingForm = byId('billing-form');
const billingKey = byId('billing-key');
const billingProvider = byId('billing-provider');
const billingTopup = byId('billing-topup');
const billingMoney = new Intl.NumberFormat('zh-CN', { style: 'currency', currency: 'USD' });
let csrf = '';
let state = null;
let pollTimer;
let messageTimer;
let probePending = false;
let historyPage = 1;
let historyPending = false;
let usersReady = false;
let usersPending = false;
let clientPending = false;
let billingPending = false;
let billingConfigured = false;
let billingTimer;

async function api(path, method = 'GET', data = null) {
  const options = { method };
  if (method === 'POST') {
    options.headers = { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf };
    options.body = JSON.stringify(data ?? {});
  }
  const response = await fetch('../api/' + path, options);
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401) showLogin();
    throw new Error(payload.error || `请求失败（HTTP ${response.status}）`);
  }
  return payload;
}

function showLogin() {
  csrf = '';
  clearTimeout(pollTimer);
  clearTimeout(billingTimer);
  billingKey.value = '';
  window.location.replace('../');
}

function showDashboard(token) {
  csrf = token;
  byId('dashboard').hidden = false;
  openSection();
  poll();
}

function openSection() {
  const requested = window.location.hash.slice(1);
  const section = menu.some(link => link.dataset.section === requested) ? requested : 'overview';
  for (const view of views) view.hidden = view.dataset.view !== section;
  for (const link of menu) {
    if (link.dataset.section === section) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  renderChart();
  if (section === 'connections') refreshHistory();
  if (section === 'clients') refreshUsers();
  clearTimeout(billingTimer);
  if (section === 'billing') loadBilling();
  else billingKey.value = '';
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

function emptyRow(message, columns) {
  const row = node('tr');
  const cell = node('td', message, 'sub');
  cell.colSpan = columns;
  row.append(cell);
  return row;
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
  if (!rows.length) rows.push(emptyRow('暂无活动会话', 5));
  // Avoid replacing a focused button while someone is using the table with a keyboard.
  if (!byId('sessions').contains(document.activeElement)) byId('sessions').replaceChildren(...rows);
  const rules = state.blocked.map(network => {
    const row = node('tr');
    const controls = node('td');
    const button = action('解封', async () => {
      if (await perform('connections/unblock', { network }, '封禁已解除')) {
        if (document.activeElement === button) byId('network').focus();
        renderConnections();
      }
    });
    button.setAttribute('aria-label', `解封 ${network}`);
    controls.append(button);
    row.append(node('td', network, 'mono'), controls);
    return row;
  });
  if (!rules.length) rules.push(emptyRow('暂无封禁 IP', 2));
  if (!byId('blocked').contains(document.activeElement)) byId('blocked').replaceChildren(...rules);
}

async function refreshHistory(page = historyPage) {
  if (historyPending || !csrf) return;
  historyPending = true;
  try {
    const data = await api(`connections/history?page=${page}`);
    historyPage = data.page;
    byId('history-total').textContent = `${data.total} 条记录`;
    const rows = data.items.map(({ ip, account, at, count, location, city, blocked }) => {
      const row = node('tr');
      const region = /^[A-Z]{2}$/.test(location) ? regionNames?.of(location) || location : location;
      const place = [region, city].filter(Boolean).join(' · ');
      const controls = node('td');
      if (blocked) {
        controls.append(node('span', '已封禁', 'sub'));
      } else {
        const button = action('封禁', async () => {
          button.disabled = true;
          if (await block(ip)) {
            controls.replaceChildren(node('span', '已封禁', 'sub'));
            refreshHistory();
          } else {
            button.disabled = false;
          }
        }, 'danger');
        button.setAttribute('aria-label', `封禁 ${ip}`);
        controls.append(button);
      }
      row.append(node('td', ip, 'mono'), node('td', account || '未记录'), node('td', formatTime(at)),
        node('td', count.toLocaleString('zh-CN'), 'mono'), node('td', place || '暂无数据'), controls);
      return row;
    });
    if (!rows.length) rows.push(emptyRow('暂无接入记录', 6));
    byId('history-rows').replaceChildren(...rows);
    byId('history-pages').hidden = data.pages <= 1;
    byId('history-position').textContent = `第 ${historyPage} / ${data.pages} 页`;
    byId('history-previous').disabled = historyPage <= 1;
    byId('history-next').disabled = historyPage >= data.pages;
    byId('history-error').textContent = '';
  } catch (error) {
    byId('history-error').textContent = error.message;
  } finally {
    historyPending = false;
  }
}

function renderChart() {
  const canvas = byId('chart');
  if (!state || !canvas.getClientRects().length) return;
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
  byId('domain').textContent = state.certificate.identifiers.join(' · ');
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
  for (const button of familyButtons) {
    const family = button.dataset.family;
    const enabled = state.families[family];
    button.setAttribute('aria-pressed', enabled);
    button.textContent = `IPv${family} ${enabled ? '已启用' : '已关闭'}`;
    button.disabled = Boolean(button.dataset.busy);
  }
  byId('stats-since').textContent = `统计自 ${formatTime(state.since)}，含 TLS 开销和回落流量。`;
  if (state.storage) renderStorage(state.storage);
  renderResources(state.resources);
  const cert = state.certificate;
  byId('cert-source').textContent = certSources[cert.source];
  const days = Math.ceil((cert.expires * 1000 - Date.now()) / 86400000);
  byId('cert-days').textContent = days > 0 ? `剩余 ${days} 天` : '已到期';
  byId('cert-expiry').textContent = `到期时间 ${formatTime(cert.expires)}`;
  byId('cert-policy').textContent = cert.mode === 'letsencrypt'
    ? `自动续签已启用。后台每 12 小时检查，进入到期前 ${cert.renew_window_days} 天的续签窗口后自动处理。`
    : '手动导入模式。替换证书文件后可重新加载。';
  byId('refresh-cert').textContent = cert.mode === 'letsencrypt' ? '强制续签' : '重新导入';
  byId('refresh-cert').disabled = cert.running || Boolean(byId('refresh-cert').dataset.busy);
  byId('cert-result').textContent = cert.running ? '正在处理证书…' : cert.result?.message ||
    (cert.source === 'bootstrap' ? '当前使用临时证书，请配置公开签发或导入证书。' : '');
  byId('cert-result').classList.toggle('bad', !cert.running && cert.result?.ok === false);
  renderConnections();
  renderChart();
  renderProbes(state.probes);
  renderClientAddresses(cert.identifiers);
  renderProbeControls();
}

function renderResources(resources) {
  const memory = resources?.memory;
  const disk = resources?.disk;
  for (const [id, percent] of [['cpu', resources?.cpu_percent], ['memory', memory?.percent], ['disk', disk?.percent]]) {
    const available = Number.isFinite(percent);
    byId(`${id}-percent`).textContent = available ? `${percent}%` : '—';
    const meter = byId(`${id}-meter`);
    meter.hidden = !available;
    if (available) meter.value = percent;
  }
  byId('memory-capacity').textContent = memory ? `已用 ${size(memory.used_bytes)} / ${size(memory.total_bytes)}` : '';
  byId('disk-capacity').textContent = disk ? `服务数据卷所在文件系统 · 已用 ${size(disk.used_bytes)} / ${size(disk.total_bytes)}` : '';
}

function renderStorage(storage) {
  byId('storage-cache').textContent = size(storage.cache_bytes);
  byId('storage-logs').textContent = size(storage.logs_bytes);
  byId('storage-last').textContent = storage.last_cleanup ? `最近清理 ${formatTime(storage.last_cleanup)}` : '';
  byId('storage-cleanup').disabled = Boolean(byId('storage-cleanup').dataset.busy);
}

function renderProbeControls() {
  const disabled = !state?.online || probePending || state.probes.busy || state.probes.running ||
    !Object.values(state.families).some(Boolean);
  byId('probe').disabled = disabled;
  byId('probe-domain-submit').disabled = disabled;
}

function renderClientAddresses(addresses) {
  if (addresses.length === addressSelect.options.length &&
      addresses.every((address, i) => addressSelect.options[i].value === address)) return;
  const selected = addressSelect.value;
  addressSelect.replaceChildren(...addresses.map(address => new Option(address, address)));
  if (addresses.includes(selected)) addressSelect.value = selected;
  renderClientControls();
  clearClientResult();
}

async function poll() {
  clearTimeout(pollTimer);
  if (!csrf) return;
  try {
    state = await api('status');
    render();
    if (location.hash === '#connections' && !byId('history-rows').contains(document.activeElement)) refreshHistory();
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

function probeLabel(result) {
  return result.code === 0 ? `连接失败 · ${result.ms} ms` :
    `${result.ok ? '可访问' : '站点返回错误'} · HTTP ${result.code} · ${result.ms} ms`;
}

function renderProbes({ results = [], running = false, error = '' } = {}) {
  byId('probe-error').textContent = error || '';
  byId('probes').replaceChildren(...siteNames.map(name => {
    const result = results.find(entry => entry.name === name);
    const entry = node('li');
    const label = result ? probeLabel(result) : running ? '测试中…' : '待测试';
    const status = !result ? 'sub' : result.ok ? 'good' : 'bad';
    entry.append(node('span', name, 'probe-site'), node('span', label, `probe-result ${status}`));
    return entry;
  }));
}

const brandHelp = byId('brand-help');
brandHelp.addEventListener('click', () => brandHelp.focus());
byId('history-previous').addEventListener('click', () => refreshHistory(historyPage - 1));
byId('history-next').addEventListener('click', () => refreshHistory(historyPage + 1));

byId('logout').addEventListener('click', async () => {
  try {
    await api('logout', 'POST');
    clearClientResult();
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
byId('refresh-cert').addEventListener('click', async event => {
  const force = state.certificate.mode === 'letsencrypt';
  if (force &&
      !window.confirm('现在向证书机构申请新证书？这会占用签发额度，换证时会短暂断开代理会话。')) return;
  const button = event.currentTarget;
  button.dataset.busy = 'true';
  button.disabled = true;
  await perform('certificates/refresh', null, force ? '已请求强制续签' : '已请求重新导入');
  delete button.dataset.busy;
  button.disabled = Boolean(state?.certificate.running);
});
for (const button of familyButtons) {
  button.addEventListener('click', async () => {
    const family = button.dataset.family;
    const enabled = !state.families[family];
    button.dataset.busy = 'true';
    button.disabled = true;
    await perform(`proxy/families/${family}`, { enabled }, enabled ? `IPv${family} 接入已启用` : `IPv${family} 接入已关闭`);
    delete button.dataset.busy;
    if (state) render();
  });
}
byId('clear').addEventListener('click', () => {
  if (window.confirm('清空累计流量和最近 60 分钟的统计？')) perform('traffic/clear', null, '流量统计已清空');
});
byId('storage-cleanup').addEventListener('click', async event => {
  if (!window.confirm('清空当前及已轮转的服务日志？')) return;
  const button = event.currentTarget;
  button.dataset.busy = 'true';
  button.disabled = true;
  try {
    renderStorage(await api('storage/cleanup', 'POST'));
    announce('已清理服务日志');
  } catch (error) {
    announce(error.message);
  } finally {
    delete button.dataset.busy;
    await poll();
    button.disabled = !state?.storage;
  }
});
byId('block-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (await block(byId('network').value.trim())) event.target.reset();
});
byId('probe').addEventListener('click', async () => {
  probePending = true;
  renderProbeControls();
  try {
    await perform('probes', null, '已开始连通性测试');
  } finally {
    probePending = false;
    renderProbeControls();
  }
});
byId('domain-probe').addEventListener('submit', async event => {
  event.preventDefault();
  if (byId('probe-domain-submit').disabled) return;
  const domain = byId('probe-domain').value.trim();
  const output = byId('probe-domain-result');
  output.className = 'sub';
  output.textContent = `正在通过代理测试 ${domain}…`;
  probePending = true;
  renderProbeControls();
  try {
    const result = await api('probes/domain', 'POST', { domain });
    output.className = result.ok ? 'sub good' : 'sub bad';
    output.textContent = `${result.name} · ${probeLabel(result)}`;
  } catch (error) {
    output.className = 'sub bad';
    output.textContent = error.message;
  } finally {
    probePending = false;
    await poll();
    renderProbeControls();
  }
});

function renderClientControls() {
  const busy = usersPending || clientPending;
  createClient.disabled = busy || !userSelect.value || !addressSelect.value;
  byId('user-add').disabled = !usersReady || busy;
  userSelect.disabled = busy || !userSelect.options.length;
  addressSelect.disabled = clientPending;
  byId('client').disabled = clientPending;
  for (const button of byId('proxy-users').querySelectorAll('button')) button.disabled = busy;
}

function renderUsers(users, selected = userSelect.value) {
  const rows = users.map(user => {
    const row = node('li');
    const controls = node('div', '', 'user-actions');
    const path = `proxy/users/${encodeURIComponent(user.id)}`;
    controls.append(action(user.frozen ? '解冻' : '冻结', () => {
      updateUsers(`${path}/${user.frozen ? 'unfreeze' : 'freeze'}`, {}, user.frozen ? '已解冻代理用户' : '已冻结代理用户');
    }), action('删除', () => {
      if (window.confirm(`删除「${user.name}」？此操作会永久撤销该用户的密码。`)) {
        updateUsers(`${path}/delete`, {}, '已删除代理用户');
      }
    }, 'danger'));
    row.append(node('span', user.frozen ? `${user.name}（已冻结）` : user.name), controls);
    return row;
  });
  byId('proxy-users').replaceChildren(...(rows.length ? rows : [node('li', '暂无代理用户', 'sub')]));
  const previous = userSelect.value;
  const active = users.filter(user => !user.frozen);
  userSelect.replaceChildren(...active.map(user => new Option(user.name, user.id)));
  if (active.some(user => user.id === selected)) userSelect.value = selected;
  if (userSelect.value !== previous) clearClientResult();
}

async function updateUsers(path, data, message) {
  if (usersPending || clientPending) return;
  usersPending = true;
  byId('user-error').textContent = '';
  renderClientControls();
  try {
    const result = data ? await api(path, 'POST', data) : await api(path);
    usersReady = true;
    renderUsers(result.users, data?.name ? result.id : undefined);
    if (data?.name) byId('user-form').reset();
    if (message) announce(message);
  } catch (error) {
    byId('user-error').textContent = error.message;
  } finally {
    usersPending = false;
    renderClientControls();
  }
}

function refreshUsers() {
  return updateUsers('proxy/users');
}

byId('user-form').addEventListener('submit', event => {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(event.currentTarget));
  updateUsers('proxy/users', data, '已新增代理用户');
});

function clearClientResult() {
  byId('client-result').hidden = true;
  byId('client-qr-layout').hidden = true;
  byId('client-json-result').hidden = true;
  byId('client-link').value = '';
  byId('client-json').value = '';
  byId('client-qr').removeAttribute('src');
  byId('client-error').textContent = '';
  createClient.textContent = ['linux', 'windows'].includes(byId('client').value) ? '生成配置' : '生成二维码';
}

clientForm.addEventListener('change', clearClientResult);
clientForm.addEventListener('submit', async event => {
  event.preventDefault();
  if (createClient.disabled) return;
  clearClientResult();
  const data = Object.fromEntries(new FormData(clientForm));
  clientPending = true;
  renderClientControls();
  try {
    const { qr, url, config } = await api('client-config', 'POST', data);
    if (config) {
      byId('client-json').value = config;
      byId('linux-steps').hidden = data.client !== 'linux';
      byId('windows-steps').hidden = data.client !== 'windows';
      byId('client-json-result').hidden = false;
      return;
    }
    const image = byId('client-qr');
    byId('client-qr-layout').hidden = !qr;
    if (qr) image.src = 'data:image/png;base64,' + qr;
    byId('client-link').value = url;
    byId('client-hint').textContent = !qr ? '链接过长，请复制后导入。' : data.client === 'shadowrocket'
      ? '用 Shadowrocket 扫码，也可以从剪贴板导入。' : '用 v2rayN 扫屏幕二维码，也可以从剪贴板批量导入 URL。';
    byId('client-result').hidden = false;
  } catch (error) {
    byId('client-error').textContent = error.message;
  } finally {
    clientPending = false;
    renderClientControls();
  }
});

for (const button of sponsorButtons) {
  button.addEventListener('click', () => {
    for (const option of sponsorButtons) {
      const active = option === button;
      option.setAttribute('aria-pressed', active);
      byId(`sponsor-${option.dataset.sponsor}`).hidden = !active;
    }
  });
}

async function copyField(field, label) {
  try {
    await navigator.clipboard.writeText(field.value);
    announce(`${label}已复制`);
  } catch {
    field.focus();
    field.select();
    announce(`${label}已选中，请使用系统复制快捷键`);
  }
}

async function loadBilling(mode = 'status') {
  if (!csrf || billingPending) return;
  billingPending = true;
  clearTimeout(billingTimer);
  byId('billing-save').disabled = true;
  byId('billing-refresh').disabled = true;
  byId('billing-error').textContent = '';
  const path = `billing/${billingProvider.value}`;
  try {
    const result = mode === 'save' ? await api(path, 'POST', { api_key: billingKey.value.trim() })
      : mode === 'refresh' ? await api(`${path}/refresh`, 'POST') : await api(path);
    if (mode === 'save') billingKey.value = '';
    billingConfigured = Boolean(result.key_hint);
    byId('billing-configured').textContent = billingConfigured ? `已配置 ${result.key_hint}` : '尚未配置 API Key';
    const amounts = result.account;
    const amountDue = amounts?.balance_kind === 'due';
    byId('billing-balance-label').textContent = amountDue ? '待付账款' : '可用额度';
    byId('billing-balance').classList.toggle('bad', amountDue);
    for (const [id, value] of [['billing-balance', amounts?.balance_amount], ['billing-pending', amounts?.pending_charges],
      ['billing-estimate', amounts?.estimated_month]]) {
      byId(id).textContent = value == null ? '—' : billingMoney.format(Number(value));
    }
    byId('billing-updated').textContent = amounts ? `最近查询 ${formatTime(amounts.updated_at)}` : '';
    byId('billing-error').textContent = result.error || '';
  } catch (error) {
    byId('billing-error').textContent = error.message;
  } finally {
    billingPending = false;
    byId('billing-save').disabled = false;
    byId('billing-refresh').disabled = !billingConfigured;
    if (csrf && !document.querySelector('[data-view="billing"]').hidden) billingTimer = setTimeout(loadBilling, 300000);
  }
}

billingForm.addEventListener('submit', event => {
  event.preventDefault();
  loadBilling('save');
});
function updateBillingTopup() {
  const url = billingProvider.selectedOptions[0]?.dataset.billingUrl;
  if (url) billingTopup.href = url;
  else billingTopup.removeAttribute('href');
  billingTopup.hidden = !url;
}
billingProvider.addEventListener('change', updateBillingTopup);
updateBillingTopup();
byId('billing-refresh').addEventListener('click', () => loadBilling('refresh'));
byId('client-copy').addEventListener('click', () => copyField(byId('client-link'), '链接'));
byId('client-json-copy').addEventListener('click', () => copyField(byId('client-json'), '配置'));
byId('client-json-download').addEventListener('click', () => {
  const link = document.createElement('a');
  const url = URL.createObjectURL(new Blob([byId('client-json').value], { type: 'application/json' }));
  link.href = url;
  link.download = 'trojan-client.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

window.addEventListener('resize', renderChart);
window.addEventListener('hashchange', openSection);
window.addEventListener('pageshow', event => { if (event.persisted) window.location.reload(); });
renderProbes();
api('session').then(result => showDashboard(result.csrf)).catch(showLogin);
