import { installDemoApi } from './api.js';

const root = new URL('../', import.meta.url);
const panel = document.body.dataset.demoPage === 'panel';
const source = new URL(panel ? 'nginx/admin/index.html' : 'nginx/login/index.html', root);
const nativeFetch = window.fetch.bind(window);
const demo = installDemoApi(root, nativeFetch);

function githubLink(view) {
  const link = view.createElement('a');
  link.className = 'demo-github-link';
  link.href = 'https://github.com/EXP-Tools/trojan-docker';
  link.textContent = '返回 GitHub';
  return link;
}

function prepareLogin(view) {
  const form = view.querySelector('#login-form');
  form.elements.username.value = demo.credentials.username;
  form.elements.password.value = demo.credentials.password;
  form.autocomplete = 'off';
  form.elements.username.autocomplete = 'off';
  form.elements.password.autocomplete = 'off';
  const note = view.createElement('p');
  note.className = 'demo-login-note';
  note.append('公开演示 · 账号和密码已预填。');
  const readme = view.createElement('a');
  readme.href = 'https://github.com/EXP-Tools/trojan-docker#readme';
  readme.textContent = '查看部署说明';
  note.append(readme);
  form.before(note);
  const link = githubLink(view);
  link.classList.add('demo-github-home');
  view.body.prepend(link);
  const submit = form.querySelector('button[type="submit"]');
  submit.disabled = true;
  return submit;
}

function preparePanel(view) {
  view.querySelector('.bar-actions').append(githubLink(view));
  const banner = view.createElement('div');
  banner.className = 'demo-banner';
  banner.append('交互演示 · 操作仅影响当前浏览器标签页的示例数据。');
  const reset = view.createElement('button');
  reset.type = 'button';
  reset.textContent = '重置演示';
  reset.addEventListener('click', () => {
    demo.reset();
    window.location.reload();
  });
  banner.append(reset);
  const upgrade = document.querySelector('#demo-upgrade');
  if (upgrade) banner.append(upgrade.content.cloneNode(true));
  view.querySelector('#dashboard').prepend(banner);
}

async function mount() {
  if (panel && !demo.signedIn()) {
    window.location.replace(root.href);
    return;
  }
  const response = await nativeFetch(source);
  if (!response.ok) throw new Error('界面文件加载失败');
  const view = new DOMParser().parseFromString(await response.text(), 'text/html');
  for (const image of view.querySelectorAll('img[src]')) {
    image.src = new URL(image.getAttribute('src'), source).href;
  }
  const submit = panel ? null : prepareLogin(view);
  if (panel) preparePanel(view);
  document.title = `${view.title} · 交互演示`;
  const css = document.createElement('link');
  css.rel = 'stylesheet';
  css.href = new URL(view.querySelector('link[rel="stylesheet"]').getAttribute('href'), source).href;
  await new Promise((resolve, reject) => {
    css.addEventListener('load', resolve, { once: true });
    css.addEventListener('error', reject, { once: true });
    document.head.append(css);
  });
  document.body.replaceChildren(...view.body.children);
  const script = document.createElement('script');
  script.src = new URL(view.querySelector('script[src]').getAttribute('src'), source).href;
  if (submit) script.addEventListener('load', () => { submit.disabled = false; }, { once: true });
  script.addEventListener('error', showLoadError, { once: true });
  document.body.append(script);
}

function showLoadError() {
  const message = document.body.querySelector('.demo-loading [role="status"]');
  if (message) message.textContent = '演示加载失败，请刷新后重试。';
  else {
    const note = document.createElement('p');
    note.className = 'demo-loading';
    note.textContent = '演示脚本加载失败，请刷新后重试。';
    document.body.prepend(note);
  }
}

mount().catch(showLoadError);
