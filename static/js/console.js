/* Live SSE Console Controller */
window.SCAR = window.SCAR || {};

(function () {
  const outputEl = document.getElementById('console-output');
  const countEl = document.getElementById('console-count');
  const autoscrollEl = document.getElementById('console-autoscroll');
  const indicatorEl = document.getElementById('sse-indicator');
  const indicatorLabel = document.getElementById('sse-label');
  const consoleRoot = document.getElementById('live-console');

  if (!outputEl) return;

  let events = [];
  let activeLevel = 'all';
  let source = null;
  let reconnectTimer = null;
  let onEventCallback = null;

  function setIndicator(online, text) {
    if (!indicatorEl || !indicatorLabel) return;
    indicatorEl.classList.toggle('status-online', online);
    indicatorEl.classList.toggle('status-offline', !online);
    indicatorLabel.textContent = text;
  }

  function matchesFilter(ev) {
    return activeLevel === 'all' || ev.level === activeLevel;
  }

  function buildRow(ev) {
    const row = document.createElement('div');
    row.className = 'log-row';

    const ts = document.createElement('span');
    ts.className = 'log-ts';
    ts.textContent = `[${SCAR.formatClock(ev.timestamp)}]`;

    const lvl = document.createElement('span');
    lvl.className = `log-level log-level-${ev.level || 'info'}`;
    lvl.textContent = (ev.level || 'info').slice(0, 5);

    const usr = document.createElement('span');
    usr.className = 'log-user';
    usr.textContent = ev.account_username || 'system';

    row.appendChild(ts);
    row.appendChild(lvl);
    row.appendChild(usr);

    if (ev.http_status) {
      const code = document.createElement('span');
      code.className = 'log-status';
      code.textContent = `[HTTP ${ev.http_status}]`;
      row.appendChild(code);
    }

    const msg = document.createElement('span');
    msg.className = 'log-msg';
    msg.textContent = ev.message || '';
    row.appendChild(msg);
    return row;
  }

  function renderAll() {
    outputEl.textContent = '';
    const filtered = events.filter(matchesFilter);
    for (const ev of filtered) {
      outputEl.appendChild(buildRow(ev));
    }
    if (!filtered.length) {
      const empty = document.createElement('div');
      empty.className = 'log-ts';
      empty.style.padding = '8px 0';
      empty.textContent = 'No log events matching current filter.';
      outputEl.appendChild(empty);
    }
    countEl.textContent = `${events.length} event${events.length === 1 ? '' : 's'}`;
    if (autoscrollEl.checked) {
      outputEl.scrollTop = outputEl.scrollHeight;
    }
  }

  function appendEvent(ev) {
    if (!ev || typeof ev !== 'object') return;
    if (ev.type === 'clear') {
      events = [];
      renderAll();
      return;
    }
    events.push(ev);
    if (events.length > 500) events = events.slice(-500);
    countEl.textContent = `${events.length} event${events.length === 1 ? '' : 's'}`;

    if (matchesFilter(ev)) {
      if (outputEl.children.length === 1 && outputEl.firstChild.textContent.startsWith('No log events')) {
        outputEl.textContent = '';
      }
      outputEl.appendChild(buildRow(ev));
      while (outputEl.children.length > 500) {
        outputEl.removeChild(outputEl.firstChild);
      }
      if (autoscrollEl.checked) {
        outputEl.scrollTop = outputEl.scrollHeight;
      }
    }

    if (typeof onEventCallback === 'function') {
      onEventCallback(ev);
    }
  }

  async function loadInitial() {
    const res = await SCAR.api('/api/console/logs?limit=150');
    if (res.ok && Array.isArray(res.logs)) {
      events = res.logs;
      renderAll();
    }
  }

  function connectStream() {
    if (source) {
      try { source.close(); } catch (_e) {}
    }
    setIndicator(false, 'Connecting...');
    source = new EventSource('/api/console/stream');

    source.onopen = () => {
      setIndicator(true, 'Live Console');
      if (reconnectTimer) {
        window.clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
    };

    source.onmessage = (msg) => {
      try {
        const data = JSON.parse(msg.data);
        appendEvent(data);
      } catch (_e) {}
    };

    source.onerror = () => {
      setIndicator(false, 'Reconnecting...');
      try { source.close(); } catch (_e) {}
      if (!reconnectTimer) {
        reconnectTimer = window.setTimeout(connectStream, 3000);
      }
    };
  }

  // Filter buttons
  document.querySelectorAll('.console-filters .filter-pill').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.console-filters .filter-pill').forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      activeLevel = btn.dataset.level || 'all';
      renderAll();
    });
  });

  // Clear button
  document.getElementById('btn-console-clear')?.addEventListener('click', async () => {
    const res = await SCAR.api('/api/console/clear', { method: 'POST' });
    if (res.ok) {
      events = [];
      renderAll();
      SCAR.toast('Live console cleared.', 'info', 2500);
    } else {
      SCAR.toast(res.error || 'Failed to clear logs.', 'error');
    }
  });

  // Minimize toggle
  const toggleBtn = document.getElementById('btn-console-toggle');
  toggleBtn?.addEventListener('click', () => {
    const minimized = consoleRoot.classList.toggle('minimized');
    toggleBtn.textContent = minimized ? 'Expand' : 'Minimize';
  });

  window.SCAR.console = {
    start(callback) {
      onEventCallback = callback;
      loadInitial().then(connectStream);
    },
  };
})();
