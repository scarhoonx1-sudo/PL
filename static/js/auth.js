/* Login and first-run admin setup handler */
(function () {
  const form = document.getElementById('auth-form');
  if (!form) return;

  const mode = document.body.dataset.authMode || 'login';
  const nextUrl = document.body.dataset.nextUrl || '/dashboard';
  const errBox = document.getElementById('auth-error');
  const submitBtn = document.getElementById('auth-submit');

  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    errBox.classList.add('hidden');
    errBox.textContent = '';

    const username = document.getElementById('auth-username').value.trim();
    const password = document.getElementById('auth-password').value;
    const payload = { username, password };

    if (mode === 'setup') {
      const confirm = document.getElementById('auth-confirm').value;
      if (password !== confirm) {
        errBox.textContent = 'Passwords do not match.';
        errBox.classList.remove('hidden');
        return;
      }
      payload.confirm_password = confirm;
    }

    SCAR.setBusy(submitBtn, true, mode === 'setup' ? 'Creating...' : 'Signing in...');
    const endpoint = mode === 'setup' ? '/api/auth/setup' : '/api/auth/login';
    const res = await SCAR.api(endpoint, { method: 'POST', body: payload });
    SCAR.setBusy(submitBtn, false);

    if (!res.ok) {
      errBox.textContent = res.error || 'Authentication failed.';
      errBox.classList.remove('hidden');
      return;
    }

    window.location.href = mode === 'setup' ? '/dashboard' : nextUrl;
  });
})();
