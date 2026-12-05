'use strict';

const form = document.getElementById('login-form');
const feedback = document.getElementById('login-error');

form.addEventListener('submit', async event => {
  event.preventDefault();
  const button = form.querySelector('button');
  button.disabled = true;
  feedback.textContent = '';
  try {
    const values = Object.fromEntries(new FormData(form));
    const response = await fetch('./api/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(values),
    });
    if (response.ok) {
      form.reset();
      window.location.replace('./panel/');
      return;
    }
    const result = await response.json().catch(() => ({}));
    feedback.textContent = result.error || '暂时无法登录，请稍后重试。';
  } catch {
    feedback.textContent = '暂时无法登录，请稍后重试。';
  } finally {
    button.disabled = false;
  }
});

fetch('./api/session').then(response => {
  if (response.ok) window.location.replace('./panel/');
}).catch(() => {});
