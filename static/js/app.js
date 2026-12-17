/* ScrapeFlow Shared Frontend Helpers */

window.ScrapeFlow = (() => {
  const THEME_KEY = 'scrapeflow_theme';
  const SIDEBAR_KEY = 'scrapeflow_sidebar_collapsed';

  function applyTheme(theme) {
    const clean = theme === 'dark' ? 'dark' : 'light';
    document.documentElement.setAttribute('data-theme', clean);
    localStorage.setItem(THEME_KEY, clean);
    const icon = document.getElementById('themeToggleIcon');
    if (icon) {
      icon.setAttribute('data-lucide', clean === 'dark' ? 'sun' : 'moon');
      if (window.lucide) window.lucide.createIcons();
    }
    window.dispatchEvent(new CustomEvent('scrapeflow:theme-changed', { detail: { theme: clean } }));
  }

  function toggleTheme() {
    const current = document.documentElement.getAttribute('data-theme') || 'light';
    const next = current === 'dark' ? 'light' : 'dark';
    applyTheme(next);
    fetch('/api/settings', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ theme: next }),
    }).catch(() => {});
  }

  function initLayout() {
    const savedTheme = localStorage.getItem(THEME_KEY) || 'light';
    applyTheme(savedTheme);

    if (localStorage.getItem(SIDEBAR_KEY) === 'true' && window.innerWidth >= 992) {
      document.body.classList.add('sidebar-collapsed');
    }

    const toggleBtn = document.getElementById('sidebarToggleBtn');
    const backdrop = document.getElementById('mobileBackdrop');

    if (toggleBtn) {
      toggleBtn.addEventListener('click', () => {
        if (window.innerWidth < 992) {
          document.body.classList.toggle('sidebar-mobile-open');
        } else {
          document.body.classList.toggle('sidebar-collapsed');
          localStorage.setItem(SIDEBAR_KEY, document.body.classList.contains('sidebar-collapsed'));
        }
      });
    }

    if (backdrop) {
      backdrop.addEventListener('click', () => {
        document.body.classList.remove('sidebar-mobile-open');
      });
    }

    const themeBtn = document.getElementById('themeToggleBtn');
    if (themeBtn) {
      themeBtn.addEventListener('click', toggleTheme);
    }

    if (window.lucide) {
      window.lucide.createIcons();
    }

    updateLiveHeaderClock();
    setInterval(updateLiveHeaderClock, 1000);
    refreshBrokerPill();
    setInterval(refreshBrokerPill, 15000);
  }

  function updateLiveHeaderClock() {
    const clockEl = document.getElementById('istClock');
    if (!clockEl) return;
    try {
      const nowStr = new Intl.DateTimeFormat('en-IN', {
        timeZone: 'Asia/Kolkata',
        day: '2-digit',
        month: 'short',
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
        hour12: true,
      }).format(new Date());
      clockEl.textContent = `${nowStr} IST`;
    } catch {
      clockEl.textContent = 'IST';
    }
  }

  async function refreshBrokerPill() {
    const pill = document.getElementById('brokerStatusPill');
    if (!pill) return;
    try {
      const res = await fetch('/api/dashboard');
      if (!res.ok) return;
      const data = await res.json();
      if (data.redis_connected) {
        pill.className = 'sf-badge sf-badge-success';
        pill.textContent = 'Redis / Celery Online';
      } else {
        pill.className = 'sf-badge sf-badge-warning';
        pill.textContent = 'Redis Offline (Local Mode)';
      }
    } catch {
      pill.className = 'sf-badge sf-badge-neutral';
      pill.textContent = 'Status Unknown';
    }
  }

  async function apiFetch(url, options = {}) {
    const config = {
      headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
      ...options,
    };
    const res = await fetch(url, config);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.error || data.message || `Request failed (${res.status})`);
    }
    return data;
  }

  function showToast(message, type = 'info') {
    const container = document.getElementById('toastContainer');
    if (!container) return;

    const variantMap = {
      success: 'text-bg-success',
      error: 'text-bg-danger',
      warning: 'text-bg-warning',
      info: 'text-bg-primary',
    };
    const toastEl = document.createElement('div');
    toastEl.className = `toast align-items-center ${variantMap[type] || 'text-bg-primary'} border-0`;
    toastEl.setAttribute('role', 'alert');
    toastEl.innerHTML = `
      <div class="d-flex">
        <div class="toast-body">${escapeHtml(message)}</div>
        <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast" aria-label="Close"></button>
      </div>
    `;
    container.appendChild(toastEl);
    const bsToast = new bootstrap.Toast(toastEl, { delay: 3800 });
    bsToast.show();
    toastEl.addEventListener('hidden.bs.toast', () => toastEl.remove());
  }

  function showConfirmModal({ title = 'Confirm Action', message = 'Are you sure?', confirmLabel = 'Confirm', confirmClass = 'btn-danger', onConfirm }) {
    const modalEl = document.getElementById('confirmModal');
    if (!modalEl) return;
    document.getElementById('confirmModalTitle').textContent = title;
    document.getElementById('confirmModalBody').textContent = message;
    const okBtn = document.getElementById('confirmModalOkBtn');
    okBtn.textContent = confirmLabel;
    okBtn.className = `btn ${confirmClass}`;

    const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
    const handler = async () => {
      okBtn.removeEventListener('click', handler);
      modal.hide();
      if (typeof onConfirm === 'function') {
        await onConfirm();
      }
    };
    okBtn.replaceWith(okBtn.cloneNode(true));
    const freshOkBtn = document.getElementById('confirmModalOkBtn');
    freshOkBtn.addEventListener('click', handler);
    modal.show();
  }

  function escapeHtml(text) {
    if (text === null || text === undefined) return '';
    return String(text)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function renderStatusBadge(status) {
    const s = (status || 'idle').toLowerCase();
    const map = {
      completed: ['sf-badge-success', 'Completed'],
      success: ['sf-badge-success', 'Success'],
      active: ['sf-badge-success', 'Active'],
      new: ['sf-badge-success', 'New'],
      running: ['sf-badge-info', 'Running'],
      updated: ['sf-badge-warning', 'Updated'],
      paused: ['sf-badge-warning', 'Paused'],
      failed: ['sf-badge-danger', 'Failed'],
      idle: ['sf-badge-neutral', 'Idle'],
      unchanged: ['sf-badge-neutral', 'Unchanged'],
    };
    const [cls, label] = map[s] || ['sf-badge-neutral', s];
    return `<span class="sf-badge ${cls}">${escapeHtml(label)}</span>`;
  }

  document.addEventListener('DOMContentLoaded', initLayout);

  return {
    apiFetch,
    showToast,
    showConfirmModal,
    escapeHtml,
    renderStatusBadge,
    applyTheme,
  };
})();
