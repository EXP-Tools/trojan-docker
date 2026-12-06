const credentials = { username: 'admin', password: '123456' };
const address = 'demo.example';
const sessionToken = 'local-demo';
const sampleCities = { '2001:db8::42': '上海', '192.0.2.18': '新加坡', '203.0.113.24': '纽约', '198.51.100.9': '东京' };
const day = 86400;
const now = () => Math.floor(Date.now() / 1000);
const sampleResources = {
  cpu_percent: 14.3,
  memory: { used_bytes: 304 * 1024 ** 2, total_bytes: 512 * 1024 ** 2, percent: 59.4 },
  disk: { used_bytes: 3 * 1024 ** 3, total_bytes: 10 * 1024 ** 3, percent: 30 },
};
const sampleUsers = () => [
  { id: 'default', name: '示例用户', frozen: false },
  { id: 'demo-backup', name: '备用用户', frozen: false },
];
const siteResults = [
  ['Google', 204, 142], ['GitHub', 200, 286], ['ChatGPT', 200, 318], ['Claude', 403, 110],
  ['Instagram', 200, 242], ['YouTube', 200, 197], ['Netflix', 200, 253],
].map(([name, code, ms]) => ({ name, code, ms, ok: code < 400 }));

function samples() {
  const time = now();
  const peers = [
    { ip: '2001:db8::42', at: time - 25, count: 23, location: 'CN', account: '示例用户' },
    { ip: '192.0.2.18', at: time - 100, count: 7, location: 'SG', account: '示例用户' },
    { ip: '2001:db8::42', at: time - 500, count: 4, location: 'CN', account: '备用用户' },
    { ip: '203.0.113.24', at: time - 7700, count: 42, location: 'US', account: '备用用户' },
    { ip: '198.51.100.9', at: time - day, count: 2, location: 'JP' },
  ];
  return {
    signed: false, online: true, families: { 4: true, 6: true }, since: time - 7200,
    traffic: { up: 31 * 1024 * 1024, down: 168 * 1024 * 1024 },
    history: Array.from({ length: 60 }, (_, i) => ({
      up: 2800 + (i * 509 % 7800) + (i % 12 === 0 ? 5700 : 0),
      down: 15000 + (i * 3957 % 31500) + (i % 9 === 0 ? 22000 : 0),
    })),
    sessions: peers.slice(0, 2).map((peer, i) => ({ ...peer, id: i + 1, family: i === 0 ? 6 : 4,
      up: 42000 + i * 10000, down: 320000 + i * 86000 })),
    peers, blocked: ['198.51.100.0/24'],
    storage: { cache_bytes: 0, logs_bytes: 512 * 1024, last_cleanup: time - 18000 },
    resources: sampleResources, users: sampleUsers(),
    certificate: { identifiers: [address], mode: 'letsencrypt', source: 'letsencrypt',
      expires: time + 26 * day, renew_window_days: 30, running: false, result: null },
    probesStarted: null, certificateStarted: null,
  };
}

function parseNetwork(value) {
  if (typeof value !== 'string' || !value || value.length > 100) return null;
  const [ip, prefix, ...rest] = value.split('/');
  if (rest.length || !/^[0-9a-f:.]+$/i.test(ip) || (prefix !== undefined && !/^\d{1,3}$/.test(prefix))) return null;
  const bits = ip.includes(':') ? 128 : 32;
  const length = prefix === undefined ? bits : Number(prefix);
  if (length > bits) return null;
  let number;
  if (bits === 32) {
    const parts = ip.split('.');
    if (parts.length !== 4 || parts.some(part => !/^\d{1,3}$/.test(part) || Number(part) > 255)) return null;
    number = parts.reduce((total, part) => (total << 8n) + BigInt(part), 0n);
  } else {
    let canonical;
    try { canonical = new URL(`https://[${ip}]/`).hostname.slice(1, -1); } catch { return null; }
    const [left, right] = canonical.split('::');
    const start = left ? left.split(':') : [];
    const end = right ? right.split(':') : [];
    const words = right === undefined ? start : [...start, ...Array(8 - start.length - end.length).fill('0'), ...end];
    number = words.reduce((total, word) => (total << 16n) + BigInt(`0x${word}`), 0n);
  }
  return { bits, length, number, name: `${ip}/${length}` };
}

