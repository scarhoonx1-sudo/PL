/* Shared API client, CSRF helper, escaping, and toast notifications */
window.SCAR = window.SCAR || {};

(function () {
  function getCsrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute('content') || '' : '';
  }

  function setCsrfToken(token) {
    if (!token) return;
    const meta = document.querySelector('meta[name="csrf-token"]');
    if (meta) meta.setAttribute('content', token);
  }

  function esc(value) {
    if (value === null || value === undefined) return '';
    return String(value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function formatTime(iso) {
    if (!iso) return '—';
    try {
      const d = new Date(iso);
      if (Number.isNaN(d.getTime())) return '—';
      return d.toLocaleString(undefined, {
        month: 'short',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
        hour12: false,
      });
    } catch (_e) {
      return '—';
    }
  }

  function formatClock(iso) {
    if (!iso) return '--:--:--';
    try {
      const d = new Date(iso);
      if (Number.isNaN(d.getTime())) return '--:--:--';
      return d.toLocaleTimeString(undefined, { hour12: false });
    } catch (_e) {
      return '--:--:--';
    }
  }

  async function api(url, options = {}) {
    const opts = {
      method: options.method || 'GET',
      credentials: 'same-origin',
      headers: {
        Accept: 'application/json',
        ...(options.headers || {}),
      },
    };
    const method = opts.method.toUpperCase();
    if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) {
      opts.headers['X-CSRF-Token'] = getCsrfToken();
    }
    if (options.body !== undefined) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(options.body);
    }

    let response;
    try {
      response = await fetch(url, opts);
    } catch (_err) {
      return { ok: false, status: 0, error: 'Network error. Please verify the server is running.' };
    }

    let data = null;
    try {
      data = await response.json();
    } catch (_e) {
      data = { ok: response.ok, error: response.ok ? '' : `Server returned HTTP ${response.status}` };
    }

    if (data && data.csrf_token) {
      setCsrfToken(data.csrf_token);
    }
    if (response.status === 401 && data && data.code === 'AUTH_REQUIRED' && window.location.pathname !== '/login') {
      window.location.href = '/login';
    }
    return { ...data, status: response.status, ok: Boolean(data && data.ok !== false && response.ok) };
  }

  function toast(message, type = 'info', duration = 4000) {
    const container = document.getElementById('toast-container');
    if (!container) return;
    const el = document.createElement('div');
    el.className = `toast toast-${type}`;
    el.textContent = String(message || '');
    container.appendChild(el);
    window.setTimeout(() => {
      el.style.opacity = '0';
      el.style.transition = 'opacity 0.18s';
      window.setTimeout(() => el.remove(), 200);
    }, duration);
  }

  function setBusy(btn, busy, busyLabel) {
    if (!btn) return;
    if (busy) {
      btn.dataset.origText = btn.innerHTML;
      btn.disabled = true;
      btn.innerHTML = `<span class="spinner"></span> ${esc(busyLabel || 'Working...')}`;
    } else {
      btn.disabled = false;
      if (btn.dataset.origText) {
        btn.innerHTML = btn.dataset.origText;
        delete btn.dataset.origText;
      }
    }
  }

  function statusBadge(status) {
    const s = String(status || 'unknown').toLowerCase();
    const map = {
      connected: 'emerald',
      active: 'emerald',
      completed: 'emerald',
      success: 'emerald',
      running: 'sky',
      queued: 'sky',
      paused_cooldown: 'amber',
      waiting_schedule: 'amber',
      stopping: 'amber',
      unverified: 'slate',
      disconnected: 'slate',
      stopped: 'amber',
      expired: 'rose',
      challenge_required: 'amber',
      error: 'rose',
      failed: 'rose',
    };
    const tone = map[s] || 'slate';
    return `<span class="badge badge-${tone}">${esc(s.replace(/_/g, ' '))}</span>`;
  }

  window.SCAR.api = api;
  window.SCAR.esc = esc;
  window.SCAR.toast = toast;
  window.SCAR.setBusy = setBusy;
  window.SCAR.formatTime = formatTime;
  window.SCAR.formatClock = formatClock;
  window.SCAR.statusBadge = statusBadge;
  window.SCAR.setCsrfToken = setCsrfToken;
})();
