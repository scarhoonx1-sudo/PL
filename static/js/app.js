/* SCAR IG PANEL — Main Dashboard Controller */
(function () {
  const { api, esc, toast, setBusy, formatTime, statusBadge } = window.SCAR;

  const VIEW_META = {
    overview: ['Dashboard', 'Overview of accounts, tasks, and system health'],
    accounts: ['Accounts', 'Add, verify, reconnect, and manage isolated Instagram accounts'],
    'account-settings': ['Account Settings', 'Dedicated configuration scoped to a single account'],
    'single-group': ['Single Group', 'Validate thread IDs, fetch details, and run single-group jobs'],
    'multi-group': ['Multi Group', 'GC FETCH, search, select, and save target groups'],
    messaging: ['Message Sender', 'Single and multi-group messaging with live counters'],
    rename: ['Group Name Changer', 'Dedicated group title management and rename tasks'],
    tasks: ['Task Manager', 'Monitor active jobs, prevent duplicates, and stop cleanly'],
    history: ['Operation History', 'Filterable log of message and rename attempts'],
    integrations: ['Integrations', 'Runtime adapter availability and honest capability matrix'],
  };

  const state = {
    currentView: document.body.dataset.initialView || 'overview',
    selectedAccountId: document.body.dataset.initialAccountId
      ? Number(document.body.dataset.initialAccountId)
      : null,
    accounts: [],
    groups: [],
    tasks: [],
    integrations: [],
    mgPurpose: 'messaging',
    mgSelectedIds: new Set(),
    confirmCallback: null,
    refreshTimer: null,
  };

  /* ---------- NAVIGATION ---------- */
  function openView(view, opts = {}) {
    if (!VIEW_META[view]) view = 'overview';
    state.currentView = view;
    if (opts.accountId) state.selectedAccountId = Number(opts.accountId);

    document.querySelectorAll('.view').forEach((el) => el.classList.remove('active'));
    document.getElementById(`view-${view}`)?.classList.add('active');

    document.querySelectorAll('.nav-item').forEach((btn) => {
      const target = btn.dataset.view;
      btn.classList.toggle('active', target === view || (view === 'account-settings' && target === 'accounts'));
    });

    const [title, subtitle] = VIEW_META[view];
    document.getElementById('page-title').textContent = title;
    document.getElementById('page-subtitle').textContent = subtitle;

    // Close mobile sidebar
    document.getElementById('sidebar').classList.remove('open');
    document.getElementById('sidebar-backdrop').classList.add('hidden');

    if (view === 'overview') refreshOverview();
    if (view === 'accounts') renderAccounts();
    if (view === 'account-settings') loadAccountSettings(state.selectedAccountId);
    if (view === 'single-group') loadSingleGroupView();
    if (view === 'multi-group') loadMultiGroupView();
    if (view === 'messaging') loadMessagingView();
    if (view === 'rename') loadRenameView();
    if (view === 'tasks') loadTasks();
    if (view === 'history') loadHistory();
    if (view === 'integrations') loadIntegrations();
  }

  document.querySelectorAll('.nav-item').forEach((btn) => {
    btn.addEventListener('click', () => openView(btn.dataset.view));
  });
  document.addEventListener('click', (ev) => {
    const goto = ev.target.closest('[data-goto]');
    if (goto) openView(goto.dataset.goto);

    const closeBtn = ev.target.closest('[data-close-modal]');
    if (closeBtn) closeModal(closeBtn.dataset.closeModal);
  });

  document.getElementById('btn-menu-toggle')?.addEventListener('click', () => {
    document.getElementById('sidebar').classList.toggle('open');
    document.getElementById('sidebar-backdrop').classList.toggle('hidden');
  });
  document.getElementById('sidebar-backdrop')?.addEventListener('click', () => {
    document.getElementById('sidebar').classList.remove('open');
    document.getElementById('sidebar-backdrop').classList.add('hidden');
  });

  document.getElementById('btn-logout')?.addEventListener('click', async () => {
    await api('/api/auth/logout', { method: 'POST' });
    window.location.href = '/login';
  });

  /* ---------- MODALS ---------- */
  function openModal(id) {
    document.getElementById(id)?.classList.remove('hidden');
  }
  function closeModal(id) {
    document.getElementById(id)?.classList.add('hidden');
  }
  function askConfirm(title, message, onConfirm, btnLabel = 'Confirm') {
    document.getElementById('confirm-title').textContent = title;
    document.getElementById('confirm-message').textContent = message;
    const btn = document.getElementById('confirm-accept-btn');
    btn.textContent = btnLabel;
    state.confirmCallback = onConfirm;
    openModal('confirm-modal');
  }
  document.getElementById('confirm-accept-btn')?.addEventListener('click', async () => {
    const cb = state.confirmCallback;
    state.confirmCallback = null;
    closeModal('confirm-modal');
    if (typeof cb === 'function') await cb();
  });

  /* ---------- ACCOUNT SELECTORS SYNC ---------- */
  function syncAccountSelectors() {
    const selectors = document.querySelectorAll('.account-selector');
    const histSel = document.getElementById('hist-account');
    const currentId = state.selectedAccountId || (state.accounts[0] ? state.accounts[0].id : null);
    if (currentId && !state.selectedAccountId) state.selectedAccountId = currentId;

    selectors.forEach((sel) => {
      const prev = Number(sel.value) || currentId;
      if (!state.accounts.length) {
        sel.innerHTML = '<option value="">No accounts added</option>';
        return;
      }
      sel.innerHTML = state.accounts
        .map(
          (a) =>
            `<option value="${a.id}" ${a.id === prev ? 'selected' : ''}>@${esc(a.username)} (${esc(a.connection_status)})</option>`
        )
        .join('');
    });

    if (histSel) {
      const prev = histSel.value;
      histSel.innerHTML =
        '<option value="">All Accounts</option>' +
        state.accounts.map((a) => `<option value="${a.id}">@${esc(a.username)}</option>`).join('');
      histSel.value = prev;
    }

    document.getElementById('nav-badge-accounts').textContent = String(state.accounts.length);
  }

  function getAccount(id) {
    return state.accounts.find((a) => a.id === Number(id)) || null;
  }

  function activeSelectedId(selectId) {
    const el = document.getElementById(selectId);
    const val = el && el.value ? Number(el.value) : state.selectedAccountId;
    return val || null;
  }

  /* ---------- DATA FETCHING ---------- */
  async function fetchAccounts() {
    const res = await api('/api/accounts');
    if (res.ok) {
      state.accounts = res.accounts || [];
      if (state.selectedAccountId && !getAccount(state.selectedAccountId)) {
        state.selectedAccountId = state.accounts[0] ? state.accounts[0].id : null;
      }
      syncAccountSelectors();
    }
    return state.accounts;
  }

  async function refreshOverview() {
    await Promise.all([fetchAccounts(), loadStats(), loadTasks(true)]);
    renderOverviewTables();
  }

  async function loadStats() {
    const res = await api('/api/dashboard/stats');
    if (!res.ok) return;
    const s = res.stats;
    document.getElementById('kpi-accounts-total').textContent = String(s.accounts.total);
    document.getElementById('kpi-accounts-connected').textContent = `${s.accounts.connected} connected`;
    document.getElementById('kpi-accounts-attention').textContent = String(s.accounts.attention);
    document.getElementById('kpi-tasks-active').textContent = String(s.tasks.active);
    document.getElementById('kpi-tasks-total').textContent = `${s.tasks.total} total tasks`;
    document.getElementById('kpi-groups-total').textContent = String(s.groups.total);
    document.getElementById('kpi-msg-success').textContent = String(s.messages.success);
    document.getElementById('kpi-msg-failed').textContent = `${s.messages.failed} failed`;
    document.getElementById('kpi-rename-success').textContent = String(s.renames.success);
    document.getElementById('kpi-rename-failed').textContent = `${s.renames.failed} failed`;
    document.getElementById('nav-badge-tasks').textContent = String(s.tasks.active);

    state.integrations = s.integrations.items || [];
    const intEl = document.getElementById('overview-integrations-body');
    if (intEl) {
      intEl.innerHTML = state.integrations
        .map(
          (item) => `
          <div class="int-pill">
            <span class="badge ${item.available ? 'badge-emerald' : 'badge-slate'}">${item.available ? 'Ready' : 'N/A'}</span>
            <span>${esc(item.name)}</span>
          </div>`
        )
        .join('');
    }
  }

  function renderOverviewTables() {
    const accBody = document.getElementById('overview-accounts-body');
    if (accBody) {
      if (!state.accounts.length) {
        accBody.innerHTML = '<div class="empty-state">No Instagram accounts connected yet. Click <strong>+ Add Account</strong> to begin.</div>';
      } else {
        accBody.innerHTML = `
          <div class="table-wrap"><table>
            <thead><tr><th>Account</th><th>Method</th><th>Status</th><th>Groups</th><th></th></tr></thead>
            <tbody>
              ${state.accounts.slice(0, 6).map((a) => `
                <tr>
                  <td><strong>@${esc(a.username)}</strong><div class="muted">${esc(a.integration_type)}</div></td>
                  <td><span class="mono">${esc(a.connection_method)}</span></td>
                  <td>${statusBadge(a.connection_status)}</td>
                  <td class="mono">${a.counts ? a.counts.groups : 0}</td>
                  <td><button class="btn btn-ghost btn-xs" data-open-account="${a.id}">Settings →</button></td>
                </tr>`).join('')}
            </tbody>
          </table></div>`;
      }
    }

    const taskBody = document.getElementById('overview-tasks-body');
    if (taskBody) {
      if (!state.tasks.length) {
        taskBody.innerHTML = '<div class="empty-state">No tasks have been started yet.</div>';
      } else {
        taskBody.innerHTML = `
          <div class="table-wrap"><table>
            <thead><tr><th>Task</th><th>Account</th><th>Status</th><th>OK / Fail</th></tr></thead>
            <tbody>
              ${state.tasks.slice(0, 6).map((t) => `
                <tr>
                  <td><span class="mono">${esc(t.id)}</span><div class="muted">${esc(t.task_type)}</div></td>
                  <td>@${esc(t.account_username)}</td>
                  <td>${statusBadge(t.status)}</td>
                  <td class="mono"><span class="text-emerald">${t.success_count}</span> / <span class="text-rose">${t.failure_count}</span></td>
                </tr>`).join('')}
            </tbody>
          </table></div>`;
      }
    }
  }

  /* ---------- ACCOUNTS VIEW ---------- */
  function renderAccounts() {
    const grid = document.getElementById('accounts-grid');
    if (!grid) return;
    if (!state.accounts.length) {
      grid.innerHTML = '<div class="panel"><div class="empty-state">No Instagram accounts added yet. Add one via Graph API token, Session ID, or Username/Password.</div></div>';
      return;
    }
    grid.innerHTML = state.accounts
      .map((a) => `
        <div class="account-card">
          <div class="account-card-top">
            <div>
              <div class="account-handle" data-open-account="${a.id}">@${esc(a.username)}</div>
              <div class="account-sub">${esc(a.display_name || a.username)}</div>
            </div>
            ${statusBadge(a.connection_status)}
          </div>
          <div class="account-meta-grid">
            <div class="meta-cell"><span class="meta-label">Method</span><span class="meta-val">${esc(a.connection_method)}</span></div>
            <div class="meta-cell"><span class="meta-label">Adapter</span><span class="meta-val">${esc(a.integration_type)}</span></div>
            <div class="meta-cell"><span class="meta-label">Session</span><span class="meta-val">${esc(a.session_status)}</span></div>
            <div class="meta-cell"><span class="meta-label">Groups / Tasks</span><span class="meta-val">${a.counts ? a.counts.groups : 0} / ${a.counts ? a.counts.active_tasks : 0}</span></div>
          </div>
          ${a.last_error ? `<div class="form-alert">${esc(a.last_error)}</div>` : ''}
          <div class="account-card-actions">
            <button class="btn btn-primary btn-sm" data-open-account="${a.id}">Settings</button>
            <button class="btn btn-secondary btn-sm" data-verify-account="${a.id}">Verify</button>
            <button class="btn btn-secondary btn-sm" data-reconnect-account="${a.id}">Reconnect</button>
            <button class="btn btn-danger-outline btn-sm" data-delete-account="${a.id}">Remove</button>
          </div>
        </div>`)
      .join('');
  }

  document.addEventListener('click', async (ev) => {
    const openBtn = ev.target.closest('[data-open-account]');
    if (openBtn) {
      openView('account-settings', { accountId: Number(openBtn.dataset.openAccount) });
      return;
    }
    const verifyBtn = ev.target.closest('[data-verify-account]');
    if (verifyBtn) {
      const id = Number(verifyBtn.dataset.verifyAccount);
      setBusy(verifyBtn, true, 'Checking...');
      const res = await api(`/api/accounts/${id}/verify`, { method: 'POST' });
      setBusy(verifyBtn, false);
      if (res.ok) toast('Session verified successfully.', 'success');
      else toast(res.error || 'Session verification failed.', 'error', 6000);
      await fetchAccounts();
      renderAccounts();
      return;
    }
    const reconnectBtn = ev.target.closest('[data-reconnect-account]');
    if (reconnectBtn) {
      const acc = getAccount(Number(reconnectBtn.dataset.reconnectAccount));
      if (acc) openAccountModal(acc);
      return;
    }
    const deleteBtn = ev.target.closest('[data-delete-account]');
    if (deleteBtn) {
      const acc = getAccount(Number(deleteBtn.dataset.deleteAccount));
      if (!acc) return;
      askConfirm(
        'Remove Account',
        `Remove @${acc.username}, stop its active tasks, and purge its encrypted credentials & saved groups?`,
        async () => {
          const res = await api(`/api/accounts/${acc.id}`, { method: 'DELETE' });
          if (res.ok) {
            toast(`Removed @${acc.username}.`, 'warning');
            await fetchAccounts();
            renderAccounts();
            if (state.currentView === 'account-settings') openView('accounts');
          } else {
            toast(res.error || 'Failed to remove account.', 'error');
          }
        },
        'Remove Account'
      );
      return;
    }
    const stopTaskBtn = ev.target.closest('[data-stop-task]');
    if (stopTaskBtn) {
      const tid = stopTaskBtn.dataset.stopTask;
      setBusy(stopTaskBtn, true, 'Stopping...');
      const res = await api(`/api/tasks/${tid}/stop`, { method: 'POST' });
      setBusy(stopTaskBtn, false);
      if (res.ok) toast(`Stop signal sent to ${tid}.`, 'warning');
      else toast(res.error || 'Could not stop task.', 'error');
      await loadTasks();
      return;
    }
    const delGroupBtn = ev.target.closest('[data-delete-group]');
    if (delGroupBtn) {
      const accId = Number(delGroupBtn.dataset.accountId);
      const grpId = Number(delGroupBtn.dataset.deleteGroup);
      const res = await api(`/api/accounts/${accId}/groups/${grpId}`, { method: 'DELETE' });
      if (res.ok) {
        toast('Group removed.', 'info');
        if (state.currentView === 'single-group') loadSingleGroupView();
        if (state.currentView === 'multi-group') loadMultiGroupView();
      } else {
        toast(res.error || 'Failed to delete group.', 'error');
      }
      return;
    }
    const useTargetBtn = ev.target.closest('[data-use-single-target]');
    if (useTargetBtn) {
      document.getElementById('sg-thread-id').value = useTargetBtn.dataset.useSingleTarget;
      toast('Thread ID loaded into Single Group field.', 'info', 2200);
    }
  });

  /* ---------- ADD / RECONNECT MODAL ---------- */
  function syncModalFields() {
    const method = document.getElementById('modal-method').value;
    const intSel = document.getElementById('modal-integration');
    const hint = document.getElementById('modal-method-hint');
    document.getElementById('cred-wrap-graph').classList.toggle('hidden', method !== 'graph_api');
    document.getElementById('cred-wrap-session').classList.toggle('hidden', method !== 'session_id');
    document.getElementById('cred-wrap-credentials').classList.toggle('hidden', method !== 'credentials');

    if (method === 'graph_api') {
      intSel.value = 'meta_graph';
      hint.textContent = 'Official Meta/Instagram Graph API for Business/Creator accounts. Supports messaging & group listing. Rename is not supported by Meta Graph API.';
    } else if (method === 'session_id') {
      intSel.value = 'instagrapi';
      hint.textContent = 'Uses the optional instagrapi adapter if installed in the runtime. Sessions are encrypted at rest and never logged.';
    } else {
      intSel.value = 'instagrapi';
      hint.textContent = 'Uses username/password via the optional instagrapi adapter if installed. Accounts may trigger Instagram verification challenges.';
    }
  }

  function openAccountModal(existingAccount = null) {
    document.getElementById('modal-error').classList.add('hidden');
    document.getElementById('account-modal-form').reset();
    if (existingAccount) {
      document.getElementById('account-modal-title').textContent = `Reconnect @${existingAccount.username}`;
      document.getElementById('modal-account-id').value = String(existingAccount.id);
      document.getElementById('modal-username').value = existingAccount.username;
      document.getElementById('modal-username').disabled = true;
      document.getElementById('modal-display-name').value = existingAccount.display_name || '';
      document.getElementById('modal-method').value = existingAccount.connection_method;
      document.getElementById('modal-integration').value = existingAccount.integration_type;
      document.getElementById('modal-submit-btn').textContent = 'Update & Reconnect';
    } else {
      document.getElementById('account-modal-title').textContent = 'Add Instagram Account';
      document.getElementById('modal-account-id').value = '';
      document.getElementById('modal-username').disabled = false;
      document.getElementById('modal-method').value = 'graph_api';
      document.getElementById('modal-integration').value = 'meta_graph';
      document.getElementById('modal-submit-btn').textContent = 'Save Account';
    }
    syncModalFields();
    openModal('account-modal');
  }

  document.getElementById('modal-method')?.addEventListener('change', syncModalFields);
  document.getElementById('btn-topbar-add-account')?.addEventListener('click', () => openAccountModal());
  document.getElementById('btn-add-account')?.addEventListener('click', () => openAccountModal());
  document.getElementById('btn-refresh-accounts')?.addEventListener('click', async () => {
    await fetchAccounts();
    renderAccounts();
  });

  document.getElementById('account-modal-form')?.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const errEl = document.getElementById('modal-error');
    const submitBtn = document.getElementById('modal-submit-btn');
    errEl.classList.add('hidden');

    const editId = document.getElementById('modal-account-id').value;
    const method = document.getElementById('modal-method').value;
    const payload = {
      username: document.getElementById('modal-username').value.trim(),
      display_name: document.getElementById('modal-display-name').value.trim(),
      connection_method: method,
      integration_type: document.getElementById('modal-integration').value,
      verify_now: document.getElementById('modal-verify-now').checked,
    };
    if (method === 'graph_api') {
      payload.access_token = document.getElementById('modal-access-token').value.trim();
      payload.ig_user_id = document.getElementById('modal-ig-user-id').value.trim();
    } else if (method === 'session_id') {
      payload.session_id = document.getElementById('modal-session-id').value.trim();
    } else {
      payload.password = document.getElementById('modal-password').value;
    }

    setBusy(submitBtn, true, 'Saving...');
    const res = editId
      ? await api(`/api/accounts/${editId}/reconnect`, { method: 'POST', body: payload })
      : await api('/api/accounts', { method: 'POST', body: payload });
    setBusy(submitBtn, false);

    if (!res.ok && !res.account) {
      errEl.textContent = res.error || 'Could not save account.';
      errEl.classList.remove('hidden');
      return;
    }

    closeModal('account-modal');
    if (res.ok) {
      toast(editId ? 'Account reconnected.' : 'Account added.', 'success');
    } else {
      toast(res.error || 'Account saved, but verification reported an error.', 'warning', 6000);
    }
    await fetchAccounts();
    renderAccounts();
    if (state.currentView === 'overview') refreshOverview();
    if (state.currentView === 'account-settings' && editId) loadAccountSettings(Number(editId));
  });

  /* ---------- DEDICATED ACCOUNT SETTINGS ---------- */
  async function loadAccountSettings(accountId) {
    if (!accountId && state.accounts.length) accountId = state.accounts[0].id;
    if (!accountId) {
      openView('accounts');
      return;
    }
    state.selectedAccountId = accountId;
    const res = await api(`/api/accounts/${accountId}`);
    if (!res.ok || !res.account) {
      toast('Account not found.', 'error');
      openView('accounts');
      return;
    }
    const a = res.account;
    const s = a.settings || {};

    document.getElementById('acct-settings-heading').textContent = `@${a.username}`;
    document.getElementById('acct-settings-sub').textContent = `Independent settings · ${a.connection_status} · Last checked: ${formatTime(a.last_checked_at)}`;
    document.getElementById('set-username').value = a.username;
    document.getElementById('set-display-name').value = a.display_name || '';
    document.getElementById('set-method').value = a.connection_method;
    document.getElementById('set-integration').value = a.integration_type;
    document.getElementById('set-cred-hint').value = a.credential_hint || '—';
    document.getElementById('set-session-status').value = a.session_status || '—';

    const banner = document.getElementById('acct-status-banner');
    if (a.last_error) {
      banner.className = `alert-banner ${a.connection_status === 'challenge_required' ? 'warning' : ''}`;
      banner.innerHTML = `<strong>${esc(a.connection_status.replace(/_/g, ' ').toUpperCase())}:</strong> ${esc(a.last_error)}${a.reconnect_instructions ? `<br><span class="muted">${esc(a.reconnect_instructions)}</span>` : ''}`;
      banner.classList.remove('hidden');
    } else {
      banner.classList.add('hidden');
    }

    document.getElementById('set-message-text').value = s.message_text || '';
    document.getElementById('set-messaging-mode').value = s.messaging_mode || 'single';
    document.getElementById('set-single-thread').value = s.single_group_thread_id || '';
    document.getElementById('set-message-repeat').value = s.message_repeat_count ?? 1;
    document.getElementById('set-auto-stop').checked = Boolean(s.auto_stop_on_error);

    document.getElementById('set-custom-name').value = s.custom_group_name || '';
    document.getElementById('set-rename-mode').value = s.rename_mode || 'single';
    document.getElementById('set-rename-delay').value = s.rename_delay_sec ?? 10;
    document.getElementById('set-rename-repeat').value = s.rename_repeat_count ?? 1;

    document.getElementById('set-message-delay').value = s.message_delay_sec ?? 5;
    document.getElementById('set-max-rpm').value = s.max_requests_per_minute ?? 12;
    document.getElementById('set-cooldown-after').value = s.cooldown_after_messages ?? 10;
    document.getElementById('set-cooldown-sec').value = s.cooldown_duration_sec ?? 60;
    document.getElementById('set-schedule-enabled').checked = Boolean(s.schedule_enabled);
    document.getElementById('set-schedule-start').value = s.schedule_start_time || '';
    document.getElementById('set-schedule-end').value = s.schedule_end_time || '';
  }

  document.getElementById('acct-settings-form')?.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    if (!state.selectedAccountId) return;
    const btn = document.getElementById('btn-save-settings');
    const body = {
      display_name: document.getElementById('set-display-name').value.trim(),
      message_text: document.getElementById('set-message-text').value,
      messaging_mode: document.getElementById('set-messaging-mode').value,
      single_group_thread_id: document.getElementById('set-single-thread').value.trim(),
      message_repeat_count: Number(document.getElementById('set-message-repeat').value || 1),
      auto_stop_on_error: document.getElementById('set-auto-stop').checked,
      custom_group_name: document.getElementById('set-custom-name').value.trim(),
      rename_mode: document.getElementById('set-rename-mode').value,
      rename_delay_sec: Number(document.getElementById('set-rename-delay').value || 10),
      rename_repeat_count: Number(document.getElementById('set-rename-repeat').value || 1),
      message_delay_sec: Number(document.getElementById('set-message-delay').value || 5),
      max_requests_per_minute: Number(document.getElementById('set-max-rpm').value || 12),
      cooldown_after_messages: Number(document.getElementById('set-cooldown-after').value || 0),
      cooldown_duration_sec: Number(document.getElementById('set-cooldown-sec').value || 0),
      schedule_enabled: document.getElementById('set-schedule-enabled').checked,
      schedule_start_time: document.getElementById('set-schedule-start').value.trim(),
      schedule_end_time: document.getElementById('set-schedule-end').value.trim(),
    };

    setBusy(btn, true, 'Saving...');
    const res = await api(`/api/accounts/${state.selectedAccountId}/settings`, { method: 'PUT', body });
    setBusy(btn, false);
    if (res.ok) {
      toast('Account settings saved independently.', 'success');
      await fetchAccounts();
    } else {
      toast(res.error || 'Could not save settings.', 'error');
    }
  });

  document.getElementById('btn-acct-verify')?.addEventListener('click', async () => {
    if (!state.selectedAccountId) return;
    const btn = document.getElementById('btn-acct-verify');
    setBusy(btn, true, 'Verifying...');
    const res = await api(`/api/accounts/${state.selectedAccountId}/verify`, { method: 'POST' });
    setBusy(btn, false);
    toast(res.ok ? 'Session verified.' : res.error || 'Verification failed.', res.ok ? 'success' : 'error', 5000);
    await fetchAccounts();
    loadAccountSettings(state.selectedAccountId);
  });

  document.getElementById('btn-acct-reconnect')?.addEventListener('click', () => {
    const acc = getAccount(state.selectedAccountId);
    if (acc) openAccountModal(acc);
  });

  document.getElementById('btn-acct-disconnect')?.addEventListener('click', async () => {
    if (!state.selectedAccountId) return;
    const res = await api(`/api/accounts/${state.selectedAccountId}/disconnect`, { method: 'POST' });
    if (res.ok) {
      toast('Account disconnected.', 'warning');
      await fetchAccounts();
      loadAccountSettings(state.selectedAccountId);
    }
  });

  document.getElementById('btn-acct-remove')?.addEventListener('click', () => {
    const acc = getAccount(state.selectedAccountId);
    if (!acc) return;
    askConfirm(
      'Remove Account',
      `Permanently remove @${acc.username} and all saved settings/groups/tasks for this account?`,
      async () => {
        const res = await api(`/api/accounts/${acc.id}`, { method: 'DELETE' });
        if (res.ok) {
          toast(`Removed @${acc.username}.`, 'warning');
          await fetchAccounts();
          openView('accounts');
        }
      },
      'Remove Account'
    );
  });

  document.getElementById('btn-acct-start-msg')?.addEventListener('click', async () => {
    const acc = getAccount(state.selectedAccountId);
    if (!acc) return;
    const mode = document.getElementById('set-messaging-mode').value === 'multi' ? 'message_multi' : 'message_single';
    const res = await api('/api/tasks/start', { method: 'POST', body: { account_id: acc.id, task_type: mode } });
    if (res.ok) toast(`Started ${res.task.id}.`, 'success');
    else toast(res.error || 'Could not start message task.', 'error', 5000);
  });

  document.getElementById('btn-acct-start-rename')?.addEventListener('click', async () => {
    const acc = getAccount(state.selectedAccountId);
    if (!acc) return;
    const mode = document.getElementById('set-rename-mode').value === 'multi' ? 'rename_multi' : 'rename_single';
    const res = await api('/api/tasks/start', { method: 'POST', body: { account_id: acc.id, task_type: mode } });
    if (res.ok) toast(`Started ${res.task.id}.`, 'success');
    else toast(res.error || 'Could not start rename task.', 'error', 5000);
  });

  document.getElementById('btn-acct-stop-tasks')?.addEventListener('click', async () => {
    if (!state.selectedAccountId) return;
    const tasksRes = await api(`/api/tasks?account_id=${state.selectedAccountId}`);
    if (!tasksRes.ok) return;
    const active = (tasksRes.tasks || []).filter((t) =>
      ['queued', 'running', 'paused_cooldown', 'waiting_schedule'].includes(t.status)
    );
    for (const t of active) {
      await api(`/api/tasks/${t.id}/stop`, { method: 'POST' });
    }
    toast(active.length ? `Signalled ${active.length} task(s) to stop.` : 'No active tasks for this account.', 'info');
  });

  /* ---------- SINGLE GROUP VIEW ---------- */
  async function loadSingleGroupView() {
    syncAccountSelectors();
    const accId = activeSelectedId('sg-account');
    const body = document.getElementById('sg-table-body');
    if (!accId) {
      body.innerHTML = '<div class="empty-state">Add an Instagram account first to manage groups.</div>';
      return;
    }
    const res = await api(`/api/accounts/${accId}/groups?source=manual`);
    if (!res.ok) return;
    const groups = res.groups || [];
    if (!groups.length) {
      body.innerHTML = '<div class="empty-state">No manual groups saved for this account yet.</div>';
      return;
    }
    body.innerHTML = `
      <div class="table-wrap"><table>
        <thead><tr><th>Label</th><th>Thread / Group ID</th><th>Validation</th><th>Added</th><th>Actions</th></tr></thead>
        <tbody>
          ${groups.map((g) => `
            <tr>
              <td><strong>${esc(g.name)}</strong></td>
              <td class="mono">${esc(g.thread_id)}</td>
              <td>${g.is_valid ? '<span class="badge badge-emerald">Valid</span>' : '<span class="badge badge-rose">Invalid</span>'}</td>
              <td class="muted">${formatTime(g.created_at)}</td>
              <td>
                <button class="btn btn-ghost btn-xs" data-use-single-target="${esc(g.thread_id)}">Use Target</button>
                <button class="btn btn-danger-outline btn-xs" data-delete-group="${g.id}" data-account-id="${accId}">Remove</button>
              </td>
            </tr>`).join('')}
        </tbody>
      </table></div>`;
  }

  document.getElementById('sg-account')?.addEventListener('change', (ev) => {
    state.selectedAccountId = Number(ev.target.value) || null;
    loadSingleGroupView();
  });

  document.getElementById('btn-sg-validate')?.addEventListener('click', async () => {
    const accId = activeSelectedId('sg-account');
    if (!accId) return toast('Select an account first.', 'warning');
    const threadId = document.getElementById('sg-thread-id').value.trim();
    const res = await api(`/api/accounts/${accId}/groups/validate`, { method: 'POST', body: { thread_id: threadId } });
    const noteEl = document.getElementById('sg-validation-note');
    if (res.ok && res.valid) {
      noteEl.className = 'field-hint text-emerald';
      noteEl.textContent = `✓ ${res.note}`;
    } else {
      noteEl.className = 'field-hint text-rose';
      noteEl.textContent = `✕ ${res.note || res.error || 'Invalid group ID'}`;
    }
  });

  document.getElementById('btn-sg-details')?.addEventListener('click', async () => {
    const accId = activeSelectedId('sg-account');
    if (!accId) return toast('Select an account first.', 'warning');
    const threadId = document.getElementById('sg-thread-id').value.trim();
    const btn = document.getElementById('btn-sg-details');
    const card = document.getElementById('sg-details-card');
    setBusy(btn, true, 'Fetching...');
    const res = await api(`/api/accounts/${accId}/groups/details`, { method: 'POST', body: { thread_id: threadId } });
    setBusy(btn, false);
    if (!res.ok) {
      card.className = 'form-alert';
      card.textContent = res.error || 'Could not fetch group details.';
      card.classList.remove('hidden');
      return;
    }
    const g = res.group;
    card.className = 'info-card';
    card.innerHTML = `<strong>${esc(g.name)}</strong> · <span class="mono">${esc(g.thread_id)}</span><br><span class="muted">Members: ${g.member_count ?? 'N/A'} · Type: ${g.is_group ? 'Group' : 'Direct'}</span>`;
    card.classList.remove('hidden');
  });

  document.getElementById('btn-sg-add')?.addEventListener('click', async () => {
    const accId = activeSelectedId('sg-account');
    if (!accId) return toast('Select an account first.', 'warning');
    const threadId = document.getElementById('sg-thread-id').value.trim();
    const name = document.getElementById('sg-group-name').value.trim();
    const res = await api(`/api/accounts/${accId}/groups/manual`, {
      method: 'POST',
      body: { thread_id: threadId, name },
    });
    if (!res.ok) return toast(res.error || 'Could not add group.', 'error');
    if (res.invalid && res.invalid.length) {
      toast(`Invalid ID: ${res.invalid[0].reason}`, 'error');
    } else if (res.added && res.added.length) {
      toast('Manual group added.', 'success');
      document.getElementById('sg-group-name').value = '';
    } else {
      toast('Group is already saved for this account.', 'warning');
    }
    loadSingleGroupView();
  });

  document.getElementById('btn-sg-bulk-add')?.addEventListener('click', async () => {
    const accId = activeSelectedId('sg-account');
    if (!accId) return toast('Select an account first.', 'warning');
    const raw = document.getElementById('sg-bulk-ids').value.trim();
    if (!raw) return toast('Enter at least one group ID.', 'warning');
    const groups = raw
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean)
      .map((line) => {
        const [tid, ...rest] = line.split(',');
        return { thread_id: tid.trim(), name: rest.join(',').trim() };
      });
    const res = await api(`/api/accounts/${accId}/groups/manual`, { method: 'POST', body: { groups } });
    if (!res.ok) return toast(res.error || 'Failed to add manual IDs.', 'error');
    toast(`Added ${res.added.length}, duplicates ${res.skipped.length}, invalid ${res.invalid.length}.`, res.invalid.length ? 'warning' : 'success');
    if (res.added.length) document.getElementById('sg-bulk-ids').value = '';
    loadSingleGroupView();
  });

  document.getElementById('btn-sg-start-msg')?.addEventListener('click', async () => {
    const accId = activeSelectedId('sg-account');
    const tid = document.getElementById('sg-thread-id').value.trim();
    const text = document.getElementById('sg-msg-text').value.trim();
    if (!accId) return toast('Select an account first.', 'warning');
    const body = { account_id: accId, task_type: 'message_single' };
    if (tid) body.thread_ids = [tid];
    if (text) body.message_text = text;
    const res = await api('/api/tasks/start', { method: 'POST', body });
    if (res.ok) toast(`Started single-group message task ${res.task.id}.`, 'success');
    else toast(res.error || 'Could not start task.', 'error', 5000);
  });

  document.getElementById('btn-sg-stop-msg')?.addEventListener('click', async () => {
    const accId = activeSelectedId('sg-account');
    if (!accId) return;
    const res = await api(`/api/tasks?account_id=${accId}`);
    if (!res.ok) return;
    const active = (res.tasks || []).find(
      (t) => t.task_type === 'message_single' && ['queued', 'running', 'paused_cooldown', 'waiting_schedule'].includes(t.status)
    );
    if (!active) return toast('No active single-group message task.', 'info');
    await api(`/api/tasks/${active.id}/stop`, { method: 'POST' });
    toast(`Stopped ${active.id}.`, 'warning');
  });

  document.getElementById('btn-sg-start-rename')?.addEventListener('click', async () => {
    const accId = activeSelectedId('sg-account');
    const tid = document.getElementById('sg-thread-id').value.trim();
    const name = document.getElementById('sg-rename-name').value.trim();
    if (!accId) return toast('Select an account first.', 'warning');
    const body = { account_id: accId, task_type: 'rename_single' };
    if (tid) body.thread_ids = [tid];
    if (name) body.custom_group_name = name;
    const res = await api('/api/tasks/start', { method: 'POST', body });
    if (res.ok) toast(`Started rename task ${res.task.id}.`, 'success');
    else toast(res.error || 'Could not start rename task.', 'error', 5000);
  });

  /* ---------- MULTI GROUP VIEW / GC FETCH ---------- */
  async function loadMultiGroupView() {
    syncAccountSelectors();
    const accId = activeSelectedId('mg-account');
    const container = document.getElementById('mg-groups-body');
    if (!accId) {
      container.innerHTML = '<div class="empty-state">Add an Instagram account first, then click <strong>GC FETCH</strong>.</div>';
      return;
    }
    const search = document.getElementById('mg-search').value.trim();
    const qs = search ? `?search=${encodeURIComponent(search)}` : '';
    const res = await api(`/api/accounts/${accId}/groups${qs}`);
    if (!res.ok) return;
    state.groups = res.groups || [];
    state.mgSelectedIds = new Set(
      state.groups
        .filter((g) => (state.mgPurpose === 'messaging' ? g.selected_for_messaging : g.selected_for_rename))
        .map((g) => g.id)
    );
    renderMultiGroups(accId);
  }

  function renderMultiGroups(accId) {
    const container = document.getElementById('mg-groups-body');
    document.getElementById('mg-selected-count').textContent = `${state.mgSelectedIds.size} selected (${state.mgPurpose})`;
    if (!state.groups.length) {
      container.innerHTML = '<div class="empty-state">No groups found for this account yet. Click <strong>⟳ GC FETCH</strong> to retrieve available groups or add manual IDs in Single Group.</div>';
      return;
    }
    container.innerHTML = `
      <div class="table-wrap"><table>
        <thead><tr><th style="width:36px;"></th><th>Group Name</th><th>Thread ID</th><th>Members</th><th>Source</th><th>Updated</th><th></th></tr></thead>
        <tbody>
          ${state.groups.map((g) => `
            <tr>
              <td><input type="checkbox" class="mg-check" data-gid="${g.id}" ${state.mgSelectedIds.has(g.id) ? 'checked' : ''}></td>
              <td><strong>${esc(g.name)}</strong>${g.metadata && g.metadata.participants_preview && g.metadata.participants_preview.length ? `<div class="muted">${esc(g.metadata.participants_preview.slice(0, 3).join(', '))}</div>` : ''}</td>
              <td class="mono">${esc(g.thread_id)}</td>
              <td class="mono">${g.member_count ?? '—'}</td>
              <td><span class="badge ${g.source === 'fetched' ? 'badge-sky' : 'badge-slate'}">${esc(g.source)}</span></td>
              <td class="muted">${formatTime(g.last_synced_at || g.created_at)}</td>
              <td><button class="btn btn-ghost btn-xs text-rose" data-delete-group="${g.id}" data-account-id="${accId}">✕</button></td>
            </tr>`).join('')}
        </tbody>
      </table></div>`;

    container.querySelectorAll('.mg-check').forEach((chk) => {
      chk.addEventListener('change', () => {
        const gid = Number(chk.dataset.gid);
        if (chk.checked) state.mgSelectedIds.add(gid);
        else state.mgSelectedIds.delete(gid);
        document.getElementById('mg-selected-count').textContent = `${state.mgSelectedIds.size} selected (${state.mgPurpose})`;
      });
    });
  }

  document.getElementById('mg-account')?.addEventListener('change', (ev) => {
    state.selectedAccountId = Number(ev.target.value) || null;
    loadMultiGroupView();
  });
  let searchTimer = null;
  document.getElementById('mg-search')?.addEventListener('input', () => {
    window.clearTimeout(searchTimer);
    searchTimer = window.setTimeout(loadMultiGroupView, 220);
  });

  document.querySelectorAll('.purpose-tabs .tab-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.purpose-tabs .tab-btn').forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      state.mgPurpose = btn.dataset.purpose;
      loadMultiGroupView();
    });
  });

  document.getElementById('btn-mg-select-all')?.addEventListener('click', () => {
    state.groups.forEach((g) => state.mgSelectedIds.add(g.id));
    renderMultiGroups(activeSelectedId('mg-account'));
  });
  document.getElementById('btn-mg-deselect-all')?.addEventListener('click', () => {
    state.mgSelectedIds.clear();
    renderMultiGroups(activeSelectedId('mg-account'));
  });
  document.getElementById('btn-mg-save-selection')?.addEventListener('click', async () => {
    const accId = activeSelectedId('mg-account');
    if (!accId) return toast('Select an account first.', 'warning');
    const btn = document.getElementById('btn-mg-save-selection');
    setBusy(btn, true, 'Saving...');
    const res = await api(`/api/accounts/${accId}/groups/selection`, {
      method: 'PUT',
      body: { purpose: state.mgPurpose, selected_group_ids: Array.from(state.mgSelectedIds) },
    });
    setBusy(btn, false);
    if (res.ok) toast(`Saved ${res.selected_count} group(s) for ${state.mgPurpose}.`, 'success');
    else toast(res.error || 'Failed to save selection.', 'error');
  });

  document.getElementById('btn-gc-fetch')?.addEventListener('click', async () => {
    const accId = activeSelectedId('mg-account');
    if (!accId) return toast('Select an account first.', 'warning');
    const btn = document.getElementById('btn-gc-fetch');
    setBusy(btn, true, 'Fetching Groups...');
    const res = await api(`/api/accounts/${accId}/groups/fetch`, { method: 'POST' });
    setBusy(btn, false);
    if (!res.ok) {
      toast(res.error || 'GC FETCH failed.', 'error', 6000);
      return;
    }
    toast(`GC FETCH done: ${res.new_count} new, ${res.updated_count} updated.`, 'success');
    await fetchAccounts();
    loadMultiGroupView();
  });

  /* ---------- MESSAGING VIEW ---------- */
  async function loadMessagingView() {
    syncAccountSelectors();
    const accId = activeSelectedId('msg-account');
    const acc = getAccount(accId);
    if (acc && acc.settings) {
      document.getElementById('msg-text').value = acc.settings.message_text || '';
      document.getElementById('msg-delay').value = acc.settings.message_delay_sec ?? 5;
      document.getElementById('msg-repeat').value = acc.settings.message_repeat_count ?? 1;
      document.getElementById('msg-thread-id').value = acc.settings.single_group_thread_id || '';
    }
    document.getElementById('msg-single-target-wrap').classList.toggle(
      'hidden',
      document.getElementById('msg-mode').value !== 'message_single'
    );
    await Promise.all([loadTasks(true), loadOpHistory('message', 'msg-history-body', accId)]);
    renderLiveOpStatus('message', 'msg-live-status', accId);
  }

  document.getElementById('msg-account')?.addEventListener('change', (ev) => {
    state.selectedAccountId = Number(ev.target.value) || null;
    loadMessagingView();
  });
  document.getElementById('msg-mode')?.addEventListener('change', (ev) => {
    document.getElementById('msg-single-target-wrap').classList.toggle('hidden', ev.target.value !== 'message_single');
  });

  document.getElementById('btn-msg-start')?.addEventListener('click', async () => {
    const accId = activeSelectedId('msg-account');
    if (!accId) return toast('Select an account first.', 'warning');
    const taskType = document.getElementById('msg-mode').value;
    const body = {
      account_id: accId,
      task_type: taskType,
      message_text: document.getElementById('msg-text').value,
      delay_sec: Number(document.getElementById('msg-delay').value || 5),
      repeat_count: Number(document.getElementById('msg-repeat').value || 1),
    };
    const tid = document.getElementById('msg-thread-id').value.trim();
    if (taskType === 'message_single' && tid) body.thread_ids = [tid];
    const btn = document.getElementById('btn-msg-start');
    setBusy(btn, true, 'Starting...');
    const res = await api('/api/tasks/start', { method: 'POST', body });
    setBusy(btn, false);
    if (!res.ok) return toast(res.error || 'Failed to start messaging task.', 'error', 5000);
    toast(`Messaging task ${res.task.id} started.`, 'success');
    loadMessagingView();
  });

  document.getElementById('btn-msg-stop')?.addEventListener('click', async () => {
    const accId = activeSelectedId('msg-account');
    if (!accId) return;
    await loadTasks(true);
    const active = state.tasks.find(
      (t) => t.account_id === accId && t.task_type.startsWith('message_') && ['queued', 'running', 'paused_cooldown', 'waiting_schedule'].includes(t.status)
    );
    if (!active) return toast('No active messaging task for this account.', 'info');
    await api(`/api/tasks/${active.id}/stop`, { method: 'POST' });
    toast(`Stop signal sent to ${active.id}.`, 'warning');
    loadMessagingView();
  });

  /* ---------- RENAME VIEW ---------- */
  async function loadRenameView() {
    syncAccountSelectors();
    const accId = activeSelectedId('ren-account');
    const acc = getAccount(accId);
    const noteEl = document.getElementById('rename-support-note');
    if (acc) {
      if (acc.integration_type === 'meta_graph') {
        noteEl.className = 'alert-banner warning';
        noteEl.textContent = "Note: Meta's official Instagram Graph API does not support renaming group threads. Attempting a rename task on this account will halt immediately with an explicit NOT_SUPPORTED error.";
        noteEl.classList.remove('hidden');
      } else {
        noteEl.classList.add('hidden');
      }
      if (acc.settings) {
        document.getElementById('ren-name').value = acc.settings.custom_group_name || '';
        document.getElementById('ren-delay').value = acc.settings.rename_delay_sec ?? 10;
        document.getElementById('ren-thread-id').value = acc.settings.single_group_thread_id || '';
      }
    }
    document.getElementById('ren-single-target-wrap').classList.toggle(
      'hidden',
      document.getElementById('ren-mode').value !== 'rename_single'
    );
    await Promise.all([loadTasks(true), loadOpHistory('rename', 'ren-history-body', accId)]);
    renderLiveOpStatus('rename', 'ren-live-status', accId);
  }

  document.getElementById('ren-account')?.addEventListener('change', (ev) => {
    state.selectedAccountId = Number(ev.target.value) || null;
    loadRenameView();
  });
  document.getElementById('ren-mode')?.addEventListener('change', (ev) => {
    document.getElementById('ren-single-target-wrap').classList.toggle('hidden', ev.target.value !== 'rename_single');
  });

  document.getElementById('btn-ren-start')?.addEventListener('click', async () => {
    const accId = activeSelectedId('ren-account');
    if (!accId) return toast('Select an account first.', 'warning');
    const taskType = document.getElementById('ren-mode').value;
    const body = {
      account_id: accId,
      task_type: taskType,
      custom_group_name: document.getElementById('ren-name').value.trim(),
      delay_sec: Number(document.getElementById('ren-delay').value || 10),
    };
    const tid = document.getElementById('ren-thread-id').value.trim();
    if (taskType === 'rename_single' && tid) body.thread_ids = [tid];
    const btn = document.getElementById('btn-ren-start');
    setBusy(btn, true, 'Starting...');
    const res = await api('/api/tasks/start', { method: 'POST', body });
    setBusy(btn, false);
    if (!res.ok) return toast(res.error || 'Failed to start rename task.', 'error', 5000);
    toast(`Rename task ${res.task.id} started.`, 'success');
    loadRenameView();
  });

  document.getElementById('btn-ren-stop')?.addEventListener('click', async () => {
    const accId = activeSelectedId('ren-account');
    if (!accId) return;
    await loadTasks(true);
    const active = state.tasks.find(
      (t) => t.account_id === accId && t.task_type.startsWith('rename_') && ['queued', 'running', 'paused_cooldown', 'waiting_schedule'].includes(t.status)
    );
    if (!active) return toast('No active rename task for this account.', 'info');
    await api(`/api/tasks/${active.id}/stop`, { method: 'POST' });
    toast(`Stop signal sent to ${active.id}.`, 'warning');
    loadRenameView();
  });

  function renderLiveOpStatus(prefix, containerId, accId) {
    const el = document.getElementById(containerId);
    if (!el) return;
    const match = state.tasks.find(
      (t) => (!accId || t.account_id === accId) && t.task_type.startsWith(`${prefix}_`)
    );
    if (!match) {
      el.innerHTML = '<div class="empty-state">No task recorded yet for this account.</div>';
      return;
    }
    el.innerHTML = `
      <div class="live-stat-grid">
        <div class="live-stat-box"><span>Success</span><strong class="text-emerald">${match.success_count}</strong></div>
        <div class="live-stat-box"><span>Failed</span><strong class="text-rose">${match.failure_count}</strong></div>
        <div class="live-stat-box"><span>Planned</span><strong>${match.total_planned}</strong></div>
      </div>
      <div class="info-card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
          <strong class="mono">${esc(match.id)}</strong>
          ${statusBadge(match.status)}
        </div>
        <div class="muted">${esc(match.status_note || match.task_type)}</div>
        ${match.last_error ? `<div class="form-alert" style="margin-top:10px;">${esc(match.last_error)}</div>` : ''}
      </div>`;
  }

  async function loadOpHistory(opType, containerId, accId) {
    const qs = `?operation_type=${opType}${accId ? `&account_id=${accId}` : ''}&limit=25`;
    const res = await api(`/api/history${qs}`);
    const el = document.getElementById(containerId);
    if (!el || !res.ok) return;
    const rows = res.history || [];
    if (!rows.length) {
      el.innerHTML = '<div class="empty-state">No operation history yet.</div>';
      return;
    }
    el.innerHTML = renderHistoryTable(rows);
  }

  function renderHistoryTable(rows) {
    return `
      <div class="table-wrap"><table>
        <thead><tr><th>Time</th><th>Account</th><th>Type</th><th>Group</th><th>Preview</th><th>Status</th><th>Error</th></tr></thead>
        <tbody>
          ${rows.map((r) => `
            <tr>
              <td class="muted">${formatTime(r.created_at)}</td>
              <td>@${esc(r.account_username)}</td>
              <td><span class="badge badge-slate">${esc(r.operation_type)}</span></td>
              <td class="mono">${esc(r.group_name || r.thread_id)}</td>
              <td>${esc(r.content_preview)}</td>
              <td>${statusBadge(r.status)}</td>
              <td class="muted">${esc(r.error_message || (r.http_status ? `HTTP ${r.http_status}` : '—'))}</td>
            </tr>`).join('')}
        </tbody>
      </table></div>`;
  }

  /* ---------- TASKS VIEW ---------- */
  async function loadTasks(silent = false) {
    const res = await api('/api/tasks?limit=100');
    if (!res.ok) return;
    state.tasks = res.tasks || [];
    const activeCount = state.tasks.filter((t) =>
      ['queued', 'running', 'paused_cooldown', 'waiting_schedule', 'stopping'].includes(t.status)
    ).length;
    document.getElementById('nav-badge-tasks').textContent = String(activeCount);
    if (silent && state.currentView !== 'tasks') return;

    const el = document.getElementById('tasks-table-body');
    if (!el) return;
    if (!state.tasks.length) {
      el.innerHTML = '<div class="empty-state">No tasks created yet.</div>';
      return;
    }
    el.innerHTML = `
      <div class="table-wrap"><table>
        <thead><tr><th>Task ID</th><th>Account</th><th>Type</th><th>Groups</th><th>Status</th><th>OK / Fail</th><th>Started</th><th>Stopped</th><th>Action</th></tr></thead>
        <tbody>
          ${state.tasks.map((t) => {
            const isActive = ['queued', 'running', 'paused_cooldown', 'waiting_schedule'].includes(t.status);
            return `
            <tr>
              <td class="mono"><strong>${esc(t.id)}</strong></td>
              <td>@${esc(t.account_username)}</td>
              <td><span class="mono">${esc(t.task_type)}</span></td>
              <td class="mono">${t.target_count}</td>
              <td>${statusBadge(t.status)}${t.last_error ? `<div class="muted text-rose" style="max-width:220px;font-size:11px;">${esc(t.last_error)}</div>` : ''}</td>
              <td class="mono"><span class="text-emerald">${t.success_count}</span> / <span class="text-rose">${t.failure_count}</span></td>
              <td class="muted">${formatTime(t.started_at)}</td>
              <td class="muted">${formatTime(t.stopped_at)}</td>
              <td>${isActive ? `<button class="btn btn-danger-outline btn-xs" data-stop-task="${esc(t.id)}">Stop</button>` : '<span class="muted">—</span>'}</td>
            </tr>`;
          }).join('')}
        </tbody>
      </table></div>`;
  }

  async function stopAllTasks() {
    const res = await api('/api/tasks/stop-all', { method: 'POST' });
    if (res.ok) toast(`Stop All sent (${res.stopped_count} task(s)).`, 'warning');
    else toast(res.error || 'Stop All failed.', 'error');
    loadTasks();
  }
  document.getElementById('btn-refresh-tasks')?.addEventListener('click', () => loadTasks());
  document.getElementById('btn-global-stop-all')?.addEventListener('click', stopAllTasks);
  document.getElementById('btn-tasks-stop-all')?.addEventListener('click', stopAllTasks);

  /* ---------- HISTORY VIEW ---------- */
  async function loadHistory() {
    const params = new URLSearchParams();
    const acc = document.getElementById('hist-account').value;
    const type = document.getElementById('hist-type').value;
    const st = document.getElementById('hist-status').value;
    if (acc) params.set('account_id', acc);
    if (type) params.set('operation_type', type);
    if (st) params.set('status', st);
    params.set('limit', '150');
    const res = await api(`/api/history?${params.toString()}`);
    const el = document.getElementById('history-table-body');
    if (!el || !res.ok) return;
    el.innerHTML = (res.history || []).length ? renderHistoryTable(res.history) : '<div class="empty-state">No matching history records found.</div>';
  }
  document.getElementById('btn-refresh-history')?.addEventListener('click', loadHistory);

  /* ---------- INTEGRATIONS VIEW ---------- */
  async function loadIntegrations() {
    const res = await api('/api/integrations/status');
    const el = document.getElementById('integrations-matrix-body');
    if (!el || !res.ok) return;
    const items = res.integrations || [];
    const tick = (v) => (v ? '<span class="text-emerald">✓</span>' : '<span class="muted">—</span>');
    el.innerHTML = `
      <div class="table-wrap"><table>
        <thead><tr><th>Integration</th><th>Category</th><th>Runtime</th><th>Session</th><th>Fetch GC</th><th>Send Msg</th><th>Rename</th><th>Notes</th></tr></thead>
        <tbody>
          ${items.map((i) => `
            <tr>
              <td><strong>${esc(i.name)}</strong><div class="muted">${esc(i.availability_note)}</div></td>
              <td><span class="badge badge-slate">${esc(i.category)}</span></td>
              <td>${i.available ? '<span class="badge badge-emerald">Available</span>' : '<span class="badge badge-amber">Unavailable</span>'}</td>
              <td>${tick(i.supports_validate_session)}</td>
              <td>${tick(i.supports_fetch_groups)}</td>
              <td>${tick(i.supports_send_message)}</td>
              <td>${tick(i.supports_rename_group)}</td>
              <td class="muted" style="max-width:300px;">${esc(i.notes)}</td>
            </tr>`).join('')}
        </tbody>
      </table></div>`;
  }

  /* ---------- BOOT ---------- */
  function scheduleRefresh() {
    if (state.refreshTimer) return;
    state.refreshTimer = window.setTimeout(async () => {
      state.refreshTimer = null;
      if (state.currentView === 'overview') await refreshOverview();
      else if (state.currentView === 'tasks') await loadTasks();
      else if (state.currentView === 'messaging') {
        await loadTasks(true);
        renderLiveOpStatus('message', 'msg-live-status', activeSelectedId('msg-account'));
        await loadOpHistory('message', 'msg-history-body', activeSelectedId('msg-account'));
      } else if (state.currentView === 'rename') {
        await loadTasks(true);
        renderLiveOpStatus('rename', 'ren-live-status', activeSelectedId('ren-account'));
        await loadOpHistory('rename', 'ren-history-body', activeSelectedId('ren-account'));
      }
    }, 650);
  }

  async function init() {
    await fetchAccounts();
    openView(state.currentView, { accountId: state.selectedAccountId });
    SCAR.console.start((ev) => {
      if (['task', 'message', 'rename', 'account', 'auth', 'cooldown'].includes(ev.category)) {
        scheduleRefresh();
      }
    });
    // Light periodic refresh for task counters/stats
    window.setInterval(() => {
      if (['overview', 'tasks', 'messaging', 'rename'].includes(state.currentView)) {
        scheduleRefresh();
      }
    }, 6000);
  }

  init();
})();