function covers(network, ip) {
  if (!network || !ip || network.bits !== ip.bits) return false;
  const shift = BigInt(network.bits - network.length);
  return (network.number >> shift) === (ip.number >> shift);
}

const json = (value, status = 200) => new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } });
const error = (message, status = 400) => json({ error: message }, status);
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));

export function installDemoApi(root, nativeFetch) {
  const apiRoot = new URL('api/', root);
  const key = `trojan-docker-demo:${root.pathname}`;
  const store = data => sessionStorage.setItem(key, JSON.stringify(data));
  const read = () => {
    const saved = JSON.parse(sessionStorage.getItem(key) || 'null');
    return saved ? { users: sampleUsers(), ...saved, resources: { ...sampleResources, ...saved.resources } } : samples();
  };
  let qrData;

  async function clientConfig(data, users) {
    if (data.address !== address) return error('请选择示例服务器地址。');
    if (!users.some(user => user.id === (data.user ?? 'default') && !user.frozen)) {
      return error('代理用户不存在或已冻结。', 404);
    }
    if (data.client === 'linux' || data.client === 'windows') {
      const windows = data.client === 'windows';
      return json({ config: JSON.stringify({
        run_type: 'client', local_addr: '127.0.0.1', local_port: windows ? 11080 : 1080,
        remote_addr: address, remote_port: 443, password: ['demo-only'], log_level: 2,
        ssl: { verify: true, verify_hostname: true,
          cert: windows ? 'cacert.pem' : '/etc/ssl/certs/ca-certificates.crt', sni: address, alpn: ['http/1.1'] },
      }, null, 2) + '\n' });
    }
    if (!['shadowrocket', 'v2rayn'].includes(data.client)) return error('请选择支持的客户端。');
    qrData ??= nativeFetch(new URL('demo/qr.json', root)).then(response => {
      if (!response.ok) throw new Error('无法加载示例二维码。');
      return response.json();
    }).catch(reason => { qrData = undefined; throw reason; });
    try { return json((await qrData)[data.client]); }
    catch (reason) { return error(reason.message, 503); }
  }

  async function handle(path, method, data, headers) {
    const route = path.pathname.slice(apiRoot.pathname.length);
    const state = read();
    const ok = () => { store(state); return json({ ok: true }); };
    if (route === 'login' && method === 'POST') {
      if (data.username !== credentials.username || data.password !== credentials.password) {
        return error('演示账号为 admin，密码为 123456。', 401);
      }
      state.signed = true;
      store(state);
      return json({ csrf: sessionToken });
    }
    if (!state.signed) return error('请先登录演示。', 401);
    if (method === 'POST' && headers.get('X-CSRF-Token') !== sessionToken) return error('请刷新演示页面。', 403);
    if (method === 'GET') {
      if (route === 'session') return json({ csrf: sessionToken });
      if (route === 'status') {
        if (state.certificateStarted && Date.now() - state.certificateStarted > 800) {
          state.certificateStarted = null;
          state.certificate.running = false;
          state.certificate.expires = now() + 90 * day;
          state.certificate.result = { ok: true, message: '演示证书已续签。' };
          store(state);
        }
        const running = state.probesStarted !== null && Date.now() - state.probesStarted < 850;
        const { signed, peers, probesStarted, certificateStarted, users, ...visible } = state;
        return json({ ...visible, desired: state.online,
          probes: { running, busy: running, results: state.probesStarted === null || running ? [] : siteResults } });
      }
      if (route === 'proxy/users') return json({ users: state.users });
      if (route === 'connections/history') {
        const blocked = state.blocked.map(parseNetwork);
        const items = state.peers.map(peer => ({ ...peer, city: sampleCities[peer.ip],
          blocked: blocked.some(network => covers(network, parseNetwork(peer.ip))) }));
        return json({ items, page: 1, pages: 1, total: items.length });
      }
      return error('演示接口不存在。', 404);
    }
    if (method !== 'POST') return error('演示接口不存在。', 404);

    if (route === 'proxy/users') {
      const name = typeof data.name === 'string' ? data.name.trim() : '';
      if (!name || name.length > 48) return error('请输入 1 到 48 个字符的用户名称。');
      if (state.users.some(user => user.name.toLowerCase() === name.toLowerCase())) return error('已有同名代理用户。');
      const id = crypto.randomUUID();
      state.users.push({ id, name, frozen: false });
      store(state);
      return json({ id, users: state.users }, 201);
    }
    const userAction = /^proxy\/users\/([^/]+)\/(freeze|unfreeze|delete)$/.exec(route);
    if (userAction) {
      const [, id, operation] = userAction;
      const user = state.users.find(item => item.id === id);
      if (!user) return error('代理用户不存在或已删除。', 404);
      if (operation === 'delete') state.users = state.users.filter(item => item !== user);
      else user.frozen = operation === 'freeze';
      store(state);
      return json({ id, users: state.users });
    }
    if (/^proxy\/(start|stop|restart)$/.test(route)) {
      state.online = route !== 'proxy/stop';
      if (route !== 'proxy/start') state.sessions = [];
      return ok();
    }
    if (/^proxy\/families\/[46]$/.test(route)) {
      const family = Number(route.at(-1));
      state.families[family] = Boolean(data.enabled);
      if (!data.enabled) state.sessions = state.sessions.filter(session => session.family !== family);
      return ok();
    }
    if (/^connections\/\d+\/disconnect$/.test(route)) {
      state.sessions = state.sessions.filter(session => session.id !== Number(route.split('/')[1]));
      return ok();
    }
    if (route === 'connections/block' || route === 'connections/unblock') {
      const network = parseNetwork(data.network);
      if (!network) return error('请输入有效的 IP 地址或 CIDR 网段。');
      if (route === 'connections/block') {
        if (!state.blocked.includes(network.name)) state.blocked.push(network.name);
        state.sessions = state.sessions.filter(session => !covers(network, parseNetwork(session.ip)));
      } else {
        state.blocked = state.blocked.filter(rule => rule !== network.name);
      }
      return ok();
    }
    switch (route) {
      case 'logout':
        state.signed = false;
        return ok();
      case 'traffic/clear':
        state.traffic = { up: 0, down: 0 };
        state.since = now();
        state.history = state.history.map(() => ({ up: 0, down: 0 }));
        state.sessions = state.sessions.map(session => ({ ...session, up: 0, down: 0 }));
        return ok();
      case 'storage/cleanup':
        state.storage = { cache_bytes: 0, logs_bytes: 0, last_cleanup: now() };
        store(state);
        return json(state.storage);
      case 'certificates/refresh':
        state.certificateStarted = Date.now();
        state.certificate.running = true;
        store(state);
        return json({ ok: true }, 202);
      case 'probes':
      case 'probes/domain': {
        if (!state.online || !Object.values(state.families).some(Boolean)) return error('请先启用演示代理接入。', 409);
        if (route === 'probes') {
          state.probesStarted = Date.now();
          store(state);
          return json({ ok: true }, 202);
        }
        const domain = typeof data.domain === 'string' ? data.domain.trim().toLowerCase() : '';
        if (domain.length > 253 || !/^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}$/.test(domain)) {
          return error('请输入域名，例如 example.com。');
        }
        await delay(350);
        return json({ name: domain, code: 200, ms: 186, ok: true });
      }
      case 'client-config': return clientConfig(data, state.users);
      default: return error('演示接口不存在。', 404);
    }
  }

  window.fetch = async (input, options) => {
    const url = new URL(input instanceof Request ? input.url : input, window.location.href);
    if (url.origin !== apiRoot.origin || !url.pathname.startsWith(apiRoot.pathname)) return nativeFetch(input, options);
    try {
      const request = new Request(url, options);
      const data = request.method === 'POST' ? await request.json() : {};
      return await handle(url, request.method, data, request.headers);
    } catch {
      return error('演示操作失败，请确认浏览器允许使用会话存储。', 503);
    }
  };

  return { credentials, signedIn: () => read().signed, reset: () => store({ ...samples(), signed: read().signed }) };
}
