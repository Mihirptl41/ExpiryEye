/**
 * ExpiryEye – Smart Expiry Date Manager
 * Vanilla JavaScript frontend connected to Flask REST API + SQLite.
 */

(function () {
  "use strict";

  // -------------------------------------------------------------------------
  // Bootstrapped State
  // -------------------------------------------------------------------------
  const bootstrapEl = document.getElementById("initialState");
  const initialState = bootstrapEl ? JSON.parse(bootstrapEl.textContent) : {};

  const state = {
    activeSection: initialState.initialSection || "dashboard",
    today: initialState.today || getLocalTodayIso(),
    categories: initialState.categories || [],
    settings: initialState.settings || {
      reminder_days: 7,
      notify_expired: true,
      notify_today: true,
      notify_soon: true,
      default_view: "table",
      default_sort: "expiry_asc",
      date_format: "medium",
      owner_name: "",
    },
    dashboard: initialState.dashboard || null,
    products: initialState.products || [],
    filteredProducts: initialState.products || [],
    notifications: initialState.notifications || { items: [], count: 0, dismissed_count: 0, counts: {} },
    filters: {
      search: "",
      category: "all",
      status: "all",
      sort: (initialState.settings && initialState.settings.default_sort) || "expiry_asc",
    },
    layoutView: (initialState.settings && initialState.settings.default_view) || "table",
    pendingConfirm: null,
  };

  const SECTION_META = {
    dashboard: {
      title: "Dashboard",
      path: "/",
      subtitle: () =>
        state.settings.owner_name
          ? `Welcome back, ${state.settings.owner_name} — here's your expiry overview`
          : "Track expiry dates and stay ahead of waste",
    },
    products: {
      title: "My Products",
      path: "/products",
      subtitle: () => "Search, filter, sort, and manage all tracked items",
    },
    add: {
      title: "Add Product",
      path: "/add",
      subtitle: () => "Add an item to start monitoring its expiry date automatically",
    },
    scan: {
      title: "Smart Scan",
      path: "/scan",
      subtitle: () => "Scan a product label using OCR, review extracted dates, and save safely",
    },
    notifications: {
      title: "Notifications",
      path: "/notifications",
      subtitle: () => "Stay on top of expired and upcoming items",
    },
    settings: {
      title: "Settings",
      path: "/settings",
      subtitle: () => "Manage reminder windows, layout defaults, and data backup",
    },
  };

  // Inline SVG Icons (no external dependency needed)
  const ICONS = {
    edit: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 1 1 3 3L7 19l-4 1 1-4Z"/></svg>',
    trash: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/></svg>',
    check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>',
    alert: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="12" x2="12" y1="8" y2="12"/><line x1="12" x2="12.01" y1="16" y2="16"/></svg>',
    warning: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><line x1="12" x2="12" y1="9" y2="13"/><line x1="12" x2="12.01" y1="17" y2="17"/></svg>',
    calendar: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="18" x="3" y="4" rx="2"/><line x1="16" x2="16" y1="2" y2="6"/><line x1="8" x2="8" y1="2" y2="6"/><line x1="3" x2="21" y1="10" y2="10"/></svg>',
    bell: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/></svg>',
    close: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg>',
  };

  // -------------------------------------------------------------------------
  // Timezone-Safe Date Helpers (never use new Date("YYYY-MM-DD"))
  // -------------------------------------------------------------------------
  function getLocalTodayIso() {
    const now = new Date();
    const y = now.getFullYear();
    const m = String(now.getMonth() + 1).padStart(2, "0");
    const d = String(now.getDate()).padStart(2, "0");
    return `${y}-${m}-${d}`;
  }

  function parseIsoParts(iso) {
    if (!iso || typeof iso !== "string") return null;
    const match = iso.trim().match(/^(\d{4})-(\d{2})-(\d{2})$/);
    if (!match) return null;
    const year = Number(match[1]);
    const month = Number(match[2]);
    const day = Number(match[3]);
    const test = new Date(year, month - 1, day);
    if (
      test.getFullYear() !== year ||
      test.getMonth() !== month - 1 ||
      test.getDate() !== day
    ) {
      return null;
    }
    return { year, month, day };
  }

  function daysBetweenIso(fromIso, toIso) {
    const a = parseIsoParts(fromIso);
    const b = parseIsoParts(toIso);
    if (!a || !b) return null;
    const utcA = Date.UTC(a.year, a.month - 1, a.day);
    const utcB = Date.UTC(b.year, b.month - 1, b.day);
    return Math.round((utcB - utcA) / 86400000);
  }

  const MONTH_NAMES = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
  ];

  function formatDisplayDate(iso) {
    const parts = parseIsoParts(iso);
    if (!parts) return iso || "—";
    const fmt = state.settings.date_format || "medium";
    const dd = String(parts.day).padStart(2, "0");
    const mm = String(parts.month).padStart(2, "0");
    if (fmt === "iso") return `${parts.year}-${mm}-${dd}`;
    if (fmt === "dmy") return `${dd}/${mm}/${parts.year}`;
    return `${MONTH_NAMES[parts.month - 1]} ${parts.day}, ${parts.year}`;
  }

  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  // -------------------------------------------------------------------------
  // API Helper
  // -------------------------------------------------------------------------
  async function apiFetch(url, options = {}) {
    const opts = {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    };
    const res = await fetch(url, opts);
    let data = {};
    try {
      data = await res.json();
    } catch (_err) {
      data = {};
    }
    if (!res.ok) {
      const error = new Error(data.error || "Request failed. Please try again.");
      error.status = res.status;
      error.errors = data.errors || {};
      throw error;
    }
    return data;
  }

  // -------------------------------------------------------------------------
  // Toast Notifications
  // -------------------------------------------------------------------------
  function showToast(message, type = "success") {
    const container = document.getElementById("toastContainer");
    if (!container) return;

    const toast = document.createElement("div");
    toast.className = `toast is-${type}`;
    const icon = type === "error" ? ICONS.alert : type === "warning" ? ICONS.warning : ICONS.check;
    toast.innerHTML = `${icon}<span>${escapeHtml(message)}</span>`;
    container.appendChild(toast);

    setTimeout(() => {
      toast.style.opacity = "0";
      toast.style.transform = "translateX(16px)";
      toast.style.transition = "opacity 180ms ease, transform 180ms ease";
      setTimeout(() => toast.remove(), 200);
    }, 3400);
  }

  // -------------------------------------------------------------------------
  // Navigation & Responsive Sidebar
  // -------------------------------------------------------------------------
  function setSidebarOpen(open) {
    const sidebar = document.getElementById("sidebar");
    const overlay = document.getElementById("sidebarOverlay");
    if (!sidebar || !overlay) return;
    sidebar.classList.toggle("is-open", open);
    overlay.classList.toggle("is-visible", open);
  }

  function navigateTo(section, options = {}) {
    if (!SECTION_META[section]) section = "dashboard";
    state.activeSection = section;

    document.querySelectorAll(".view-section").forEach((sec) => {
      sec.classList.toggle("is-active", sec.dataset.section === section);
    });

    document.querySelectorAll(".sidebar-nav .nav-item").forEach((link) => {
      link.classList.toggle("is-active", link.dataset.nav === section);
    });

    updateHeaderMeta();
    setSidebarOpen(false);

    if (!options.skipHistory && window.location.pathname !== SECTION_META[section].path) {
      window.history.pushState({ section }, "", SECTION_META[section].path);
    }

    if (section === "products" && options.refreshProducts) {
      loadFilteredProducts();
    } else if (section === "dashboard") {
      renderDashboard();
    } else if (section === "notifications") {
      renderNotifications();
    } else if (section === "settings") {
      populateSettingsForm();
    } else if (section === "scan") {
      checkScanStatus();
      updateExpiryPreview("scanExpiryDate", "scanExpiryPreview");
    } else if (section === "add") {
      updateExpiryPreview("addExpiryDate", "addExpiryPreview");
      const nameInput = document.getElementById("addName");
      if (nameInput && !options.skipFocus) {
        setTimeout(() => nameInput.focus(), 60);
      }
    }

    if (section !== "scan") {
      stopCameraStream();
    }

    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function updateHeaderMeta() {
    const meta = SECTION_META[state.activeSection] || SECTION_META.dashboard;
    document.getElementById("pageTitle").textContent = meta.title;
    document.getElementById("pageSubtitle").textContent = meta.subtitle();
    document.getElementById("topbarDate").textContent = formatDisplayDate(state.today);
    const remDays = Number(state.settings.reminder_days || 7);
    document.getElementById("sidebarReminderDays").textContent = remDays;
    const remUnitEl = document.getElementById("sidebarReminderUnit");
    if (remUnitEl) remUnitEl.textContent = remDays === 1 ? "day" : "days";
  }

  // -------------------------------------------------------------------------
  // Data Refresh (Single source of truth from Flask + SQLite)
  // -------------------------------------------------------------------------
  async function refreshAllData() {
    const [dashboard, productsRes, notifications] = await Promise.all([
      apiFetch("/api/dashboard"),
      fetchFilteredProductsRaw(),
      apiFetch("/api/notifications"),
    ]);

    state.today = dashboard.today || state.today;
    state.dashboard = dashboard;
    state.filteredProducts = productsRes.items || [];
    state.notifications = notifications;

    updateBadges();
    updateHeaderMeta();
    renderDashboard();
    renderProducts();
    renderNotifications();
  }

  async function fetchFilteredProductsRaw() {
    const params = new URLSearchParams();
    if (state.filters.search.trim()) params.set("search", state.filters.search.trim());
    if (state.filters.category !== "all") params.set("category", state.filters.category);
    if (state.filters.status !== "all") params.set("status", state.filters.status);
    params.set("sort", state.filters.sort || state.settings.default_sort);
    return apiFetch(`/api/products?${params.toString()}`);
  }

  async function loadFilteredProducts() {
    try {
      const res = await fetchFilteredProductsRaw();
      state.filteredProducts = res.items || [];
      renderProducts();
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function updateBadges() {
    const total = state.dashboard ? state.dashboard.stats.total : state.products.length;
    const notifCount = state.notifications ? state.notifications.count : 0;

    document.getElementById("sidebarProductsCount").textContent = total;

    const sidebarBadge = document.getElementById("sidebarNotifBadge");
    const topbarBadge = document.getElementById("topbarNotifBadge");
    [sidebarBadge, topbarBadge].forEach((badge) => {
      if (!badge) return;
      badge.textContent = notifCount > 99 ? "99+" : String(notifCount);
      badge.classList.toggle("is-hidden", notifCount === 0);
    });
  }

  // -------------------------------------------------------------------------
  // Render Helpers
  // -------------------------------------------------------------------------
  function renderStatusBadge(status, label) {
    return `<span class="badge badge-${escapeHtml(status)}"><span class="dot"></span>${escapeHtml(label)}</span>`;
  }

  function renderDashboard() {
    const dash = state.dashboard;
    if (!dash) return;

    const stats = dash.stats;
    const reminderDays = dash.reminder_days || state.settings.reminder_days;

    document.getElementById("statTotal").textContent = stats.total;
    document.getElementById("statExpired").textContent = stats.expired;
    document.getElementById("statToday").textContent = stats.today;
    document.getElementById("statSoon").textContent = stats.soon;
    document.getElementById("statSafe").textContent = stats.safe;
    document.getElementById("statSoonMeta").textContent =
      reminderDays === 1 ? "1 day remaining" : `Within 1–${reminderDays} days`;
    document.getElementById("statSafeMeta").textContent = `More than ${reminderDays} days left`;

    // Sync Add Product legend text with current reminder window
    const legendSoon = document.getElementById("legendSoonText");
    const legendSafe = document.getElementById("legendSafeText");
    if (legendSoon) legendSoon.textContent = reminderDays === 1 ? "1 day left" : `1–${reminderDays} days left`;
    if (legendSafe) legendSafe.textContent = `More than ${reminderDays} days left`;

    const isEmpty = stats.total === 0;
    document.getElementById("dashboardEmpty").classList.toggle("is-hidden", !isEmpty);
    document.getElementById("dashboardContent").classList.toggle("is-hidden", isEmpty);
    if (isEmpty) return;

    // Expiring Today Banner
    const todayBanner = document.getElementById("expiringTodayBanner");
    const todayList = document.getElementById("expiringTodayList");
    if (dash.expiring_today && dash.expiring_today.length > 0) {
      todayBanner.classList.remove("is-hidden");
      const count = dash.expiring_today.length;
      document.getElementById("todayBannerTitle").textContent =
        count === 1 ? "1 product expires today" : `${count} products expire today`;
      todayList.innerHTML = dash.expiring_today
        .map(
          (item) =>
            `<button type="button" class="today-chip" data-edit-id="${item.id}">${escapeHtml(item.name)}</button>`
        )
        .join("");
    } else {
      todayBanner.classList.add("is-hidden");
    }

    // Upcoming Expiries
    const upcomingEl = document.getElementById("upcomingList");
    if (!dash.upcoming || dash.upcoming.length === 0) {
      upcomingEl.innerHTML = `<div class="inline-empty">No upcoming future expiries. All tracked items have already expired.</div>`;
    } else {
      upcomingEl.innerHTML = dash.upcoming
        .map(
          (item) => `
          <div class="upcoming-row">
            <div class="upcoming-main">
              <div class="upcoming-name">${escapeHtml(item.name)}</div>
              <div class="upcoming-sub">
                <span>${escapeHtml(item.category)}</span>
                <span>•</span>
                <span>${escapeHtml(formatDisplayDate(item.expiry_date))}</span>
                ${item.quantity ? `<span>• ${escapeHtml(item.quantity)}</span>` : ""}
              </div>
            </div>
            <div class="upcoming-right">
              <span class="days-pill days-${escapeHtml(item.status)}">${escapeHtml(item.days_label)}</span>
              ${renderStatusBadge(item.status, item.status_label)}
            </div>
          </div>`
        )
        .join("");
    }

    // Category-wise Overview
    const catEl = document.getElementById("categoryOverview");
    const total = stats.total || 1;
    catEl.innerHTML = (dash.categories || [])
      .map((cat) => {
        const expW = (cat.expired / total) * 100;
        const todW = (cat.today / total) * 100;
        const soonW = (cat.soon / total) * 100;
        const safeW = (cat.safe / total) * 100;
        return `
        <div class="cat-row" data-jump-category="${escapeHtml(cat.category)}">
          <div class="cat-row-top">
            <span class="cat-row-name">${escapeHtml(cat.category)}</span>
            <span class="cat-row-count">${cat.total} ${cat.total === 1 ? "item" : "items"}</span>
          </div>
          <div class="cat-bar-track" title="Expired: ${cat.expired}, Today: ${cat.today}, Soon: ${cat.soon}, Safe: ${cat.safe}">
            ${expW ? `<div class="cat-bar-seg-expired" style="width:${expW}%"></div>` : ""}
            ${todW ? `<div class="cat-bar-seg-today" style="width:${todW}%"></div>` : ""}
            ${soonW ? `<div class="cat-bar-seg-soon" style="width:${soonW}%"></div>` : ""}
            ${safeW ? `<div class="cat-bar-seg-safe" style="width:${safeW}%"></div>` : ""}
          </div>
        </div>`;
      })
      .join("");

    // Recently Added
    const recentEl = document.getElementById("recentlyAddedList");
    if (!dash.recently_added || dash.recently_added.length === 0) {
      recentEl.innerHTML = `<div class="inline-empty">No recently added items.</div>`;
    } else {
      recentEl.innerHTML = dash.recently_added
        .map(
          (item) => `
          <div class="recent-card">
            <div class="recent-card-top">
              <div class="recent-name" title="${escapeHtml(item.name)}">${escapeHtml(item.name)}</div>
              ${renderStatusBadge(item.status, item.status_label)}
            </div>
            <div class="recent-meta">
              <span>${escapeHtml(item.category)}</span>
              <span class="date-cell">${escapeHtml(formatDisplayDate(item.expiry_date))}</span>
            </div>
          </div>`
        )
        .join("");
    }
  }

  function renderProducts() {
    const items = state.filteredProducts || [];
    const totalInDb = state.dashboard ? state.dashboard.stats.total : items.length;
    const hasFilters =
      state.filters.search.trim() !== "" ||
      state.filters.category !== "all" ||
      state.filters.status !== "all";

    // Sync control UI
    document.getElementById("categoryFilter").value = state.filters.category;
    document.getElementById("statusFilter").value = state.filters.status;
    document.getElementById("sortSelect").value = state.filters.sort;
    document.getElementById("searchClearBtn").classList.toggle("is-hidden", !state.filters.search.trim());
    document.getElementById("resetFiltersBtn").classList.toggle("is-hidden", !hasFilters);

    document.querySelectorAll("[data-status-chip]").forEach((chip) => {
      chip.classList.toggle("is-active", chip.dataset.statusChip === state.filters.status);
    });

    document.getElementById("viewTableBtn").classList.toggle("is-active", state.layoutView === "table");
    document.getElementById("viewGridBtn").classList.toggle("is-active", state.layoutView === "grid");

    const countLabel = items.length === 1 ? "1 product" : `${items.length} products`;
    document.getElementById("productsResultCount").textContent = hasFilters
      ? `${countLabel} (filtered from ${totalInDb})`
      : countLabel;

    const tableWrap = document.getElementById("productsTableWrap");
    const gridWrap = document.getElementById("productsGridWrap");
    const emptyEl = document.getElementById("productsEmptyState");

    if (items.length === 0) {
      tableWrap.classList.add("is-hidden");
      gridWrap.classList.add("is-hidden");
      emptyEl.classList.remove("is-hidden");

      if (totalInDb === 0) {
        document.getElementById("productsEmptyTitle").textContent = "No products yet";
        document.getElementById("productsEmptyText").textContent =
          "Add your first item to start tracking expiry dates effortlessly.";
        document.getElementById("productsEmptyAddBtn").classList.remove("is-hidden");
        document.getElementById("productsEmptyResetBtn").classList.add("is-hidden");
      } else {
        document.getElementById("productsEmptyTitle").textContent = "No matching products";
        document.getElementById("productsEmptyText").textContent =
          "Try adjusting your search query or clearing your active filters.";
        document.getElementById("productsEmptyAddBtn").classList.add("is-hidden");
        document.getElementById("productsEmptyResetBtn").classList.remove("is-hidden");
      }
      return;
    }

    emptyEl.classList.add("is-hidden");
    const isTable = state.layoutView === "table";
    tableWrap.classList.toggle("is-hidden", !isTable);
    gridWrap.classList.toggle("is-hidden", isTable);

    // Table View
    const tbody = document.getElementById("productsTableBody");
    tbody.innerHTML = items
      .map((item) => {
        const subParts = [];
        if (item.quantity) subParts.push(item.quantity);
        if (item.mfg_date) subParts.push(`MFG ${formatDisplayDate(item.mfg_date)}`);
        if (item.best_before) subParts.push(item.best_before);
        if (item.notes) subParts.push(item.notes);
        return `
        <tr>
          <td>
            <div class="prod-name-cell">${escapeHtml(item.name)}</div>
            ${subParts.length ? `<div class="prod-sub-cell" title="${escapeHtml(subParts.join(" — "))}">${escapeHtml(subParts.join(" • "))}</div>` : ""}
          </td>
          <td><span class="category-tag">${escapeHtml(item.category)}</span></td>
          <td class="date-cell">${escapeHtml(formatDisplayDate(item.expiry_date))}</td>
          <td class="days-cell days-${escapeHtml(item.status)}">${escapeHtml(item.days_label)}</td>
          <td>${renderStatusBadge(item.status, item.status_label)}</td>
          <td class="td-actions">
            <button type="button" class="icon-btn" data-edit-id="${item.id}" title="Edit ${escapeHtml(item.name)}" aria-label="Edit ${escapeHtml(item.name)}">${ICONS.edit}</button>
            <button type="button" class="icon-btn danger" data-delete-id="${item.id}" data-delete-name="${escapeHtml(item.name)}" title="Delete ${escapeHtml(item.name)}" aria-label="Delete ${escapeHtml(item.name)}">${ICONS.trash}</button>
          </td>
        </tr>`;
      })
      .join("");

    // Grid View
    gridWrap.innerHTML = items
      .map(
        (item) => `
        <article class="product-card">
          <div class="pc-header">
            <h3 class="pc-title">${escapeHtml(item.name)}</h3>
            ${renderStatusBadge(item.status, item.status_label)}
          </div>
          <div class="pc-meta">
            <span class="category-tag">${escapeHtml(item.category)}</span>
            ${item.quantity ? `<span class="pc-qty">Qty: ${escapeHtml(item.quantity)}</span>` : ""}
          </div>
          <div class="pc-details">
            <div>
              <div class="pc-detail-label">Expiry Date</div>
              <div class="pc-detail-value">${escapeHtml(formatDisplayDate(item.expiry_date))}</div>
            </div>
            <div>
              <div class="pc-detail-label">Remaining</div>
              <div class="pc-detail-value days-${escapeHtml(item.status)}">${escapeHtml(item.days_label)}</div>
            </div>
          </div>
          ${item.notes ? `<p class="pc-notes">${escapeHtml(item.notes)}</p>` : ""}
          <div class="pc-footer">
            <span class="pc-purchase">${
              item.mfg_date
                ? `MFG ${escapeHtml(formatDisplayDate(item.mfg_date))}`
                : item.purchase_date
                ? `Bought ${escapeHtml(formatDisplayDate(item.purchase_date))}`
                : item.best_before
                ? escapeHtml(item.best_before)
                : "No extra dates"
            }</span>
            <div class="pc-actions">
              <button type="button" class="icon-btn" data-edit-id="${item.id}" title="Edit" aria-label="Edit ${escapeHtml(item.name)}">${ICONS.edit}</button>
              <button type="button" class="icon-btn danger" data-delete-id="${item.id}" data-delete-name="${escapeHtml(item.name)}" title="Delete" aria-label="Delete ${escapeHtml(item.name)}">${ICONS.trash}</button>
            </div>
          </div>
        </article>`
      )
      .join("");
  }

  function renderNotifications() {
    const data = state.notifications || { items: [], count: 0, dismissed_count: 0, counts: {} };
    const counts = data.counts || {};
    const reminderDays = data.reminder_days || state.settings.reminder_days;

    document.getElementById("notifSubtitle").textContent =
      `Showing expired items, items expiring today, and items expiring within ${reminderDays} ${reminderDays === 1 ? "day" : "days"}.`;

    document.getElementById("notifCountExpired").textContent = counts.expired || 0;
    document.getElementById("notifCountToday").textContent = counts.today || 0;
    document.getElementById("notifCountSoon").textContent = counts.soon || 0;

    const hasDismissed = (data.dismissed_count || 0) > 0;
    document.getElementById("dismissedNotifsCount").textContent = data.dismissed_count || 0;
    document.getElementById("restoreNotifsBtn").classList.toggle("is-hidden", !hasDismissed);
    document.getElementById("emptyRestoreNotifsBtn").classList.toggle("is-hidden", !hasDismissed);
    document.getElementById("dismissAllNotifsBtn").classList.toggle("is-hidden", data.items.length === 0);

    const listEl = document.getElementById("notificationsList");
    const emptyEl = document.getElementById("notificationsEmpty");
    const pillsEl = document.getElementById("notifSummaryPills");

    if (!data.items || data.items.length === 0) {
      listEl.innerHTML = "";
      emptyEl.classList.remove("is-hidden");
      pillsEl.classList.add("is-hidden");
      document.getElementById("notificationsEmptyText").textContent = hasDismissed
        ? `You have ${data.dismissed_count} dismissed ${data.dismissed_count === 1 ? "reminder" : "reminders"}. Restore them anytime below.`
        : "No active expiry reminders right now. Everything tracked is either safe or no products have been added yet.";
      return;
    }

    emptyEl.classList.add("is-hidden");
    pillsEl.classList.remove("is-hidden");

    listEl.innerHTML = data.items
      .map((item) => {
        const iconSvg =
          item.status === "expired"
            ? ICONS.alert
            : item.status === "today"
            ? ICONS.calendar
            : ICONS.warning;
        return `
        <article class="notif-item is-${escapeHtml(item.status)}">
          <div class="notif-icon icon-${escapeHtml(item.status)}">${iconSvg}</div>
          <div class="notif-body">
            <div class="notif-top">
              <span class="notif-title">${escapeHtml(item.title)}</span>
              ${renderStatusBadge(item.status, item.urgency_label)}
            </div>
            <p class="notif-message">${escapeHtml(item.message)}</p>
            <div class="notif-meta">
              <span>${escapeHtml(item.category)}</span>
              <span>•</span>
              <span>Expiry: ${escapeHtml(formatDisplayDate(item.expiry_date))}</span>
              ${item.quantity ? `<span>• Qty: ${escapeHtml(item.quantity)}</span>` : ""}
            </div>
          </div>
          <div class="notif-actions">
            <button type="button" class="btn btn-ghost btn-sm" data-edit-id="${item.product_id}">Edit</button>
            <button type="button" class="btn btn-secondary btn-sm" data-dismiss-id="${item.product_id}">Dismiss</button>
          </div>
        </article>`;
      })
      .join("");
  }

  // -------------------------------------------------------------------------
  // Form Validation & Live Expiry Preview
  // -------------------------------------------------------------------------
  function clearFormErrors(prefix) {
    document.querySelectorAll(`[id^="err-${prefix}-"]`).forEach((el) => {
      el.textContent = "";
      const group = el.closest(".form-group");
      if (group) group.classList.remove("has-error");
    });
  }

  function applyFormErrors(prefix, errors) {
    let firstInvalid = null;
    Object.entries(errors || {}).forEach(([field, msg]) => {
      const errEl = document.getElementById(`err-${prefix}-${field}`);
      if (errEl) {
        errEl.textContent = msg;
        const group = errEl.closest(".form-group");
        if (group) {
          group.classList.add("has-error");
          if (!firstInvalid) {
            firstInvalid = group.querySelector("input, select, textarea");
          }
        }
      }
    });
    if (firstInvalid) firstInvalid.focus();
  }

  function validateClientProduct(data) {
    const errors = {};
    if (!data.name) errors.name = "Product name is required.";
    else if (data.name.length > 120) errors.name = "Product name must be 120 characters or fewer.";

    if (!data.category) errors.category = "Please select a category.";

    if (!data.expiry_date) errors.expiry_date = "Expiry date is required.";
    else if (!parseIsoParts(data.expiry_date)) errors.expiry_date = "Enter a valid expiry date.";

    if (data.purchase_date) {
      if (!parseIsoParts(data.purchase_date)) {
        errors.purchase_date = "Enter a valid purchase date.";
      } else if (data.expiry_date && daysBetweenIso(data.purchase_date, data.expiry_date) < 0) {
        errors.purchase_date = "Purchase date cannot be after the expiry date.";
      }
    }

    if (data.mfg_date) {
      if (!parseIsoParts(data.mfg_date)) {
        errors.mfg_date = "Enter a valid manufacturing date.";
      } else if (data.expiry_date && daysBetweenIso(data.mfg_date, data.expiry_date) < 0) {
        errors.mfg_date = "Manufacturing date cannot be after the expiry date.";
      }
    }

    if (data.best_before && data.best_before.length > 120) {
      errors.best_before = "Best before info must be 120 characters or fewer.";
    }

    if (data.quantity && data.quantity.length > 60) {
      errors.quantity = "Quantity must be 60 characters or fewer.";
    }
    if (data.notes && data.notes.length > 500) {
      errors.notes = "Notes must be 500 characters or fewer.";
    }
    return errors;
  }

  function updateExpiryPreview(inputId, previewId) {
    const input = document.getElementById(inputId);
    const preview = document.getElementById(previewId);
    if (!input || !preview) return;
    const val = input.value;
    preview.className = "field-hint";
    if (!val) {
      preview.textContent = "Select a date to preview expiry status.";
      return;
    }
    const diff = daysBetweenIso(state.today, val);
    if (diff === null) {
      preview.textContent = "";
      return;
    }
    const windowDays = Number(state.settings.reminder_days || 7);
    if (diff < 0) {
      const overdue = Math.abs(diff);
      preview.textContent = `Status preview: Expired (${overdue} ${overdue === 1 ? "day" : "days"} ago)`;
      preview.classList.add("preview-expired");
    } else if (diff === 0) {
      preview.textContent = "Status preview: Expires Today";
      preview.classList.add("preview-today");
    } else if (diff <= windowDays) {
      preview.textContent = `Status preview: Expiring Soon (${diff} ${diff === 1 ? "day" : "days"} left)`;
      preview.classList.add("preview-soon");
    } else {
      preview.textContent = `Status preview: Safe (${diff} days left)`;
      preview.classList.add("preview-safe");
    }
  }

  function readFormValues(prefix) {
    return {
      name: document.getElementById(`${prefix}Name`).value.trim(),
      category: document.getElementById(`${prefix}Category`).value,
      expiry_date: document.getElementById(`${prefix}ExpiryDate`).value,
      purchase_date: document.getElementById(`${prefix}PurchaseDate`).value,
      mfg_date: document.getElementById(`${prefix}MfgDate`).value,
      best_before: document.getElementById(`${prefix}BestBefore`).value.trim(),
      quantity: document.getElementById(`${prefix}Quantity`).value.trim(),
      notes: document.getElementById(`${prefix}Notes`).value.trim(),
    };
  }

  // -------------------------------------------------------------------------
  // Modals: Edit Product & Confirm Dialog
  // -------------------------------------------------------------------------
  async function openEditModal(productId) {
    try {
      const res = await apiFetch(`/api/products/${productId}`);
      const p = res.product;
      clearFormErrors("edit");
      document.getElementById("editId").value = p.id;
      document.getElementById("editName").value = p.name;
      document.getElementById("editCategory").value = p.category;
      document.getElementById("editExpiryDate").value = p.expiry_date;
      document.getElementById("editPurchaseDate").value = p.purchase_date || "";
      document.getElementById("editMfgDate").value = p.mfg_date || "";
      document.getElementById("editBestBefore").value = p.best_before || "";
      document.getElementById("editQuantity").value = p.quantity || "";
      document.getElementById("editNotes").value = p.notes || "";
      document.getElementById("editNotesCount").textContent = `${(p.notes || "").length}/500`;
      updateExpiryPreview("editExpiryDate", "editExpiryPreview");
      document.getElementById("editModal").classList.remove("is-hidden");
      setTimeout(() => document.getElementById("editName").focus(), 40);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function closeEditModal() {
    document.getElementById("editModal").classList.add("is-hidden");
    clearFormErrors("edit");
  }

  function openConfirmModal({ title, message, confirmLabel = "Delete", onConfirm }) {
    document.getElementById("confirmModalTitle").textContent = title;
    document.getElementById("confirmModalMessage").textContent = message;
    document.getElementById("confirmModalConfirm").textContent = confirmLabel;
    state.pendingConfirm = onConfirm;
    document.getElementById("confirmModal").classList.remove("is-hidden");
    document.getElementById("confirmModalCancel").focus();
  }

  function closeConfirmModal() {
    document.getElementById("confirmModal").classList.add("is-hidden");
    state.pendingConfirm = null;
  }

  // -------------------------------------------------------------------------
  // Settings Form Sync
  // -------------------------------------------------------------------------
  function populateSettingsForm() {
    const s = state.settings;
    document.getElementById("settingReminderDays").value = s.reminder_days;
    document.getElementById("settingNotifyExpired").checked = Boolean(s.notify_expired);
    document.getElementById("settingNotifyToday").checked = Boolean(s.notify_today);
    document.getElementById("settingNotifySoon").checked = Boolean(s.notify_soon);
    document.getElementById("settingOwnerName").value = s.owner_name || "";
    document.getElementById("settingDefaultView").value = s.default_view;
    document.getElementById("settingDefaultSort").value = s.default_sort;
    document.getElementById("settingDateFormat").value = s.date_format;
    syncReminderPresetButtons(Number(s.reminder_days));
  }

  function syncReminderPresetButtons(days) {
    document.querySelectorAll("#reminderPresets .preset-btn").forEach((btn) => {
      btn.classList.toggle("is-active", Number(btn.dataset.days) === Number(days));
    });
  }

  // -------------------------------------------------------------------------
  // Event Binding
  // -------------------------------------------------------------------------
  function bindEvents() {
    // Navigation links & buttons
    document.addEventListener("click", (e) => {
      const navTarget = e.target.closest("[data-nav]");
      if (navTarget) {
        e.preventDefault();
        navigateTo(navTarget.dataset.nav, {
          refreshProducts: navTarget.dataset.nav === "products",
        });
        return;
      }

      const jumpStatus = e.target.closest("[data-jump-status]");
      if (jumpStatus) {
        state.filters.status = jumpStatus.dataset.jumpStatus;
        state.filters.category = "all";
        state.filters.search = "";
        document.getElementById("searchInput").value = "";
        navigateTo("products", { refreshProducts: true });
        return;
      }

      const jumpCategory = e.target.closest("[data-jump-category]");
      if (jumpCategory) {
        state.filters.category = jumpCategory.dataset.jumpCategory;
        state.filters.status = "all";
        state.filters.search = "";
        document.getElementById("searchInput").value = "";
        navigateTo("products", { refreshProducts: true });
        return;
      }

      const editBtn = e.target.closest("[data-edit-id]");
      if (editBtn) {
        openEditModal(Number(editBtn.dataset.editId));
        return;
      }

      const deleteBtn = e.target.closest("[data-delete-id]");
      if (deleteBtn) {
        const id = Number(deleteBtn.dataset.deleteId);
        const name = deleteBtn.dataset.deleteName || "this product";
        openConfirmModal({
          title: "Delete Product",
          message: `Are you sure you want to delete "${name}"? This will also remove any reminders for it and cannot be undone.`,
          confirmLabel: "Delete Product",
          onConfirm: async () => {
            try {
              const res = await apiFetch(`/api/products/${id}`, { method: "DELETE" });
              showToast(res.message || "Product deleted.");
              await refreshAllData();
            } catch (err) {
              showToast(err.message, "error");
            }
          },
        });
        return;
      }

      const dismissBtn = e.target.closest("[data-dismiss-id]");
      if (dismissBtn) {
        const id = Number(dismissBtn.dataset.dismissId);
        dismissNotification(id);
        return;
      }

      const statusChip = e.target.closest("[data-status-chip]");
      if (statusChip) {
        state.filters.status = statusChip.dataset.statusChip;
        loadFilteredProducts();
      }
    });

    // Browser Back/Forward support
    window.addEventListener("popstate", () => {
      const pathMap = {
        "/": "dashboard",
        "/products": "products",
        "/add": "add",
        "/scan": "scan",
        "/notifications": "notifications",
        "/settings": "settings",
      };
      const section = pathMap[window.location.pathname] || "dashboard";
      navigateTo(section, { skipHistory: true });
    });

    // Mobile Sidebar
    document.getElementById("menuToggle").addEventListener("click", () => setSidebarOpen(true));
    document.getElementById("sidebarClose").addEventListener("click", () => setSidebarOpen(false));
    document.getElementById("sidebarOverlay").addEventListener("click", () => setSidebarOpen(false));

    // Escape closes modals / mobile sidebar
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        if (!document.getElementById("confirmModal").classList.contains("is-hidden")) {
          closeConfirmModal();
        } else if (!document.getElementById("editModal").classList.contains("is-hidden")) {
          closeEditModal();
        } else {
          setSidebarOpen(false);
        }
      }
    });

    // Sample data loader (empty state convenience)
    document.getElementById("loadSampleBtn").addEventListener("click", async () => {
      const btn = document.getElementById("loadSampleBtn");
      btn.disabled = true;
      try {
        const res = await apiFetch("/api/sample-data", { method: "POST" });
        showToast(res.message || "Sample items loaded.");
        await refreshAllData();
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        btn.disabled = false;
      }
    });

    // Search with debounce
    let searchTimer = null;
    const searchInput = document.getElementById("searchInput");
    searchInput.addEventListener("input", () => {
      state.filters.search = searchInput.value;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => loadFilteredProducts(), 180);
    });

    document.getElementById("searchClearBtn").addEventListener("click", () => {
      searchInput.value = "";
      state.filters.search = "";
      loadFilteredProducts();
      searchInput.focus();
    });

    // Filters & Sort
    document.getElementById("categoryFilter").addEventListener("change", (e) => {
      state.filters.category = e.target.value;
      loadFilteredProducts();
    });

    document.getElementById("statusFilter").addEventListener("change", (e) => {
      state.filters.status = e.target.value;
      loadFilteredProducts();
    });

    document.getElementById("sortSelect").addEventListener("change", (e) => {
      state.filters.sort = e.target.value;
      loadFilteredProducts();
    });

    function resetAllFilters() {
      state.filters.search = "";
      state.filters.category = "all";
      state.filters.status = "all";
      state.filters.sort = state.settings.default_sort || "expiry_asc";
      searchInput.value = "";
      loadFilteredProducts();
    }

    document.getElementById("resetFiltersBtn").addEventListener("click", resetAllFilters);
    document.getElementById("productsEmptyResetBtn").addEventListener("click", resetAllFilters);

    // Table / Card View Toggle
    document.getElementById("viewTableBtn").addEventListener("click", () => {
      state.layoutView = "table";
      renderProducts();
    });
    document.getElementById("viewGridBtn").addEventListener("click", () => {
      state.layoutView = "grid";
      renderProducts();
    });

    // Add Product Form
    const addForm = document.getElementById("addProductForm");
    const addExpiryInput = document.getElementById("addExpiryDate");
    addExpiryInput.addEventListener("change", () => updateExpiryPreview("addExpiryDate", "addExpiryPreview"));
    addExpiryInput.addEventListener("input", () => updateExpiryPreview("addExpiryDate", "addExpiryPreview"));
    document.getElementById("addNotes").addEventListener("input", (e) => {
      document.getElementById("addNotesCount").textContent = `${e.target.value.length}/500`;
    });
    addForm.addEventListener("reset", () => {
      setTimeout(() => {
        clearFormErrors("add");
        document.getElementById("addNotesCount").textContent = "0/500";
        updateExpiryPreview("addExpiryDate", "addExpiryPreview");
      }, 0);
    });

    addForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      clearFormErrors("add");
      const payload = readFormValues("add");
      const clientErrors = validateClientProduct(payload);
      if (Object.keys(clientErrors).length > 0) {
        applyFormErrors("add", clientErrors);
        return;
      }

      const submitBtn = document.getElementById("addSubmitBtn");
      submitBtn.disabled = true;
      try {
        const res = await apiFetch("/api/products", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        showToast(res.message || "Product added successfully.");
        addForm.reset();
        document.getElementById("addNotesCount").textContent = "0/500";
        updateExpiryPreview("addExpiryDate", "addExpiryPreview");
        // Reset filters so the newly added product is always visible right away
        state.filters.search = "";
        state.filters.category = "all";
        state.filters.status = "all";
        document.getElementById("searchInput").value = "";
        await refreshAllData();
        navigateTo("products");
      } catch (err) {
        if (err.errors && Object.keys(err.errors).length > 0) {
          applyFormErrors("add", err.errors);
        }
        showToast(err.message, "error");
      } finally {
        submitBtn.disabled = false;
      }
    });

    // Edit Product Form & Modal
    document.getElementById("editModalClose").addEventListener("click", closeEditModal);
    document.getElementById("editModalCancel").addEventListener("click", closeEditModal);
    document.getElementById("editModal").addEventListener("click", (e) => {
      if (e.target.id === "editModal") closeEditModal();
    });
    const editExpiryInput = document.getElementById("editExpiryDate");
    editExpiryInput.addEventListener("change", () => updateExpiryPreview("editExpiryDate", "editExpiryPreview"));
    editExpiryInput.addEventListener("input", () => updateExpiryPreview("editExpiryDate", "editExpiryPreview"));
    document.getElementById("editNotes").addEventListener("input", (e) => {
      document.getElementById("editNotesCount").textContent = `${e.target.value.length}/500`;
    });

    document.getElementById("editProductForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      clearFormErrors("edit");
      const id = Number(document.getElementById("editId").value);
      const payload = readFormValues("edit");
      const clientErrors = validateClientProduct(payload);
      if (Object.keys(clientErrors).length > 0) {
        applyFormErrors("edit", clientErrors);
        return;
      }

      const saveBtn = document.getElementById("editSaveBtn");
      saveBtn.disabled = true;
      try {
        const res = await apiFetch(`/api/products/${id}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        showToast(res.message || "Product updated.");
        closeEditModal();
        await refreshAllData();
      } catch (err) {
        if (err.errors && Object.keys(err.errors).length > 0) {
          applyFormErrors("edit", err.errors);
        }
        showToast(err.message, "error");
      } finally {
        saveBtn.disabled = false;
      }
    });

    // Confirm Modal
    document.getElementById("confirmModalClose").addEventListener("click", closeConfirmModal);
    document.getElementById("confirmModalCancel").addEventListener("click", closeConfirmModal);
    document.getElementById("confirmModal").addEventListener("click", (e) => {
      if (e.target.id === "confirmModal") closeConfirmModal();
    });
    document.getElementById("confirmModalConfirm").addEventListener("click", async () => {
      const action = state.pendingConfirm;
      closeConfirmModal();
      if (typeof action === "function") await action();
    });

    // Notifications actions
    document.getElementById("dismissAllNotifsBtn").addEventListener("click", async () => {
      try {
        const res = await apiFetch("/api/notifications/dismiss-all", { method: "POST" });
        state.notifications = res.notifications;
        updateBadges();
        renderNotifications();
        showToast(res.message || "All reminders dismissed.");
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    async function restoreDismissed() {
      try {
        const res = await apiFetch("/api/notifications/restore", { method: "POST" });
        state.notifications = res.notifications;
        updateBadges();
        renderNotifications();
        showToast(res.message || "Dismissed reminders restored.");
      } catch (err) {
        showToast(err.message, "error");
      }
    }

    document.getElementById("restoreNotifsBtn").addEventListener("click", restoreDismissed);
    document.getElementById("emptyRestoreNotifsBtn").addEventListener("click", restoreDismissed);
    document.getElementById("settingsRestoreNotifsBtn").addEventListener("click", restoreDismissed);

    // Settings Form
    const reminderInput = document.getElementById("settingReminderDays");
    reminderInput.addEventListener("input", () => {
      syncReminderPresetButtons(Number(reminderInput.value));
    });

    document.querySelectorAll("#reminderPresets .preset-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        reminderInput.value = btn.dataset.days;
        syncReminderPresetButtons(Number(btn.dataset.days));
      });
    });

    document.getElementById("settingsForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const rawDays = Number(reminderInput.value);
      if (!Number.isInteger(rawDays) || rawDays < 1 || rawDays > 30) {
        showToast("Reminder window must be a whole number between 1 and 30 days.", "error");
        reminderInput.focus();
        return;
      }

      const payload = {
        reminder_days: rawDays,
        notify_expired: document.getElementById("settingNotifyExpired").checked,
        notify_today: document.getElementById("settingNotifyToday").checked,
        notify_soon: document.getElementById("settingNotifySoon").checked,
        owner_name: document.getElementById("settingOwnerName").value.trim(),
        default_view: document.getElementById("settingDefaultView").value,
        default_sort: document.getElementById("settingDefaultSort").value,
        date_format: document.getElementById("settingDateFormat").value,
      };

      const saveBtn = document.getElementById("saveSettingsBtn");
      saveBtn.disabled = true;
      try {
        const res = await apiFetch("/api/settings", {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        state.settings = res.settings;
        state.layoutView = res.settings.default_view;
        state.filters.sort = res.settings.default_sort;
        state.dashboard = res.dashboard;
        state.notifications = res.notifications;
        await refreshAllData();
        populateSettingsForm();
        showToast(res.message || "Preferences saved.");
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        saveBtn.disabled = false;
      }
    });

    // Clear all products
    document.getElementById("clearAllBtn").addEventListener("click", () => {
      openConfirmModal({
        title: "Clear All Products",
        message: "This will permanently delete every product and reminder stored in your SQLite database. Export a CSV backup first if needed.",
        confirmLabel: "Clear Everything",
        onConfirm: async () => {
          try {
            const res = await apiFetch("/api/products", {
              method: "DELETE",
              body: JSON.stringify({ confirm: true }),
            });
            showToast(res.message || "All products removed.", "warning");
            await refreshAllData();
          } catch (err) {
            showToast(err.message, "error");
          }
        },
      });
    });
  }

  async function dismissNotification(productId) {
    try {
      const res = await apiFetch(`/api/notifications/${productId}/dismiss`, { method: "POST" });
      state.notifications = res.notifications;
      updateBadges();
      renderNotifications();
      showToast(res.message || "Reminder dismissed.");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // -------------------------------------------------------------------------
  // Smart Expiry Scanner (Camera, Upload, OCR Review Form)
  // -------------------------------------------------------------------------
  let scanSelectedFile = null;
  let scanPreviewUrl = null;
  let cameraStream = null;

  async function checkScanStatus() {
    const banner = document.getElementById("scanStatusBanner");
    const textEl = document.getElementById("scanStatusText");
    if (!banner || !textEl) return;
    try {
      const status = await apiFetch("/api/scan/status");
      if (status.available) {
        banner.className = "scan-status-banner is-ready";
        textEl.textContent = `OCR ready — ${status.message}`;
      } else {
        banner.className = "scan-status-banner is-warning";
        textEl.textContent = status.message || "Tesseract OCR is not configured yet.";
      }
    } catch (_err) {
      banner.className = "scan-status-banner is-warning";
      textEl.textContent = "Could not verify OCR engine status. You can still enter product details manually.";
    }
  }

  function setScanPreview(file) {
    const allowedTypes = new Set(["image/jpeg", "image/png", "image/webp"]);
    const maxBytes = 8 * 1024 * 1024;
    if (!file) return;

    const extOk = /\.(jpe?g|png|webp)$/i.test(file.name || "");
    if (!allowedTypes.has(file.type) && !extOk) {
      showToast("Please choose a JPG, PNG, or WEBP image.", "error");
      return;
    }
    if (file.size === 0) {
      showToast("Selected image file is empty.", "error");
      return;
    }
    if (file.size > maxBytes) {
      showToast("Image exceeds the 8 MB limit. Please choose a smaller photo.", "error");
      return;
    }

    scanSelectedFile = file;
    if (scanPreviewUrl) URL.revokeObjectURL(scanPreviewUrl);
    scanPreviewUrl = URL.createObjectURL(file);

    document.getElementById("scanPreviewImg").src = scanPreviewUrl;
    const sizeKb = file.size >= 1024 * 1024
      ? `${(file.size / (1024 * 1024)).toFixed(2)} MB`
      : `${Math.max(1, Math.round(file.size / 1024))} KB`;
    document.getElementById("scanFileInfo").textContent = `${file.name || "captured-label.jpg"} (${sizeKb})`;
    document.getElementById("scanDropzone").classList.add("is-hidden");
    document.getElementById("scanPreviewWrap").classList.remove("is-hidden");
    document.getElementById("scanRunBtn").disabled = false;
  }

  function clearScanImage() {
    scanSelectedFile = null;
    if (scanPreviewUrl) {
      URL.revokeObjectURL(scanPreviewUrl);
      scanPreviewUrl = null;
    }
    document.getElementById("scanFileInput").value = "";
    document.getElementById("scanPreviewImg").removeAttribute("src");
    document.getElementById("scanPreviewWrap").classList.add("is-hidden");
    document.getElementById("scanDropzone").classList.remove("is-hidden");
    document.getElementById("scanRunBtn").disabled = true;
  }

  function stopCameraStream() {
    if (cameraStream) {
      cameraStream.getTracks().forEach((track) => track.stop());
      cameraStream = null;
    }
    const video = document.getElementById("cameraVideo");
    if (video) video.srcObject = null;
    const panel = document.getElementById("cameraPanel");
    if (panel) panel.classList.add("is-hidden");
  }

  async function startCameraStream() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      showToast("Camera API is not supported in this browser. Please upload an image instead.", "warning");
      return;
    }
    try {
      stopCameraStream();
      cameraStream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: false,
      });
      const video = document.getElementById("cameraVideo");
      video.srcObject = cameraStream;
      document.getElementById("cameraPanel").classList.remove("is-hidden");
    } catch (_err) {
      showToast("Camera permission denied or no camera available. You can upload an image instead.", "warning");
    }
  }

  function captureCameraPhoto() {
    const video = document.getElementById("cameraVideo");
    const canvas = document.getElementById("cameraCanvas");
    if (!video || !video.videoWidth || !video.videoHeight) {
      showToast("Camera is still initializing. Please try again in a moment.", "warning");
      return;
    }
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
    canvas.toBlob(
      (blob) => {
        if (!blob) {
          showToast("Failed to capture photo. Please try again.", "error");
          return;
        }
        const file = new File([blob], `camera-scan-${Date.now()}.jpg`, { type: "image/jpeg" });
        setScanPreview(file);
        stopCameraStream();
        showToast("Photo captured. Click 'Scan Label with OCR' to extract details.");
      },
      "image/jpeg",
      0.92
    );
  }

  function renderScanResult(result) {
    clearFormErrors("scan");
    document.getElementById("scanName").value = result.product_name || "";
    if (result.suggested_category) {
      document.getElementById("scanCategory").value = result.suggested_category;
    }
    // Never invent missing dates — leave blank if not detected
    document.getElementById("scanExpiryDate").value = result.expiry_date || "";
    document.getElementById("scanMfgDate").value = result.mfg_date || "";
    document.getElementById("scanBestBefore").value = result.best_before || "";
    updateExpiryPreview("scanExpiryDate", "scanExpiryPreview");

    // Confidence badge
    const badge = document.getElementById("scanConfidenceBadge");
    badge.className = "badge";
    const conf = result.confidence || "none";
    if (conf === "high") {
      badge.classList.add("badge-safe");
      badge.innerHTML = `<span class="dot"></span>High confidence (${result.ocr_confidence || 0}%)`;
    } else if (conf === "medium") {
      badge.classList.add("badge-today");
      badge.innerHTML = `<span class="dot"></span>Medium confidence (${result.ocr_confidence || 0}%)`;
    } else if (conf === "low") {
      badge.classList.add("badge-soon");
      badge.innerHTML = `<span class="dot"></span>Needs review (${result.ocr_confidence || 0}%)`;
    } else {
      badge.classList.add("badge-expired");
      badge.innerHTML = `<span class="dot"></span>No expiry detected`;
    }
    badge.classList.remove("is-hidden");

    // Warnings list
    const warnBox = document.getElementById("scanWarningsBox");
    if (result.warnings && result.warnings.length > 0) {
      warnBox.innerHTML =
        `<strong>Please review before saving:</strong><ul>` +
        result.warnings.map((w) => `<li>${escapeHtml(w)}</li>`).join("") +
        `</ul>`;
      warnBox.classList.remove("is-hidden");
    } else {
      warnBox.classList.add("is-hidden");
      warnBox.innerHTML = "";
    }

    // Candidate dates (clickable chips)
    const candWrap = document.getElementById("scanCandidatesWrap");
    const candList = document.getElementById("scanCandidatesList");
    if (result.candidate_dates && result.candidate_dates.length > 0) {
      const roleLabels = {
        exp: "EXP",
        best_before: "Best Before",
        mfg: "MFG",
        estimated: "Est.",
        unknown: "Unlabeled",
      };
      candList.innerHTML = result.candidate_dates
        .map((c) => {
          const label = roleLabels[c.role] || "Date";
          return `
            <div class="candidate-pill candidate-${escapeHtml(c.role)}">
              <span class="cand-role">${escapeHtml(label)}</span>
              <span class="cand-raw">${escapeHtml(c.raw)}</span>
              <button type="button" class="cand-apply" data-apply-date="${escapeHtml(c.iso)}" data-apply-target="exp" title="Use as Expiry Date">→ EXP</button>
              <button type="button" class="cand-apply" data-apply-date="${escapeHtml(c.iso)}" data-apply-target="mfg" title="Use as MFG Date">→ MFG</button>
            </div>`;
        })
        .join("");
      candWrap.classList.remove("is-hidden");
    } else {
      candWrap.classList.add("is-hidden");
      candList.innerHTML = "";
    }

    // Raw OCR text viewer
    const rawDetails = document.getElementById("scanRawDetails");
    if (result.raw_text && result.raw_text.trim()) {
      document.getElementById("scanRawText").textContent = result.raw_text;
      rawDetails.classList.remove("is-hidden");
    } else {
      rawDetails.classList.add("is-hidden");
      document.getElementById("scanRawText").textContent = "";
    }
  }

  function resetScanReview() {
    clearScanImage();
    stopCameraStream();
    clearFormErrors("scan");
    document.getElementById("scanProductForm").reset();
    document.getElementById("scanNotesCount").textContent = "0/500";
    document.getElementById("scanConfidenceBadge").classList.add("is-hidden");
    document.getElementById("scanWarningsBox").classList.add("is-hidden");
    document.getElementById("scanCandidatesWrap").classList.add("is-hidden");
    document.getElementById("scanRawDetails").classList.add("is-hidden");
    updateExpiryPreview("scanExpiryDate", "scanExpiryPreview");
  }

  function bindScanEvents() {
    const fileInput = document.getElementById("scanFileInput");
    const dropzone = document.getElementById("scanDropzone");

    fileInput.addEventListener("change", () => {
      if (fileInput.files && fileInput.files[0]) {
        setScanPreview(fileInput.files[0]);
      }
    });

    dropzone.addEventListener("click", () => fileInput.click());
    dropzone.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        fileInput.click();
      }
    });

    ["dragenter", "dragover"].forEach((evtName) => {
      dropzone.addEventListener(evtName, (e) => {
        e.preventDefault();
        dropzone.classList.add("is-dragover");
      });
    });
    ["dragleave", "drop"].forEach((evtName) => {
      dropzone.addEventListener(evtName, (e) => {
        e.preventDefault();
        dropzone.classList.remove("is-dragover");
      });
    });
    dropzone.addEventListener("drop", (e) => {
      if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0]) {
        setScanPreview(e.dataTransfer.files[0]);
      }
    });

    document.getElementById("scanRemoveImgBtn").addEventListener("click", clearScanImage);
    document.getElementById("scanStartCameraBtn").addEventListener("click", startCameraStream);
    document.getElementById("cameraCaptureBtn").addEventListener("click", captureCameraPhoto);
    document.getElementById("cameraStopBtn").addEventListener("click", stopCameraStream);
    document.getElementById("scanClearBtn").addEventListener("click", resetScanReview);

    // Delegate candidate date chip buttons
    document.getElementById("scanCandidatesList").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-apply-date]");
      if (!btn) return;
      const iso = btn.dataset.applyDate;
      const target = btn.dataset.applyTarget;
      if (target === "mfg") {
        document.getElementById("scanMfgDate").value = iso;
        showToast(`Set MFG Date to ${formatDisplayDate(iso)}`);
      } else {
        document.getElementById("scanExpiryDate").value = iso;
        updateExpiryPreview("scanExpiryDate", "scanExpiryPreview");
        showToast(`Set Expiry Date to ${formatDisplayDate(iso)}`);
      }
    });

    // Run OCR Scan
    document.getElementById("scanRunBtn").addEventListener("click", async () => {
      if (!scanSelectedFile) {
        showToast("Please upload or capture an image first.", "warning");
        return;
      }
      const btn = document.getElementById("scanRunBtn");
      const label = document.getElementById("scanRunLabel");
      btn.disabled = true;
      label.textContent = "Scanning label...";

      try {
        const formData = new FormData();
        formData.append("image", scanSelectedFile);
        const res = await fetch("/api/scan", { method: "POST", body: formData });
        let data = {};
        try {
          data = await res.json();
        } catch (_err) {
          data = {};
        }
        if (!res.ok) {
          throw new Error(data.error || "Could not scan this image.");
        }
        renderScanResult(data);
        if (data.expiry_date) {
          showToast("Scan complete. Please review extracted details before saving.");
        } else {
          showToast("No expiry date found. You can enter it manually below.", "warning");
        }
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        btn.disabled = !scanSelectedFile;
        label.textContent = "Scan Label with OCR";
      }
    });

    // Live expiry preview & notes counter in scan review form
    const scanExpiry = document.getElementById("scanExpiryDate");
    scanExpiry.addEventListener("change", () => updateExpiryPreview("scanExpiryDate", "scanExpiryPreview"));
    scanExpiry.addEventListener("input", () => updateExpiryPreview("scanExpiryDate", "scanExpiryPreview"));
    document.getElementById("scanNotes").addEventListener("input", (e) => {
      document.getElementById("scanNotesCount").textContent = `${e.target.value.length}/500`;
    });

    // Explicit Save Product -> calls EXISTING POST /api/products endpoint
    document.getElementById("scanProductForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      clearFormErrors("scan");
      const payload = readFormValues("scan");
      const clientErrors = validateClientProduct(payload);
      if (Object.keys(clientErrors).length > 0) {
        applyFormErrors("scan", clientErrors);
        return;
      }

      const saveBtn = document.getElementById("scanSaveBtn");
      saveBtn.disabled = true;
      try {
        const res = await apiFetch("/api/products", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        showToast(res.message || "Product saved successfully.");
        resetScanReview();
        state.filters.search = "";
        state.filters.category = "all";
        state.filters.status = "all";
        document.getElementById("searchInput").value = "";
        await refreshAllData();
        navigateTo("products");
      } catch (err) {
        if (err.errors && Object.keys(err.errors).length > 0) {
          applyFormErrors("scan", err.errors);
        }
        showToast(err.message, "error");
      } finally {
        saveBtn.disabled = false;
      }
    });
  }

  // -------------------------------------------------------------------------
  // Initialize App
  // -------------------------------------------------------------------------
  function init() {
    updateHeaderMeta();
    updateBadges();
    populateSettingsForm();
    renderDashboard();
    renderProducts();
    renderNotifications();
    updateExpiryPreview("addExpiryDate", "addExpiryPreview");
    bindEvents();
    bindScanEvents();
    if (state.activeSection === "scan") {
      checkScanStatus();
    }
  }

  init();
})();
