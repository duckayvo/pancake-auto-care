/* PANCAKE AUTO CARE — giao diện quản trị (SPA, không cần build). */
"use strict";
let ME = null;
let VIEW = "dashboard";
let CACHE = { pages: [], campaigns: [], templates: [] };

const NAV = [
  ["dashboard", "▦"], ["customers", "👥"], ["customer_detail", "🧾"], ["automation", "⚙"], ["campaigns", "🎯"],
  ["templates", "✉"], ["brands", "🏷"], ["products", "📦"], ["orders", "🧾"], ["ailab", "🧪"], ["promotions", "🎁"], ["autoreply", "🤖"], ["schedule", "🕐"], ["history", "☰"], ["reports", "📊"],
  ["pancake", "🔗"], ["users", "👤"], ["settings", "🛠"],
];
const VIEW_PERM = {
  dashboard: "dashboard.view", customers: "customers.view", customer_detail: "customers.view",
  automation: "automation.view", campaigns: "campaigns.view",
  templates: "templates.view", schedule: "schedule.view",
  history: "history.view", reports: "reports.view",
  brands: "pancake.view", products: "pancake.view", pancake: "pancake.view", users: "users.manage", settings: "settings.view",
};
function can(perm) {
  return !!(ME && ME.permissions && ME.permissions.includes(perm));
}
function allowedViews() {
  return NAV.map(n => n[0]).filter(v => can(VIEW_PERM[v]));
}
const STATUSES = ["new_consulted", "waiting", "due", "sent1", "sent2", "sent3",
  "replied", "purchased", "stopped", "ineligible"];

const $ = (s, el) => (el || document).querySelector(s);
const cleanMsg = s => String(s ?? "").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
const esc = s => String(s ?? "").replace(/[&<>"']/g, c =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function api(path, opts = {}) {
  const res = await fetch(path, {
    method: opts.method || "GET",
    headers: { "Content-Type": "application/json" },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || ("HTTP " + res.status));
  return data;
}
function toast(msg) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  setTimeout(() => el.classList.add("hidden"), 3600);
}
function fmtTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (isNaN(d)) return iso;
  return d.toLocaleString(LANG === "vi" ? "vi-VN" : "en-GB",
    { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
}
function statusBadge(st) {
  const cls = { new_consulted: "b-new", waiting: "b-waiting", due: "b-due",
    sent1: "b-sent", sent2: "b-sent", sent3: "b-sent", replied: "b-replied",
    purchased: "b-purchased", stopped: "b-stopped", ineligible: "b-ineligible" }[st] || "b-waiting";
  return `<span class="badge ${cls}">${esc(t("st_" + st))}</span>`;
}
function historyBadge(st) {
  return `<span class="badge b-${esc(st)}">${esc(t("hs_" + st))}</span>`;
}
function reasonText(code) {
  if (!code) return "—";
  return t("reason_" + code) !== "reason_" + code ? t("reason_" + code) : code;
}

/* ------------------------------------------------------------------ khởi động */
async function mandatoryAutoUpdate(r) {
  // Cập nhật bắt buộc: khóa giao diện, tự tải bản mới, không dùng bản cũ.
  if (window._updating) return;
  window._updating = true;
  let ov = document.createElement("div");
  ov.id = "update-overlay";
  ov.style.cssText = "position:fixed;inset:0;z-index:9999;display:flex;align-items:center;" +
    "justify-content:center;background:rgba(0,0,0,.55);backdrop-filter:blur(6px)";
  ov.innerHTML = `<div style="background:var(--surface);color:var(--text);border-radius:20px;
    padding:32px;max-width:440px;text-align:center;box-shadow:0 20px 60px rgba(0,0,0,.3)">
    <div style="font-size:40px">⬆️</div>
    <h2 style="margin:10px 0">Đang cập nhật phiên bản mới ${esc(r.latest_version)}</h2>
    <p id="update-overlay-status">App tự động cập nhật để bạn luôn dùng bản mới nhất. Vui lòng chờ…</p>
    </div>`;
  document.body.appendChild(ov);
  const st = () => document.querySelector("#update-overlay-status");
  try {
    const res = await api("/api/update/apply", { method: "POST", body: {} });
    st().innerHTML = "Đã cập nhật xong lên <b>" + esc(res.to_version || r.latest_version) +
      "</b>.<br>Hãy tắt hẳn app ở khay hệ thống (chuột phải biểu tượng app → Thoát hẳn) " +
      "rồi mở lại để dùng bản mới. Dữ liệu và tài khoản giữ nguyên.";
  } catch (e) {
    st().innerHTML = "Cập nhật chưa thành công: " + esc(e.message) +
      '<br><br><button class="btn primary" onclick="location.reload()">Thử lại</button>';
    window._updating = false;
  }
}
function showUpdateBanner(r) {
  let bar = $("#update-banner");
  if (!bar) {
    bar = document.createElement("div");
    bar.id = "update-banner";
    bar.className = "alert update-banner";
    const view = $("#view");
    view.parentElement.insertBefore(bar, view);
  }
  bar.innerHTML = `<span>🎉 <b>Có bản cập nhật mới ${esc(r.latest_version)}</b>` +
    (r.notes ? ` — ${esc(r.notes)}` : "") + `</span>
    <button class="btn primary small" onclick="applyUpdateNow()">Cập nhật ngay</button>
    <button class="btn small" onclick="this.parentElement.remove()">Để sau</button>`;
}
async function applyUpdateNow() {
  try {
    toast("Đang cập nhật, anh chờ một chút…");
    const r = await api("/api/update/apply", { method: "POST", body: {} });
    toast("Đã cập nhật lên " + (r.version || "bản mới") +
          ". Anh tắt hẳn app ở khay hệ thống rồi mở lại nhé.");
    const bar = $("#update-banner");
    if (bar) bar.remove();
  } catch (e) { toast(e.message); }
}
function syncThemeSetting() {
  const cur = document.documentElement.dataset.theme || "light";
  document.querySelectorAll("#set-theme button").forEach(b =>
    b.classList.toggle("active", b.dataset.theme === cur));
}
function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  localStorage.setItem("pac_theme", theme);
  const b = $("#theme-btn");
  if (b) b.textContent = theme === "dark" ? "☀️" : "🌙";
}
async function boot() {
  applyTheme(localStorage.getItem("pac_theme") || "light");
  const tb = $("#theme-btn");
  if (tb) tb.onclick = () =>
    applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
  applyI18n();
  $("#lang-select").value = LANG;
  $("#lang-select").onchange = e => {
    LANG = e.target.value;
    localStorage.setItem("pac_lang", LANG);
    applyI18n(); renderNav(); go(VIEW);
  };
  $("#login-btn").onclick = login;
  $("#login-password").onkeydown = e => { if (e.key === "Enter") login(); };
  $("#show-register").onclick = e => { e.preventDefault();
    $("#login-form").classList.add("hidden");
    $("#register-form").classList.remove("hidden"); };
  $("#show-login").onclick = e => { e.preventDefault();
    $("#register-form").classList.add("hidden");
    $("#login-form").classList.remove("hidden"); };
  $("#register-btn").onclick = register;
  const setupBtn = $("#setup-btn");
  if (setupBtn) setupBtn.onclick = async () => {
    try {
      const r = await api("/api/setup", { method: "POST", body: {
        display_name: $("#setup-name").value.trim(),
        username: $("#setup-username").value.trim(),
        password: $("#setup-password").value } });
      ME = r.user;
      enterApp();
    } catch (e) { $("#login-error").textContent = e.message; }
  };
  $("#logout-btn").onclick = async () => { await api("/api/logout", { method: "POST" }); location.reload(); };
  $("#shutdown-btn").onclick = async () => {
    if (!confirm(t("shutdown_confirm"))) return;
    try { await api("/api/shutdown", { method: "POST" }); } catch (e) { /* máy chủ tắt ngay */ }
    document.body.innerHTML = `<div style="min-height:100vh;display:flex;align-items:center;justify-content:center;font-family:sans-serif">
      <div style="text-align:center"><h2>P-Care Auto</h2><p>${esc(t("shutdown_done"))}</p></div></div>`;
  };
  $("#engine-run-btn").onclick = async () => {
    try {
      const r = await api("/api/engine/run", { method: "POST" });
      toast(t("engine_done").replace("{sent}", r.summary.sent)
        .replace("{deferred}", r.summary.deferred).replace("{cancelled}", r.summary.cancelled));
      go(VIEW);
    } catch (e) { toast(e.message); }
  };
  $("#menu-btn").onclick = () => {
    document.querySelector(".sidebar").classList.toggle("open");
    $("#sidebar-overlay").classList.toggle("hidden");
  };
  $("#sidebar-overlay").onclick = closeSidebar;
  $("#notif-btn").onclick = toggleNotifications;
  document.addEventListener("click", e => {
    if (!e.target.closest(".notif-wrap")) $("#notif-panel").classList.add("hidden");
  });
  try {
    const setup = await api("/api/setup-status").catch(() => null);
    if (setup && setup.needs_setup) {
      $("#login-screen").classList.remove("hidden");
      $("#setup-form").classList.remove("hidden");
      $("#login-form").classList.add("hidden");
    }
    const lic = await api("/api/license").catch(() => null);
    if (lic && lic.state === "expired") {
      // Hết dùng thử 5 ngày: chuyển về gói Cơ bản, KHÔNG khóa đăng nhập.
      $("#login-screen").classList.remove("hidden");
      $("#license-box").classList.remove("hidden");
      $("#license-status").textContent =
        "Thời hạn gói Nâng cao đã hết, app đã chuyển về gói Cơ bản. " +
        "Bạn vẫn đăng nhập dùng tiếp được; nhập mã kích hoạt để mở lại gói Nâng cao:";
    } else if (lic && lic.state === "trial") {
      $("#license-box").classList.remove("hidden");
      $("#license-status").textContent =
        `Đang dùng thử, còn ${lic.days_left} ngày. Nhập mã kích hoạt để dùng lâu dài:`;
    }
    const lb = $("#license-btn");
    if (lb) lb.onclick = async () => {
      try {
        await api("/api/license/activate", { method: "POST",
          body: { key: $("#license-key").value.trim() } });
        toast("Kích hoạt thành công! Đăng nhập để sử dụng.");
        $("#license-box").classList.add("hidden");
        $("#login-form").classList.remove("hidden");
      } catch (e) { toast(e.message); }
    };
    const me = await api("/api/me");
    ME = me.user;
    enterApp();
  } catch {
    $("#login-screen").classList.remove("hidden");
  }
}
async function register() {
  $("#login-error").textContent = "";
  $("#login-success").textContent = "";
  try {
    const r = await api("/api/register", { method: "POST", body: {
      username: $("#reg-username").value.trim(),
      display_name: $("#reg-display-name").value.trim(),
      password: $("#reg-password").value } });
    $("#login-success").textContent = r.message;
    $("#register-form").classList.add("hidden");
    $("#login-form").classList.remove("hidden");
    $("#login-username").value = $("#reg-username").value.trim();
  } catch (e) { $("#login-error").textContent = e.message; }
}
async function login() {
  $("#login-error").textContent = "";
  try {
    const r = await api("/api/login", { method: "POST", body: {
      username: $("#login-username").value.trim(),
      password: $("#login-password").value } });
    ME = r.user;
    enterApp();
  } catch (e) { $("#login-error").textContent = e.message; }
}
async function enterApp() {
  $("#login-screen").classList.add("hidden");
  $("#app").classList.remove("hidden");
  try {
    const r = await api("/api/me");
    ME = r.user;
    if (r.desktop && ME.role === "admin") $("#shutdown-btn").classList.remove("hidden");
  } catch (e) { /* giữ thông tin từ đăng nhập */ }
  $("#user-name").textContent = ME.display_name;
  $("#user-role").textContent = t("role_" + ME.role);
  $("#must-change-banner").classList.toggle("hidden", !ME.must_change_password);
  $("#engine-run-btn").classList.toggle("hidden", !can("engine.run"));
  renderNav();
  loadNotifications();
  if (!window._updateTimer) {
    const checkNewVersion = () => api("/api/update/check").then(r => {
      if (r.update_available) mandatoryAutoUpdate(r);
    }).catch(() => {});
    checkNewVersion();
    window._updateTimer = setInterval(checkNewVersion, 15 * 60 * 1000);
  }
  if (!window._notifTimer) window._notifTimer = setInterval(loadNotifications, 60000);
  if (!window._liveTimer) window._liveTimer = setInterval(() => {
    if (document.hidden) return;
    if (!["customers", "dashboard", "automation", "schedule"].includes(VIEW)) return;
    const ae = document.activeElement;
    if (ae && ["INPUT", "TEXTAREA", "SELECT"].includes(ae.tagName)) return;
    if (!$("#drawer").classList.contains("hidden")) return;
    VIEWS[VIEW]($("#view")).catch(() => {});
  }, 45000);
  const views = allowedViews();
  go(views.includes("dashboard") ? "dashboard" : (views[0] || "dashboard"));
}
function renderNav() {
  $("#main-nav").innerHTML = NAV.filter(([key]) => can(VIEW_PERM[key]))
    .map(([key, ico]) =>
    `<button class="nav-item ${VIEW === key ? "active" : ""}" data-view="${key}" onclick="go('${key}')">
       <span class="ico">${ico}</span><span class="lbl">${esc(t("nav_" + key))}</span></button>`).join("");
}
async function refreshCache() {
  const safe = (promise, key) => promise.then(r => r[key]).catch(() => []);
  const [pages, campaigns, templates] = await Promise.all([
    safe(api("/api/pages"), "pages"),
    safe(api("/api/campaigns"), "campaigns"),
    safe(api("/api/templates"), "templates")]);
  CACHE = { pages, campaigns, templates };
  const hasSandbox = CACHE.pages.some(x => x.mode === "sandbox");
  const hasLive = CACHE.pages.some(x => x.mode === "live" && x.status === "connected");
  $("#sandbox-banner").classList.toggle("hidden", !(hasSandbox && !hasLive));
}
async function go(view) {
  VIEW = view;
  closeSidebar();
  renderNav();
  $("#page-title").textContent = t("nav_" + view);
  $("#drawer").classList.add("hidden");
  const el = $("#view");
  if (!can(VIEW_PERM[view])) {
    el.innerHTML = `<div class="card empty">${esc(t("no_permission_view"))}</div>`;
    return;
  }
  el.innerHTML = `<div class="card empty">…</div>`;
  try {
    await refreshCache();
    await VIEWS[view](el);
    injectPageFilter(el);
    if (!localStorage.getItem("pac_guide_done")) showGuide(0);
  } catch (e) {
    el.innerHTML = `<div class="card empty">${esc(e.message)}</div>`;
  }
}

/* ------------------------------------------------------------------ biểu đồ */
function barChartDaily(daily) {
  const max = Math.max(1, ...daily.map(d => Math.max(d.sent, d.replied, d.converted)));
  const W = 720, H = 230, pad = 34, bw = (W - pad * 2) / daily.length;
  let bars = "";
  daily.forEach((d, i) => {
    const x = pad + i * bw;
    const series = [[d.sent, "#0e7c7b", 0], [d.replied, "#2b50aa", 1], [d.converted, "#1e7d46", 2]];
    series.forEach(([v, color, j]) => {
      const h = (v / max) * (H - 60);
      bars += `<rect x="${x + 4 + j * (bw / 3.4)}" y="${H - 34 - h}" width="${bw / 3.8}" height="${h}" rx="3" fill="${color}"><title>${v}</title></rect>`;
    });
    bars += `<text x="${x + bw / 2}" y="${H - 14}" text-anchor="middle" font-size="11" fill="#6b7a88">${d.date.slice(8)}/${d.date.slice(5, 7)}</text>`;
  });
  return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto">${bars}</svg>
    <div class="chart-legend">
      <span><span class="dot" style="background:#0e7c7b"></span>${t("legend_sent")}</span>
      <span><span class="dot" style="background:#2b50aa"></span>${t("legend_replied")}</span>
      <span><span class="dot" style="background:#1e7d46"></span>${t("legend_converted")}</span>
    </div>`;
}
function donutStatus(dist) {
  const colors = { new_consulted: "#0e7c7b", waiting: "#8aa5b8", due: "#e0a100",
    sent1: "#2b50aa", sent2: "#5b7fd4", sent3: "#93a9e0", replied: "#1e7d46",
    purchased: "#146c36", stopped: "#c0392b", ineligible: "#9aa5ad" };
  const total = dist.reduce((s, d) => s + d.n, 0) || 1;
  let acc = 0, paths = "";
  const R = 74, C = 2 * Math.PI * R;
  dist.forEach(d => {
    const frac = d.n / total;
    paths += `<circle cx="95" cy="95" r="${R}" fill="none" stroke="${colors[d.status] || "#ccc"}"
      stroke-width="26" stroke-dasharray="${frac * C} ${C}" stroke-dashoffset="${-acc * C}"
      transform="rotate(-90 95 95)"><title>${esc(t("st_" + d.status))}: ${d.n}</title></circle>`;
    acc += frac;
  });
  const legend = dist.map(d =>
    `<div><span class="dot" style="background:${colors[d.status] || "#ccc"}"></span>
     ${esc(t("st_" + d.status))}: <b>${d.n}</b></div>`).join("");
  return `<div class="donut-wrap"><svg viewBox="0 0 190 190" width="190" height="190">${paths}
    <text x="95" y="90" text-anchor="middle" font-size="26" font-weight="700">${total}</text>
    <text x="95" y="112" text-anchor="middle" font-size="11" fill="#6b7a88">${esc(t("kpi_total"))}</text></svg>
    <div style="font-size:13.5px;line-height:1.9">${legend}</div></div>`;
}
function barRows(rows, labelKey, valueKey, color) {
  const max = Math.max(1, ...rows.map(r => r[valueKey] || 0));
  if (!rows.length) return `<div class="empty">${t("empty_data")}</div>`;
  return rows.map(r => `<div class="bar-row"><div>${esc(r[labelKey] || "—")}</div>
    <div class="bar-track"><div class="bar-fill" style="width:${100 * (r[valueKey] || 0) / max}%;background:${color || "#0e7c7b"}"></div></div>
    <div><b>${r[valueKey] || 0}</b></div></div>`).join("");
}

/* ------------------------------------------------------------------ các màn hình */
const VIEWS = {
  async dashboard(el) {
    const days = el.dataset.days || 7;
    const pageId = el.dataset.page || "";
    const range = el.dataset.range || "";
    const from = el.dataset.from || "", to = el.dataset.to || "";
    const rangeQs = range ? `&from=${from}&to=${to}` : "";
    const d = await api(`/api/dashboard?days=${days}${pageId ? "&page_id=" + pageId : ""}${rangeQs}`);
    const k = d.kpi;
    const kpi = (label, value, sub, hl) => `<div class="kpi ${hl ? "highlight" : ""}">
      <div class="kpi-label">${esc(label)}</div><div class="kpi-value">${value}</div>
      <div class="kpi-sub">${esc(sub || "")}</div></div>`;
    el.innerHTML = `
      <div class="toolbar">
        <select id="dash-range">
          <option value="" ${!range ? "selected" : ""}>${t("days_7")}</option>
          <option value="today" ${range === "today" ? "selected" : ""}>Hôm nay</option>
          <option value="yesterday" ${range === "yesterday" ? "selected" : ""}>Hôm qua</option>
          <option value="30" ${range === "30" ? "selected" : ""}>${t("days_30")}</option>
          <option value="90" ${range === "90" ? "selected" : ""}>${t("days_90")}</option>
          <option value="custom" ${range === "custom" ? "selected" : ""}>Tuỳ chỉnh ngày</option>
        </select>
        <span id="dash-custom" class="${range === "custom" ? "" : "hidden"}">
          <input type="date" id="dash-from" value="${from}">
          <input type="date" id="dash-to" value="${to}">
          <button class="btn small primary" id="dash-apply">Xem</button>
        </span>
        <select id="dash-page"><option value="">${t("all_pages")}</option>
          ${CACHE.pages.map(p => `<option value="${p.id}" ${pageId == p.id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}
        </select>
      </div>
      <div class="kpi-grid">
        ${kpi(t("kpi_total"), k.total)}
        ${kpi(t("kpi_waiting"), k.waiting)}
        ${kpi(t("kpi_due"), k.due, "", k.due > 0)}
        ${kpi(t("kpi_sent_today"), k.sent_today)}
        ${kpi(t("kpi_sent_success"), k.sent_success)}
        ${kpi(t("kpi_replied"), k.replied, t("kpi_response") + ": " + k.response_rate + "%")}
        ${kpi(t("kpi_converted"), k.converted)}
        ${kpi(t("kpi_conversion"), k.conversion_rate + "%")}
      </div>
      <div class="grid-2">
        <div class="card"><h3>${t("chart_daily")}</h3>${barChartDaily(d.daily)}</div>
        <div class="card"><h3>${t("chart_status")}</h3>${donutStatus(d.status_dist)}</div>
        <div class="card"><h3>${t("chart_campaign")} — ${t("perf_sent")}</h3>
          ${barRows(d.by_campaign, "name", "sent")}
          <h3 style="margin-top:16px">${t("chart_campaign")} — ${t("perf_converted")}</h3>
          ${barRows(d.by_campaign, "name", "converted", "#1e7d46")}</div>
        <div class="card"><h3>${t("chart_page")}</h3>
          ${barRows(d.by_page, "name", "total")}
          <div class="muted" style="margin-top:8px">${d.by_page.map(p =>
            `${esc(p.name || "—")}: ${t("st_replied")} ${p.replied || 0} · ${t("st_purchased")} ${p.purchased || 0}`).join("<br>")}</div>
        </div>
      </div>`;
    $("#dash-range").onchange = e => {
      const v = e.target.value;
      const iso = dt => dt.toISOString().slice(0, 10);
      const now = new Date();
      if (v === "today") { el.dataset.range = "today"; el.dataset.from = iso(now); el.dataset.to = iso(now); }
      else if (v === "yesterday") { const y = new Date(now - 86400000);
        el.dataset.range = "yesterday"; el.dataset.from = iso(y); el.dataset.to = iso(y); }
      else if (v === "custom") { el.dataset.range = "custom";
        el.dataset.from = el.dataset.from || iso(now); el.dataset.to = el.dataset.to || iso(now); }
      else { el.dataset.range = v; el.dataset.days = v || 7; el.dataset.from = ""; el.dataset.to = ""; }
      VIEWS.dashboard(el);
    };
    const applyBtn = $("#dash-apply");
    if (applyBtn) applyBtn.onclick = () => {
      el.dataset.from = $("#dash-from").value; el.dataset.to = $("#dash-to").value;
      VIEWS.dashboard(el);
    };
    $("#dash-page").onchange = e => { el.dataset.page = e.target.value; VIEWS.dashboard(el); };
  },

  async customers(el) {
    const q = new URLSearchParams({
      search: el.dataset.search || "", status: el.dataset.status || "",
      page_id: el.dataset.page || "", from: el.dataset.from || "", to: el.dataset.to || "" });
    const d = await api("/api/customers?" + q);
    el.innerHTML = `
      <div class="toolbar">
        <input id="cust-search" placeholder="${esc(t("search_customer"))}" value="${esc(el.dataset.search || "")}" style="min-width:280px">
        <select id="cust-status"><option value="">${t("all_statuses")}</option>
          ${STATUSES.map(s => `<option value="${s}" ${el.dataset.status === s ? "selected" : ""}>${esc(t("st_" + s))}</option>`).join("")}
        </select>
        <select id="cust-page"><option value="">${t("all_pages")}</option>
          ${CACHE.pages.map(p => `<option value="${p.id}" ${el.dataset.page == p.id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}
        </select>
        <label class="muted">${t("filter_from")}</label>
        <input id="cust-from" type="date" value="${esc(el.dataset.from || "")}">
        <label class="muted">${t("filter_to")}</label>
        <input id="cust-to" type="date" value="${esc(el.dataset.to || "")}">
      </div>
      <div class="card"><div class="table-wrap"><table>
        <thead><tr><th>${t("col_customer")}</th><th>${t("col_page")}</th><th>${t("col_product")}</th>
        <th>${t("col_salesperson")}</th><th>${t("col_last_customer")}</th><th>${t("col_last_staff")}</th>
        <th>${t("col_status")}</th><th>${t("col_followups")}</th><th>${t("col_next")}</th><th>${t("col_order")}</th></tr></thead>
        <tbody>${d.customers.map(c => `<tr class="clickable" onclick="openCustomer(${c.id})">
          <td><b>${esc(c.name)}</b><div class="muted">#${c.id} · ${esc(c.conversation_id)}</div></td>
          <td>${esc(c.page_name)} <span class="badge ${c.page_mode === "live" ? "b-live" : "b-demo"}">${t(c.page_mode === "live" ? "live_badge" : "demo_badge")}</span></td><td>${esc(c.product)}</td><td>${esc(c.salesperson)}</td>
          <td>${fmtTime(c.last_customer_at)}</td><td>${fmtTime(c.last_staff_at)}</td>
          <td>${statusBadge(c.status)}</td><td>${c.followups_sent} ${t("times")}</td>
          <td>${fmtTime(c.next_followup_at)}</td>
          <td>${c.order_status === "ordered" ? "✓ " + t("ordered") : t("not_ordered")}</td></tr>`).join("")
          || `<tr><td colspan="10" class="empty">${t("empty_data")}</td></tr>`}
        </tbody></table></div></div>`;
    let timer;
    $("#cust-search").oninput = e => { clearTimeout(timer);
      timer = setTimeout(() => { el.dataset.search = e.target.value; VIEWS.customers(el); }, 350); };
    $("#cust-status").onchange = e => { el.dataset.status = e.target.value; VIEWS.customers(el); };
    $("#cust-page").onchange = e => { el.dataset.page = e.target.value; VIEWS.customers(el); };
    $("#cust-from").onchange = e => { el.dataset.from = e.target.value; VIEWS.customers(el); };
    $("#cust-to").onchange = e => { el.dataset.to = e.target.value; VIEWS.customers(el); };
  },

  async customer_detail(el) {
    const d = await api("/api/customers?limit=1000");
    const cs = d.customers;
    const bought = cs.filter(c => c.order_status === "ordered" || c.status === "purchased");
    const hasPhone = cs.filter(c => !bought.includes(c) && c.phone);
    const needCare = cs.filter(c => !bought.includes(c) && !c.phone);
    const blocked = cs.filter(c => c.blocked);
    const money = v => Number(v || 0).toLocaleString("vi-VN") + "đ";
    const ordersText = c => {
      try {
        const orders = JSON.parse(c.orders || "[]");
        if (!orders.length) return "—";
        return orders.map(o => esc((o.items || []).join(", ")) +
          (o.total ? ` (${money(o.total)})` : "")).join("<br>");
      } catch (e) { return esc(c.orders || "—"); }
    };
    const row = c => `<tr class="cust-detail-row" data-page="${esc(c.page_name || "")}" data-search="${esc((c.name + " " + (c.phone || "")).toLowerCase())}" onclick="openCustomer(${c.id})" style="cursor:pointer">
      <td><b>${esc(c.name)}</b><br><small>${esc(c.page_name || "")}</small></td>
      <td>${esc(c.phone || "—")}</td><td>${esc(c.address || "—")}</td>
      <td>${ordersText(c)}</td>
      <td>${(c.tags ? JSON.parse(c.tags || "[]") : []).map(tg => `<span class="badge b-pending">${esc(tg)}</span>`).join(" ") || "—"}</td>
      <td>${fmtTime(c.last_customer_at)}</td></tr>`;
    const table = list => list.length
      ? `<div class="table-wrap"><table><thead><tr><th>Khách hàng</th><th>Số điện thoại</th><th>Địa chỉ</th><th>Đơn hàng đã mua</th><th>Thẻ Pancake</th><th>Khách nhắn gần nhất</th></tr></thead>
         <tbody>${list.map(row).join("")}</tbody></table></div>`
      : `<p class="hint">Chưa có khách nào trong mục này.</p>`;
    const tabs = [
      ["bought", `🛒 Đã mua hàng (${bought.length})`, bought],
      ["phone", `📱 Chưa mua, có số điện thoại (${hasPhone.length})`, hasPhone],
      ["care", `💬 Chưa mua, cần chăm sóc (${needCare.length})`, needCare],
      ["blocked", `🚫 Đã chặn Page (${blocked.length})`, blocked],
    ];
    const pageNames = [...new Set(cs.map(c => c.page_name).filter(Boolean))];
    el.innerHTML = `
      <div class="form-grid" style="margin-bottom:12px">
        <div><label>Lọc theo Page</label>
        <select id="cust-detail-page" onchange="filterCustomerDetailPage()">
          <option value="">Tất cả Page (${cs.length} khách)</option>
          ${pageNames.map(n => `<option value="${esc(n)}">${esc(n)} (${cs.filter(c => c.page_name === n).length})</option>`).join("")}
        </select></div>
        <div><label>Tìm khách</label>
        <input id="cust-detail-search" placeholder="Nhập tên hoặc số điện thoại..." oninput="filterCustomerDetailPage()"></div>
      </div>
      <div class="segmented" style="margin-bottom:14px;flex-wrap:wrap">
        ${tabs.map(([key, label], i) =>
          `<button class="${i === 0 ? "active" : ""}" onclick="switchCustomerTab('${key}', this)">${label}</button>`).join("")}
      </div>
      ${tabs.map(([key, label, list], i) =>
        `<div class="card cust-tab" id="cust-tab-${key}" style="${i === 0 ? "" : "display:none"}">
           <h3>${label}</h3>${table(list)}</div>`).join("")}`;
  },

  async brands(el) {
    const d = await api("/api/brands");
    const pages = await api("/api/pages");
    const allPages = pages.pages || [];
    el.innerHTML = `
      <div class="card"><h3>Tạo thương hiệu mới</h3>
        <label>Tên thương hiệu</label><input id="brand-name" placeholder="Ví dụ: G&M Cosmetics">
        <label>Kiến thức AI của thương hiệu (mỗi dòng một ý: sản phẩm, giá, chính sách)</label>
        <textarea id="brand-knowledge" style="min-height:110px"></textarea>
        <button class="btn primary" style="margin-top:12px" onclick="createBrand()">Tạo thương hiệu</button>
        <p class="hint">Mỗi Fanpage thuộc một thương hiệu. AI của Page chỉ dùng kiến thức của đúng thương hiệu đó, không lẫn giá và chính sách giữa các thương hiệu.</p>
      </div>
      ${d.brands.map(b => `<div class="card"><h3>${esc(b.name)}</h3>
        <p class="muted">Fanpage: ${b.pages.map(p => esc(p.name)).join(", ") || "chưa gán"}</p>
        <label>Kiến thức AI</label>
        <textarea id="brand-knowledge-${b.id}" style="min-height:90px">${esc(b.knowledge || "")}</textarea>
        <div class="action-row" style="margin-top:10px">
          <button class="btn small primary" onclick="saveBrand(${b.id})">Lưu kiến thức</button>
          <button class="btn small danger" onclick="deleteBrand(${b.id})">Xóa thương hiệu</button>
        </div></div>`).join("")}
      <div class="card"><h3>Gán Fanpage vào thương hiệu</h3>
        ${allPages.map(p => `<div class="action-row" style="justify-content:space-between">
          <span>${esc(p.name)}</span>
          <select onchange="assignBrand(${p.id}, this.value)" style="width:auto">
            <option value="">Chưa gán</option>
            ${d.brands.map(b => `<option value="${b.id}" ${p.brand_id === b.id ? "selected" : ""}>${esc(b.name)}</option>`).join("")}
          </select></div>`).join("") || '<p class="muted">Chưa có Fanpage nào.</p>'}
      </div>`;
  },

  async products(el) {
    const d = await api("/api/products");
    const b = await api("/api/brands");
    const money = v => v ? Number(v).toLocaleString("vi-VN") + "đ" : "—";
    el.innerHTML = `
      <div class="card"><h3>Thêm sản phẩm</h3>
        <div class="form-grid">
          <div><label>Tên sản phẩm</label><input id="prod-name"></div>
          <div><label>Thương hiệu</label><select id="prod-brand">
            <option value="">Chung mọi thương hiệu</option>
            ${b.brands.map(x => `<option value="${x.id}">${esc(x.name)}</option>`).join("")}
          </select></div>
          <div><label>Giá bán lẻ (đ)</label><input id="prod-retail" type="number" min="0"></div>
          <div><label>Giá khuyến mãi (đ, để trống nếu không)</label><input id="prod-promo" type="number" min="0"></div>
          <div><label>Giá bán sỉ (đ)</label><input id="prod-wholesale" type="number" min="0"></div>
          <div><label>Mã SKU</label><input id="prod-sku"></div>
          <div><label>Phân loại sản phẩm</label><input id="prod-cat" placeholder="Ví dụ: Set quà Tết, Kem nhập khẩu"></div>
        </div>
        <label>Mô tả và cách dùng</label><textarea id="prod-desc" style="min-height:80px"></textarea>
        <button class="btn primary" style="margin-top:12px" onclick="createProduct()">Thêm sản phẩm</button>
        <p class="hint">AI chỉ báo giá đúng trong catalog này, không tự bịa giá. Sản phẩm gắn thương hiệu nào chỉ hiện cho Page của thương hiệu đó.</p>
      </div>
      <div class="card"><h3>Danh sách sản phẩm (<span id="prod-count">${d.products.length}</span>)</h3>
      <div class="form-grid" style="margin-bottom:12px">
        <div><label>Tìm kiếm sản phẩm</label>
        <input id="prod-search" placeholder="Nhập tên, mã SKU, thành phần..." oninput="filterProducts()"></div>
        <div><label>Phân loại</label><select id="prod-category" onchange="filterProducts()">
          <option value="">Tất cả phân loại</option>
          ${[...new Set(d.products.map(p => p.category).filter(Boolean))].map(c =>
            `<option value="${esc(c)}">${esc(c)}</option>`).join("")}
        </select></div>
        <div><label>Khoảng giá</label><select id="prod-price" onchange="filterProducts()">
          <option value="">Mọi mức giá</option>
          <option value="0-300000">Dưới 300.000đ</option>
          <option value="300000-1000000">300.000đ – 1.000.000đ</option>
          <option value="1000000-1500000">1.000.000đ – 1.500.000đ</option>
          <option value="1500000-99999999">Trên 1.500.000đ</option>
        </select></div>
      </div>
      <div class="table-wrap"><table><thead><tr><th>Sản phẩm</th><th>Thương hiệu</th>
      <th>Giá lẻ</th><th>Giá KM</th><th>Giá sỉ</th><th></th></tr></thead><tbody>
      ${d.products.map(p => `<tr class="prod-row" data-search="${esc((p.name + " " + (p.sku||"") + " " + (p.description||"")).toLowerCase())}" data-category="${esc(p.category || "")}" data-price="${p.price_promo || p.price_retail || 0}"><td>${p.image_data ? `<img src="${p.image_data}" style="width:56px;height:56px;object-fit:cover;border-radius:10px;vertical-align:middle;margin-right:10px">` : ""}<b>${esc(p.name)}</b>${p.sku ? `<br><span class="muted">${esc(p.sku)}</span>` : ""}</td>
        <td>${esc(p.brand_name || "Chung")}</td><td>${money(p.price_retail)}</td>
        <td>${money(p.price_promo)}</td><td>${money(p.price_wholesale)}</td>
        <td><button class="btn small" onclick="openProduct(${p.id})">Chi tiết</button>
        <button class="btn small danger" onclick="deleteProduct(${p.id})">Xóa</button></td></tr>`).join("")
        || '<tr><td colspan="6" class="empty">Chưa có sản phẩm nào.</td></tr>'}
      </tbody></table></div></div>`;
  },

  async orders(el) {
    const d = await api("/api/order-drafts");
    const money = v => v ? Number(v).toLocaleString("vi-VN") + "đ" : "—";
    const badge = s => s === "pending" ? '<span class="badge b-pending">Chờ xác nhận</span>'
      : s === "confirmed" ? '<span class="badge b-success">Đã xác nhận</span>'
      : '<span class="badge b-cancelled">Đã hủy</span>';
    el.innerHTML = `<div class="card"><h3>Đơn nháp từ khách có ý định mua (${d.order_drafts.length})</h3>
      <p class="hint">AI tự tạo đơn nháp khi khách nhắn đặt hàng, kèm sản phẩm, giá catalog, số điện thoại và địa chỉ đã có. Nhân viên kiểm tra rồi xác nhận để lên đơn trên Pancake POS hoặc hệ thống bán hàng. App không tự tạo đơn thật khi chưa kết nối hệ thống đơn hàng.</p>
      <div class="table-wrap"><table><thead><tr><th>Khách hàng</th><th>Sản phẩm</th><th>Tổng tiền</th>
      <th>Số điện thoại</th><th>Địa chỉ</th><th>Trạng thái</th><th></th></tr></thead><tbody>
      ${d.order_drafts.map(o => `<tr><td><b>${esc(o.customer_name)}</b><br><span class="muted">${esc(o.note || "")}</span></td>
        <td>${esc(o.product_name)} x${o.quantity}</td><td>${money(o.total)}</td>
        <td>${esc(o.phone || "—")}</td><td>${esc(o.address || "—")}</td><td>${badge(o.status)}</td>
        <td>${o.status === "pending" ? `<button class="btn small primary" onclick="orderDraftAction(${o.id},'confirm')">Xác nhận</button>
        <button class="btn small danger" onclick="orderDraftAction(${o.id},'cancel')">Hủy</button>` : ""}</td></tr>`).join("")
        || '<tr><td colspan="7" class="empty">Chưa có đơn nháp nào.</td></tr>'}
      </tbody></table></div></div>`;
  },

  async ailab(el) {
    const b = await api("/api/brands");
    el.innerHTML = `<div class="card"><h3>AI Lab — thử nghiệm trả lời</h3>
      <p class="hint">Nhập câu hỏi mẫu của khách, chọn thương hiệu, xem AI phân loại ý định và soạn trả lời thế nào. Đây là môi trường thử, không gửi tin cho khách thật.</p>
      <label>Thương hiệu</label><select id="lab-brand">
        <option value="">Kiến thức chung</option>
        ${b.brands.map(x => `<option value="${x.id}">${esc(x.name)}</option>`).join("")}
      </select>
      <label>Câu hỏi mẫu</label>
      <textarea id="lab-question" style="min-height:80px" placeholder="Ví dụ: kem này giá bao nhiêu, ship về Hà Nội mất mấy ngày?"></textarea>
      <button class="btn primary" style="margin-top:12px" onclick="runAiLab()">Chạy thử</button>
      <div id="lab-result" style="margin-top:16px"></div>
    </div>`;
  },

  async promotions(el) {
    const d = await api("/api/promotions");
    const b = await api("/api/brands");
    el.innerHTML = `
      <div class="card"><h3>Thêm chương trình ưu đãi</h3>
        <div class="form-grid">
          <div><label>Tên chương trình</label><input id="promo-name" placeholder="Ví dụ: Mua 2 hộp tặng 20 ốc quế"></div>
          <div><label>Thương hiệu</label><select id="promo-brand">
            <option value="">Chung mọi thương hiệu</option>
            ${b.brands.map(x => `<option value="${x.id}">${esc(x.name)}</option>`).join("")}
          </select></div>
        </div>
        <label>Nội dung ưu đãi AI sẽ nói với khách</label>
        <textarea id="promo-content" style="min-height:80px" placeholder="Ví dụ: Mua 2 hộp kem được tặng 20 ốc quế hoặc múc kem, áp dụng đến hết tháng này"></textarea>
        <button class="btn primary" style="margin-top:12px" onclick="createPromotion()">Thêm và bật chương trình</button>
        <p class="hint">Chương trình đang bật thì AI tự giới thiệu khi khách hỏi khuyến mãi. Hết chương trình anh bấm Tắt, sau này dùng lại chỉ cần bấm Bật lại, không phải nhập lại.</p>
      </div>
      <div class="card"><h3>Danh sách chương trình (${d.promotions.length})</h3>
      ${d.promotions.map(p => `<div class="action-row" style="justify-content:space-between;border-bottom:1px solid var(--border);padding:10px 0">
        <div><b>${esc(p.name)}</b>
          <span class="badge ${p.active ? "b-success" : "b-cancelled"}">${p.active ? "Đang chạy" : "Đã tắt"}</span>
          <div class="muted">${esc(p.brand_name || "Chung")} · ${esc(p.content || "")}</div></div>
        <div style="display:flex;gap:8px">
          <button class="btn small ${p.active ? "" : "primary"}" onclick="togglePromotion(${p.id})">${p.active ? "Tắt" : "Bật lại"}</button>
          <button class="btn small danger" onclick="deletePromotion(${p.id})">Xóa</button>
        </div></div>`).join("") || '<p class="muted">Chưa có chương trình ưu đãi nào.</p>'}
      </div>`;
  },

  async autoreply(el) {
    const s = await api("/api/settings");
    const on = s.auto_reply_enabled === "1";
    const dry = s.dry_run === "1";
    el.innerHTML = `
      <div class="card"><h3>Trạng thái tự động trả lời</h3>
        <p>Chức năng: <span class="badge ${on ? "b-success" : "b-cancelled"}">${on ? "Đang bật" : "Đang tắt"}</span>
        Chế độ gửi: <span class="badge ${dry ? "b-pending" : "b-success"}">${dry ? "Dry-run (chỉ ghi log, chưa gửi thật)" : "Gửi thật"}</span>
        Cách duyệt: <b>${s.auto_reply_mode === "review" ? "Nhân viên duyệt nháp mới gửi" : "AI tự gửi ngay"}</b></p>
        <div class="action-row">
          <button class="btn ${on ? "danger" : "primary"}" onclick="toggleAutoReply(${on ? 0 : 1})">${on ? "Tắt tự động trả lời" : "Bật tự động trả lời"}</button>
          <button class="btn" onclick="toggleDryRun(${dry ? 0 : 1})">${dry ? "Chuyển sang Gửi thật" : "Quay về Dry-run an toàn"}</button>
        </div>
        <p class="hint">Khuyến nghị chạy thật an toàn: bật chức năng, giữ Dry-run 1 buổi để xem log, chuyển chế độ duyệt nháp vài ngày đầu, ổn định mới cho AI tự gửi ngay.</p>
      </div>
      <div class="card"><h3>Cấu hình chi tiết</h3>
        <label>Cách duyệt tin AI soạn</label>
        <select id="ar-mode">
          <option value="auto" ${s.auto_reply_mode !== "review" ? "selected" : ""}>AI tự gửi ngay</option>
          <option value="review" ${s.auto_reply_mode === "review" ? "selected" : ""}>Soạn nháp, nhân viên duyệt mới gửi</option>
        </select>
        <div class="form-grid">
          <div><label>Giờ yên lặng bắt đầu</label><input id="ar-quiet-start" type="time" value="${esc(s.quiet_start || "22:00")}"></div>
          <div><label>Giờ yên lặng kết thúc</label><input id="ar-quiet-end" type="time" value="${esc(s.quiet_end || "07:00")}"></div>
          <div><label>Tối đa tin chăm sóc mỗi Page mỗi ngày (0 = không giới hạn)</label>
          <input id="ar-daily-limit" type="number" min="0" value="${esc(s.daily_limit_per_page || "0")}"></div>
        </div>
        <div class="form-grid">
          <div><label>Hỏi han khách im lặng (xem tin không trả lời)</label>
          <select id="ar-silence"><option value="1" ${s.silence_care_enabled !== "0" ? "selected" : ""}>Bật, hỏi han đoán băn khoăn</option>
          <option value="0" ${s.silence_care_enabled === "0" ? "selected" : ""}>Tắt</option></select></div>
          <div><label>Số ngày hỏi han tối đa</label>
          <input id="ar-silence-days" type="number" min="1" max="14" value="${esc(s.silence_care_days || "7")}"></div>
        </div>
        <p class="hint">Khách im lặng sau tin của shop từ 4 giờ: app gửi tin hỏi han đoán băn khoăn về giá, chất lượng, giao hàng, cách dùng. Khách vẫn im lặng thì mỗi ngày một tin nhẹ nhàng, khách trả lời là dừng ngay.</p>
        <label>Kiến thức chung (Page chưa gán thương hiệu sẽ dùng phần này)</label>
        <textarea id="ar-knowledge" style="min-height:130px">${esc(s.auto_reply_knowledge || "")}</textarea>
        <button class="btn primary" style="margin-top:12px" onclick="saveAutoReply()">Lưu cấu hình</button>
      </div>
      <div class="card"><h3>Quy tắc an toàn đang áp dụng</h3>
        <ul>
          <li>Khách khiếu nại, hoàn tiền, muốn gặp nhân viên: chuyển người thật, AI không tự trả lời.</li>
          <li>Nhân viên đã trả lời: AI tự nhường, không gửi chồng.</li>
          <li>Khách chặn Page, từ chối nhận tin, bị loại trừ: không bao giờ nhắn.</li>
          <li>Giá chỉ lấy từ catalog sản phẩm, ưu đãi chỉ giới thiệu chương trình đang bật.</li>
          <li>Chỉ trả lời tin khách mới nhắn trong 10 phút, không trả lời tồn đọng cũ.</li>
        </ul>
        <div id="ai-drafts-box"></div>
      </div>`;
    loadAiDrafts();
  },

  async automation(el) {
    const [sched] = await Promise.all([api("/api/scheduled")]);
    const active = CACHE.campaigns.filter(c => c.active);
    const upcoming = sched.scheduled.filter(s => s.status === "pending").slice(0, 10);
    el.innerHTML = `
      <div class="card"><p>${esc(t("automation_intro"))}</p></div>
      <div class="grid-2">
        <div class="card"><h3>${t("automation_flow")}</h3>
          ${[1, 2, 3, 4, 5].map(i => `<p style="margin:9px 0">${esc(t("flow_" + i))}</p>`).join("")}
          <button class="btn primary" id="auto-run" style="margin-top:10px">${t("run_check_now")}</button>
        </div>
        <div class="card"><h3>${t("active_campaigns")}</h3>
          ${active.map(c => `<div style="padding:9px 0;border-bottom:1px solid var(--border)">
            <b>${esc(c.name)}</b> <span class="badge b-success">${t("active")}</span>
            <div class="muted">${t("perf_sent")}: ${c.sent} · ${t("perf_replied")}: ${c.replied} · ${t("perf_converted")}: ${c.converted}</div></div>`).join("")
            || `<div class="empty">${t("empty_data")}</div>`}
        </div>
      </div>
      <div class="card"><h3>${t("upcoming")}</h3><div class="table-wrap"><table>
        <thead><tr><th>${t("col_customer")}</th><th>${t("col_campaign")}</th><th>${t("col_step")}</th><th>${t("col_scheduled")}</th></tr></thead>
        <tbody>${upcoming.map(s => `<tr class="clickable" onclick="openCustomer(${s.customer_id})">
          <td><b>${esc(s.customer_name)}</b></td><td>${esc(s.campaign_name || "—")}</td>
          <td>${t("step_n")} ${s.step}</td><td>${fmtTime(s.scheduled_at)}</td></tr>`).join("")
          || `<tr><td colspan="4" class="empty">${t("empty_data")}</td></tr>`}</tbody></table></div></div>`;
    $("#auto-run").onclick = () => $("#engine-run-btn").click();
  },

  async campaigns(el) {
    el.innerHTML = `
      <div class="toolbar"><div class="spacer"></div>
        ${can("campaigns.manage") ? `<button class="btn primary" onclick="campaignForm()">${t("btn_create")}</button>` : ""}</div>
      ${CACHE.campaigns.map(c => {
        const steps = JSON.parse(c.steps || "[]");
        const pageNames = JSON.parse(c.page_ids || "[]")
          .map(id => (CACHE.pages.find(p => p.id === id) || {}).name).filter(Boolean).join(", ");
        return `<div class="card">
          <div style="display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap">
            <div><b style="font-size:17px">${esc(c.name)}</b>
              <span class="badge ${c.active ? "b-success" : "b-cancelled"}">${c.active ? t("active") : t("inactive")}</span>
              ${c.use_ai ? `<span class="badge b-sent">AI · ${esc(t("style_" + c.ai_style))}</span>` : ""}
              <div class="muted" style="margin-top:5px">
                ${t("campaign_pages")}: ${esc(pageNames || t("all_pages"))} ·
                ${t("campaign_group")}: ${esc(t("group_" + c.customer_group))} ·
                ${t("target_range")}: ${esc(targetLabel(c))} ·
                ${t("send_hours")}: ${esc(c.send_start)}–${esc(c.send_end)} ·
                ${t("max_followups")}: ${c.max_followups}</div>
              <div class="muted">${steps.map((s, i) =>
                `${t("step_n")} ${i + 1}: +${s.delay_hours}h`).join(" → ")}</div>
              <div style="margin-top:7px">${t("perf_sent")}: <b>${c.sent}</b> ·
                ${t("perf_replied")}: <b>${c.replied}</b> · ${t("perf_converted")}: <b>${c.converted}</b></div>
              ${c.progress ? `<div style="margin-top:10px">
                <div class="muted">Tiến độ: <b>${c.progress.sent_ok}/${c.progress.total}</b> khách
                  (${c.progress.percent}%) · Gửi được: <b>${c.progress.sent_ok}</b> ·
                  Không gửi được: <b>${c.progress.failed}</b> · Đang chờ gửi: <b>${c.progress.pending}</b></div>
                <div style="height:10px;border-radius:6px;background:var(--border);margin-top:6px;overflow:hidden">
                  <div style="height:100%;width:${Math.min(100, c.progress.percent)}%;
                    background:linear-gradient(90deg,#ff8a3d,#ffb03d);border-radius:6px"></div>
                </div></div>` : ""}
            </div>
            <div style="display:flex;gap:8px;align-items:flex-start">
              <label class="switch" title="${t("active")}"><input type="checkbox" ${c.active ? "checked" : ""}
                onchange="toggleCampaign(${c.id}, this.checked)"><span class="track"></span></label>
              ${can("campaigns.manage") ? `<button class="btn small" onclick="campaignForm(${c.id})">${t("btn_edit")}</button>
              <button class="btn small danger" onclick="deleteRow('campaigns', ${c.id})">${t("btn_delete")}</button>` : ""}
            </div>
          </div></div>`;
      }).join("") || `<div class="card empty">${t("empty_data")}</div>`}`;
  },

  async templates(el) {
    el.innerHTML = `
      <div class="toolbar"><div class="spacer"></div>
        ${can("templates.manage") ? `<button class="btn primary" onclick="templateForm()">${t("btn_create")}</button>` : ""}</div>
      <div class="card"><p class="muted">${esc(t("variables_hint"))}</p>
      <div class="segmented" style="margin-bottom:12px">
        <button class="active" onclick="switchTemplateSection('care', this)">💬 Mẫu chăm sóc khách</button>
        <button onclick="switchTemplateSection('script', this)">🎯 Kịch bản tư vấn khách mới theo Page</button>
      </div>
      <label>Lọc mẫu câu theo Page</label>
      <select id="tpl-page-filter" onchange="filterTemplates()">
        <option value="">Tất cả Page</option>
        ${[...new Set(CACHE.templates.map(x => x.category).filter(c => c && c.startsWith("Mẫu AI - ")))].map(c =>
          `<option value="${esc(c)}">${esc(c.replace("Mẫu AI - ", ""))}</option>`).join("")}
      </select></div>
      ${CACHE.templates.map(tpl => `<div class="card tpl-card" data-category="${esc(tpl.category || "")}" data-section="${(tpl.category || "").startsWith("Mẫu AI") || (tpl.category || "").startsWith("Kịch bản") ? "script" : "care"}" style="${(tpl.category || "").startsWith("Mẫu AI") || (tpl.category || "").startsWith("Kịch bản") ? "display:none" : ""}">
        <div style="display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap">
          <div style="flex:1;min-width:260px"><b>${esc(tpl.name)}</b>
            <span class="badge b-new">${esc((tpl.category || "").startsWith("Mẫu AI - ") ? tpl.category.replace("Mẫu AI - ", "") : t("cat_" + tpl.category))}</span>
            <span class="badge b-waiting">${esc(t("style_" + tpl.style))}</span>
            <p style="margin-top:8px">${esc(tpl.body)}</p></div>
          <div style="display:flex;gap:8px;align-items:flex-start">
            ${can("templates.manage") ? `<button class="btn small" onclick="templateForm(${tpl.id})">${t("btn_edit")}</button>
            <button class="btn small danger" onclick="deleteRow('templates', ${tpl.id})">${t("btn_delete")}</button>` : ""}
          </div></div></div>`).join("")}`;
  },

  async schedule(el) {
    const d = await api("/api/scheduled");
    el.innerHTML = `<div class="card"><p class="muted" style="margin-bottom:12px">${esc(t("schedule_intro"))}</p>
      <div class="table-wrap"><table>
      <thead><tr><th>${t("col_customer")}</th><th>${t("col_product")}</th><th>${t("col_campaign")}</th>
      <th>${t("col_step")}</th><th>${t("col_scheduled")}</th><th>${t("col_status")}</th><th>${t("col_reason")}</th><th></th></tr></thead>
      <tbody>${d.scheduled.map(s => `<tr>
        <td class="clickable" onclick="openCustomer(${s.customer_id})"><b>${esc(s.customer_name)}</b></td>
        <td>${esc(s.product)}</td><td>${esc(s.campaign_name || "—")}</td>
        <td>${t("step_n")} ${s.step}</td><td>${fmtTime(s.scheduled_at)}</td>
        <td>${historyBadge(s.status === "sent" ? "success" : s.status)}</td>
        <td>${esc(reasonText(s.cancel_reason))}</td>
        <td>${s.status === "pending" && can("schedule.manage") ? `<button class="btn small danger" onclick="cancelSchedule(${s.id})">${t("btn_cancel")}</button>` : ""}</td>
      </tr>`).join("") || `<tr><td colspan="8" class="empty">${t("empty_data")}</td></tr>`}
      </tbody></table></div></div>`;
  },

  async history(el) {
    const status = el.dataset.status || "";
    const d = await api("/api/history" + (status ? "?status=" + status : ""));
    const filters = ["", "success", "failed", "pending", "cancelled", "stopped", "replied", "converted"];
    el.innerHTML = `
      <div class="toolbar">
        <select id="hist-status">${filters.map(f =>
          `<option value="${f}" ${status === f ? "selected" : ""}>${f ? t("hs_" + f) : t("all_history")}</option>`).join("")}
        </select><div class="spacer"></div>
        ${can("history.export") ? `<a class="btn" href="/api/history/export.csv">${t("btn_export_csv")}</a>` : ""}
      </div>
      <div class="card"><p class="muted" style="margin-bottom:12px">${esc(t("history_intro"))}</p>
      <div class="table-wrap"><table>
      <thead><tr><th>${t("col_sent_at")}</th><th>${t("col_customer")}</th><th>${t("col_campaign")}</th>
      <th>${t("col_step")}</th><th>${t("col_content")}</th><th>${t("col_status")}</th><th>${t("col_reason")}</th></tr></thead>
      <tbody>${d.history.map(h => `<tr>
        <td>${fmtTime(h.sent_at || h.created_at)}</td>
        <td>${h.customer_id ? `<b class="clickable" onclick="openCustomer(${h.customer_id})">${esc(h.customer_name || "")}</b>` : "—"}</td>
        <td>${esc(h.campaign_name || "—")}</td><td>${h.step || "—"}</td>
        <td style="max-width:420px">${esc(h.content)}</td>
        <td>${historyBadge(h.status)}</td>
        <td>${esc(h.fail_reason || reasonText(h.stop_reason))}</td></tr>`).join("")
        || `<tr><td colspan="7" class="empty">${t("empty_data")}</td></tr>`}
      </tbody></table></div></div>`;
    $("#hist-status").onchange = e => { el.dataset.status = e.target.value; VIEWS.history(el); };
  },

  async reports(el) {
    const days = el.dataset.days || 30;
    const range = el.dataset.range || "";
    const from = el.dataset.from || "", to = el.dataset.to || "";
    const d = await api("/api/reports?days=" + days + (range ? `&from=${from}&to=${to}` : ""));
    el.innerHTML = `
      <div class="toolbar"><select id="rep-range">
        <option value="" ${!range ? "selected" : ""}>${t("days_30")}</option>
        <option value="today" ${range === "today" ? "selected" : ""}>Hôm nay</option>
        <option value="yesterday" ${range === "yesterday" ? "selected" : ""}>Hôm qua</option>
        <option value="7" ${range === "7" ? "selected" : ""}>${t("days_7")}</option>
        <option value="90" ${range === "90" ? "selected" : ""}>${t("days_90")}</option>
        <option value="custom" ${range === "custom" ? "selected" : ""}>Tuỳ chỉnh ngày</option></select>
        <span id="rep-custom" class="${range === "custom" ? "" : "hidden"}">
          <input type="date" id="rep-from" value="${from}">
          <input type="date" id="rep-to" value="${to}">
          <button class="btn small primary" id="rep-apply">Xem</button>
        </span></div>
      <div class="card"><p class="muted" style="margin-bottom:12px">${esc(t("reports_intro"))}</p>
      <div class="table-wrap"><table>
      <thead><tr><th>${t("col_campaign")}</th><th>${t("col_step")}</th><th>${t("perf_sent")}</th>
      <th>${t("col_failed")}</th><th>${t("perf_replied")}</th><th>${t("perf_converted")}</th>
      <th>${t("col_stopped")}</th><th>${t("kpi_response")}</th><th>${t("kpi_conversion")}</th></tr></thead>
      <tbody>${d.rows.map(r => `<tr><td><b>${esc(r.campaign || "—")}</b></td><td>${r.step || "—"}</td>
        <td>${r.sent}</td><td>${r.failed}</td><td>${r.replied}</td><td>${r.converted}</td><td>${r.stopped}</td>
        <td>${r.sent ? Math.round(1000 * r.replied / r.sent) / 10 : 0}%</td>
        <td>${r.sent ? Math.round(1000 * r.converted / r.sent) / 10 : 0}%</td></tr>`).join("")
        || `<tr><td colspan="9" class="empty">${t("empty_data")}</td></tr>`}
      </tbody></table></div></div>`;
    $("#rep-range").onchange = e => {
      const v = e.target.value;
      const iso = dt => dt.toISOString().slice(0, 10);
      const now = new Date();
      if (v === "today") { el.dataset.range = "today"; el.dataset.from = iso(now); el.dataset.to = iso(now); }
      else if (v === "yesterday") { const y = new Date(now - 86400000);
        el.dataset.range = "yesterday"; el.dataset.from = iso(y); el.dataset.to = iso(y); }
      else if (v === "custom") { el.dataset.range = "custom";
        el.dataset.from = el.dataset.from || iso(now); el.dataset.to = el.dataset.to || iso(now); }
      else { el.dataset.range = v; el.dataset.days = v || 30; el.dataset.from = ""; el.dataset.to = ""; }
      VIEWS.reports(el);
    };
    const repApply = $("#rep-apply");
    if (repApply) repApply.onclick = () => {
      el.dataset.from = $("#rep-from").value; el.dataset.to = $("#rep-to").value;
      VIEWS.reports(el);
    };
  },

  async pancake(el) {
    el.innerHTML = `
      <div class="card"><p>${esc(t("pancake_intro"))}</p>
        <h3 style="margin-top:16px">${t("pancake_howto_title")}</h3>
        <p class="muted">${esc(t("pancake_howto"))}</p></div>
      <div class="toolbar"><div class="spacer"></div>
        ${can("pancake.manage") ? `<button class="btn primary" onclick="pageForm()">${t("add_page")}</button>` : ""}</div>
      ${CACHE.pages.map(p => `<div class="card">
        <div style="display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap">
          <div><b style="font-size:17px">${esc(p.name)}</b>
            <span class="badge ${p.status === "connected" ? "b-success" : p.status === "error" ? "b-failed" : p.status === "sandbox" ? "b-pending" : "b-cancelled"}">
              ${esc(t("conn_" + p.status))}</span>
            <div class="muted" style="margin-top:5px">${t("page_id")}: <code>${esc(p.page_id)}</code> ·
              ${t("page_mode")}: ${esc(t("mode_" + p.mode))} ·
              ${p.customer_count} ${t("customers_count")} ·
              ${t("last_sync")}: ${fmtTime(p.last_sync_at)}
              ${p.has_token ? `· Token: <code>${esc(p.token_masked)}</code>` : ""}</div>
            ${p.last_error ? `<div class="error-text">${esc(p.last_error)}</div>` : ""}
            <div class="muted" style="margin-top:8px">${(() => {
              let caps = {};
              try { caps = JSON.parse(p.capabilities || "{}"); } catch (e) {}
              const label = { read_conversations: "Đọc hội thoại", read_messages: "Đọc tin nhắn",
                send_message: "Gửi tin nhắn", webhook: "Webhook", create_order: "Tạo đơn hàng" };
              return Object.keys(label).map(k => {
                const c = caps[k];
                const state = k === "create_order" ? "Không hỗ trợ qua Pancake Inbox"
                  : k === "webhook" ? "Cần HTTPS + Pancake Support"
                  : c ? (c.ok ? "Đã kiểm chứng" : "Lỗi") : "Chưa kiểm chứng";
                return `${label[k]}: <b>${state}</b>`;
              }).join(" · ");
            })()}</div>
          </div>
          <div style="display:flex;gap:8px;align-items:flex-start;flex-wrap:wrap">
            ${can("pancake.manage") ? `${p.mode === "live" ? `
              <button class="btn small" onclick="pageAction(${p.id},'test')">${t("btn_test_conn")}</button>
              <button class="btn small primary" onclick="pageAction(${p.id},'sync')">${t("btn_sync")}</button>` : ""}
            <button class="btn small" onclick="pageForm(${p.id})">${t("btn_edit")}</button>
            <button class="btn small danger" onclick="deleteRow('pages', ${p.id})">${t("btn_delete")}</button>` : ""}
          </div></div></div>`).join("")}`;
  },

  async users(el) {
    const d = await api("/api/users");
    window._usersCache = d;
    const statusOf = u => !u.active
      ? `<span class="badge b-pending">${t("user_pending")}</span>`
      : `<span class="badge b-success">${t("user_active")}</span>`;
    el.innerHTML = `
      <div class="card"><p>${esc(t("users_intro"))}</p></div>
      <div class="toolbar"><div class="spacer"></div>
        <button class="btn primary" onclick="userForm()">${t("create_user")}</button></div>
      <div class="card"><div class="table-wrap"><table>
        <thead><tr><th>${t("username")}</th><th>${t("display_name")}</th>
        <th>${t("role_label")}</th><th>${t("col_status")}</th>
        <th>${t("permissions_label")}</th><th>${t("col_actions")}</th></tr></thead>
        <tbody>${d.users.map(u => `<tr>
          <td><b>${esc(u.username)}</b></td><td>${esc(u.display_name)}</td>
          <td>${esc(t("role_" + u.role))}</td><td>${statusOf(u)}</td>
          <td>${u.role === "admin" ? "★ " + t("role_admin")
              : u.permissions.length + " " + t("perm_count")}</td>
          <td><div style="display:flex;gap:7px;flex-wrap:wrap">
            ${!u.active ? `<button class="btn small primary" onclick="userForm(${u.id})">${t("btn_approve")}</button>`
              : `<button class="btn small" onclick="userForm(${u.id})">${t("btn_edit")}</button>`}
            ${u.id !== ME.id ? `
              <button class="btn small" onclick="toggleUserActive(${u.id}, ${u.active ? 0 : 1})">
                ${u.active ? t("btn_lock") : t("btn_unlock")}</button>
              <button class="btn small danger" onclick="deleteUser(${u.id})">${t("btn_delete")}</button>` : ""}
          </div></td></tr>`).join("")}
        </tbody></table></div></div>`;
  },

  async settings(el) {
    const d = await api("/api/settings");
    const s = d.settings;
    let auditHtml = "";
    if (can("users.manage")) {
      const a = await api("/api/audit").catch(() => ({ audit: [] }));
      auditHtml = `<div class="card"><h3>${t("audit_title")}</h3>
        <div class="table-wrap"><table><thead><tr><th>${t("col_sent_at")}</th><th>${t("username")}</th>
        <th>${t("col_actions")}</th><th>${t("col_content")}</th></tr></thead><tbody>
        ${a.audit.slice(0, 30).map(x => `<tr><td>${fmtTime(x.created_at)}</td>
          <td>${esc(x.username || "system")}</td><td>${esc(x.action)}</td><td>${esc(x.detail)}</td></tr>`).join("")}
        </tbody></table></div></div>`;
    }
    el.innerHTML = `
      <div class="grid-2">
        <div class="card"><h3>${t("settings_general")}</h3>
          <label>${t("set_theme")}</label>
          <div class="segmented" id="set-theme">
            <button type="button" data-theme="light" onclick="applyTheme('light');syncThemeSetting()">${t("theme_light")}</button>
            <button type="button" data-theme="dark" onclick="applyTheme('dark');syncThemeSetting()">${t("theme_dark")}</button>
          </div>
          <label>${t("set_language")}</label>
          <select id="set-language"><option value="vi" ${s.language === "vi" ? "selected" : ""}>Tiếng Việt</option>
            <option value="en" ${s.language === "en" ? "selected" : ""}>English</option></select>
          <label>${t("set_dry_run")}</label>
          <select id="set-dry-run"><option value="1" ${s.dry_run !== "0" ? "selected" : ""}>${t("dry_run_on")}</option>
            <option value="0" ${s.dry_run === "0" ? "selected" : ""}>${t("dry_run_off")}</option></select>
          <label>${t("set_care_all")}</label>
          <select id="set-care-all"><option value="1" ${s.care_all_customers !== "0" ? "selected" : ""}>${t("care_all_on")}</option>
            <option value="0" ${s.care_all_customers === "0" ? "selected" : ""}>${t("care_all_off")}</option></select>
          <div class="form-grid">
            <div><label>${t("set_timezone")}</label><input id="set-tz" type="number" step="0.5" value="${esc(s.timezone_offset_hours)}"></div>
            <div><label>${t("set_window")}</label><select id="set-window">
              <option value="0" ${s.messaging_window_hours === "0" ? "selected" : ""}>${t("window_unlimited")}</option>
              <option value="24" ${s.messaging_window_hours === "24" ? "selected" : ""}>24 ${t("hours_unit")} (Meta)</option>
              <option value="168" ${s.messaging_window_hours === "168" ? "selected" : ""}>7 ${t("days_unit")}</option>
              <option value="4320" ${s.messaging_window_hours === "4320" ? "selected" : ""}>6 ${t("months_unit")}</option>
            </select></div>
            <div><label>${t("set_poll")}</label><input id="set-poll" type="number" min="15" value="${esc(s.poll_interval_seconds)}"></div>
            <div><label>${t("set_max_sends")}</label><input id="set-max-sends" type="number" min="1" value="${esc(s.max_sends_per_tick || 5)}"></div>
            <div><label>${t("set_send_gap")}</label><input id="set-send-gap" type="number" min="0" step="0.5" value="${esc(s.send_gap_seconds || 7)}"></div>
            <div><label>${t("set_vary_icons")}</label><select id="set-vary-icons">
              <option value="1" ${s.vary_icons !== "0" ? "selected" : ""}>${t("vary_icons_on")}</option>
              <option value="0" ${s.vary_icons === "0" ? "selected" : ""}>${t("vary_icons_off")}</option></select></div>
            <div><label>${t("set_retention")}</label><input id="set-retention" type="number" value="${esc(s.data_retention_days)}"></div>
          </div>
          <button class="btn primary" style="margin-top:16px" onclick="saveSettings()">${t("btn_save")}</button>
        </div>
        <div class="card"><h3>${t("settings_ai")}</h3>
          <label>${t("ai_provider")}</label>
          <select id="set-ai-provider">
            <option value="builtin" ${s.ai_provider === "builtin" ? "selected" : ""}>${t("ai_builtin")}</option>
            <option value="openai_compatible" ${s.ai_provider === "openai_compatible" ? "selected" : ""}>${t("ai_external")}</option>
          </select>
          <div id="ai-external-fields" class="${s.ai_provider === "builtin" ? "hidden" : ""}">
          <label>${t("ai_base_url")}</label><input id="set-ai-url" value="${esc(s.ai_base_url)}">
          <label>${t("ai_model")}</label><input id="set-ai-model" value="${esc(s.ai_model)}">
          <label>${t("ai_key")}${s.ai_api_key_set ? " — " + t("key_saved") : ""}</label>
          <input id="set-ai-key" type="password" autocomplete="off">
          </div>
          <p class="hint">Bộ máy nội bộ: app tự soạn tin bằng mẫu thông minh có sẵn, miễn phí, không cần khoá. AI bên ngoài: dùng ChatGPT/Gemini qua API, tốn phí theo lượng dùng, tin tự nhiên hơn.</p>
          <button class="btn primary" style="margin-top:16px" onclick="saveSettings()">${t("btn_save")}</button>
        </div>
        <div class="card"><h3>Tự động trả lời khách hàng</h3>
          <label>Chế độ AI</label>
          <select id="set-auto-mode">
            <option value="auto" ${s.auto_reply_mode !== "review" ? "selected" : ""}>Tự động gửi ngay</option>
            <option value="review" ${s.auto_reply_mode === "review" ? "selected" : ""}>Soạn nháp, nhân viên duyệt mới gửi</option>
          </select>
          <div id="ai-drafts-box" style="margin:12px 0"></div>
          <label>Bật tự động trả lời khi khách nhắn tin</label>
          <select id="set-auto-reply">
            <option value="1" ${s.auto_reply_enabled === "1" ? "selected" : ""}>Bật</option>
            <option value="0" ${s.auto_reply_enabled !== "1" ? "selected" : ""}>Tắt</option>
          </select>
          <div class="form-grid">
            <div><label>Giờ yên lặng bắt đầu</label><input id="set-quiet-start" type="time" value="${esc(s.quiet_start || "22:00")}"></div>
            <div><label>Giờ yên lặng kết thúc</label><input id="set-quiet-end" type="time" value="${esc(s.quiet_end || "07:00")}"></div>
            <div><label>Tối đa tin chăm sóc mỗi Page mỗi ngày (0 = không giới hạn)</label>
            <input id="set-daily-limit" type="number" min="0" value="${esc(s.daily_limit_per_page || "0")}"></div>
          </div>
          <div class="action-row" style="margin:10px 0">
            <a class="btn small" href="/api/backup/download">Tải bản sao lưu dữ liệu</a>
          </div>
          <p class="hint">Sao lưu chứa toàn bộ khách hàng, chiến dịch, thương hiệu, sản phẩm. Token Pancake vẫn mã hoá trong bản sao lưu. Hãy lưu file ở nơi an toàn.</p>
          <label>Kiến thức sản phẩm và chính sách (mỗi dòng một ý: tên sản phẩm, giá, công dụng, giao hàng, đổi trả)</label>
          <textarea id="set-auto-knowledge" style="min-height:140px"
            placeholder="Ví dụ:&#10;Kem Much Moore 250g giá 350.000đ, dưỡng ẩm sâu&#10;Giao hàng toàn quốc 2-4 ngày, freeship đơn từ 500.000đ&#10;Đổi trả trong 7 ngày nếu lỗi sản xuất">${esc(s.auto_reply_knowledge || "")}</textarea>
          <p class="hint">App trả lời khách mới nhắn trong vòng đồng bộ 30 giây, xưng hô theo giới tính và tên khách. Khách khiếu nại hoặc cần nhân viên sẽ được chuyển cho người thật, app không tự trả lời. Chế độ Dry-run bật thì chỉ ghi log thử.</p>
          <button class="btn primary" style="margin-top:12px" onclick="saveSettings()">${t("btn_save")}</button>
        </div>
        <div class="card"><h3>${t("settings_keywords")}</h3>
          <label>${t("optout_keywords")}</label><textarea id="set-optout">${esc(s.optout_keywords)}</textarea>
          <label>${t("order_keywords")}</label><textarea id="set-order">${esc(s.order_keywords)}</textarea>
          <label>${t("webhook_secret")}${s.webhook_secret_set ? " — " + t("key_saved") : ""}</label>
          <input id="set-webhook" type="password" autocomplete="off">
          <button class="btn primary" style="margin-top:16px" onclick="saveSettings()">${t("btn_save")}</button>
        </div>
        <div class="card"><h3>${t("settings_update")}</h3>
          <p>${t("current_version")}: <b id="app-version">…</b></p>
          ${s.is_owner ? `<label>${t("update_url")}</label><input id="set-update-url" value="${esc(s.update_url || "")}" placeholder="https://.../update.json">` : ""}
          <div style="margin-top:12px;display:flex;gap:8px;flex-wrap:wrap">
            ${s.is_owner ? `<button class="btn" onclick="saveSettings()">${t("btn_save")}</button>` : ""}
            <button class="btn" onclick="checkUpdate()">${t("btn_check_update")}</button>
            <button class="btn primary hidden" id="btn-apply-update" onclick="applyUpdate()">${t("btn_apply_update")}</button>
          </div>
          <p id="update-status" style="margin-top:10px"></p>
        </div>
        <div class="card"><h3>${t("settings_security")}</h3>
          <label>${t("current_password")}</label><input id="pw-current" type="password" autocomplete="current-password">
          <label>${t("new_password")}</label><input id="pw-new" type="password" autocomplete="new-password">
          <button class="btn primary" style="margin-top:16px" onclick="changePassword()">${t("change_password")}</button>
        </div>
      </div>${auditHtml}`;
    syncThemeSetting();
    if (typeof loadAiDrafts === "function") loadAiDrafts();
    api("/api/me").then(d => { const v = $("#app-version"); if (v) v.textContent = d.version || ""; }).catch(() => {});
  },
};

/* ------------------------------------------------------------------ chi tiết khách */
async function openCustomer(id) {
  const d = await api("/api/customers/" + id);
  const c = d.customer;
  const drawer = $("#drawer");
  drawer.innerHTML = `
    <button class="btn small close-x" onclick="document.querySelector('#drawer').classList.add('hidden')">${t("btn_close")}</button>
    <h3>${esc(c.name)}</h3>
    <div style="margin:8px 0">${statusBadge(c.status)}
      <span class="badge ${c.eligible ? "b-success" : "b-cancelled"}">${t("eligible")}: ${c.eligible ? t("yes") : t("no") + " — " + esc(reasonText(c.eligibility_reason))}</span></div>
    <dl class="kv">
      <dt>${t("customer_id")}</dt><dd>#${c.id} · ${esc(c.psid || "—")}</dd>
      <dt>${t("conversation_id")}</dt><dd>${esc(c.conversation_id)}</dd>
      <dt>${t("col_page")}</dt><dd>${esc(c.page_name)} (${esc(t("mode_" + (c.page_mode || "sandbox")))})</dd>
      <dt>${t("col_product")}</dt><dd>${esc(c.product || "—")}</dd>
      <dt>${t("col_salesperson")}</dt><dd>${esc(c.assignee || c.salesperson || "—")}</dd>
      <dt>Số điện thoại</dt><dd>${c.phone ? `<a href="tel:${esc(c.phone)}">${esc(c.phone)}</a>` : "—"}</dd>
      <dt>Thẻ Pancake</dt><dd>${(() => { try { return JSON.parse(c.tags || "[]").join(", ") || "—"; } catch (e) { return "—"; } })()}</dd>
      ${c.birthday ? `<dt>Sinh nhật</dt><dd>${esc(c.birthday)}</dd>` : ""}
      ${c.notes ? `<dt>Ghi chú Pancake</dt><dd>${esc(c.notes)}</dd>` : ""}
      <dt>${t("col_last_customer")}</dt><dd>${fmtTime(c.last_customer_at)}</dd>
      <dt>${t("col_last_staff")}</dt><dd>${fmtTime(c.last_staff_at)}</dd>
      <dt>${t("window_expires")}</dt><dd>${fmtTime(c.window_expires_at)}</dd>
      <dt>${t("col_followups")}</dt><dd>${c.followups_sent} ${t("times")}</dd>
      <dt>${t("col_next")}</dt><dd>${fmtTime(c.next_followup_at)}</dd>
      <dt>${t("col_order")}</dt><dd>${c.order_status === "ordered" ? t("ordered") : t("not_ordered")}</dd>
      <dt>${t("gender")}</dt><dd>${can("customers.manage") ? `<select onchange="setGender(${c.id}, this.value)" style="width:auto">
        <option value="" ${!c.gender ? "selected" : ""}>${t("gender_auto")}</option>
        <option value="male" ${c.gender === "male" ? "selected" : ""}>${t("gender_male")}</option>
        <option value="female" ${c.gender === "female" ? "selected" : ""}>${t("gender_female")}</option></select>`
        : esc(c.gender || t("gender_auto"))}</dd>
      ${c.stop_reason ? `<dt>${t("stop_reason")}</dt><dd>${esc(reasonText(c.stop_reason))}</dd>` : ""}
    </dl>
    ${can("customers.manage") ? `<div class="action-row">
      ${c.paused ? `<button class="btn small" onclick="custAction(${c.id},'resume')">${t("btn_resume")}</button>`
        : `<button class="btn small" onclick="custAction(${c.id},'pause')">${t("btn_pause")}</button>`}
      ${c.excluded ? `<button class="btn small" onclick="custAction(${c.id},'include')">${t("btn_include")}</button>`
        : `<button class="btn small" onclick="custAction(${c.id},'exclude')">${t("btn_exclude")}</button>`}
      <button class="btn small" onclick="custAction(${c.id},'mark-order')">${t("btn_mark_order")}</button>
      <button class="btn small" onclick="custAction(${c.id},'mark-resolved')">${t("btn_resolved")}</button>
      <button class="btn small danger" onclick="custAction(${c.id},'opt-out')">${t("btn_optout")}</button>
    </div>` : ""}
    ${can("customers.manage") ? `<h3>${t("btn_ai")}</h3>
    <div class="action-row">
      <select id="ai-style" style="width:auto">
        <option value="friendly">${t("style_friendly")}</option>
        <option value="professional">${t("style_professional")}</option>
        <option value="sales">${t("style_sales")}</option>
      </select>
      <button class="btn small" onclick="aiMessage(${c.id})">${t("btn_ai")}</button>
      <button class="btn small primary" onclick="custAction(${c.id},'send-now')">${t("btn_send_now")}</button>
    </div>
    <textarea id="ai-output" placeholder="…"></textarea>` : ""}
    ${c.page_mode === "sandbox" && can("customers.manage") ? `<h3 style="margin-top:18px">${t("simulate_title")}</h3>
    <div class="action-row">
      <button class="btn small" onclick="simulate(${c.id},'reply')">${t("sim_reply")}</button>
      <button class="btn small" onclick="simulate(${c.id},'order')">${t("sim_order")}</button>
      <button class="btn small" onclick="simulate(${c.id},'optout')">${t("sim_optout")}</button>
      <button class="btn small" onclick="simulate(${c.id},'staff')">${t("sim_staff")}</button>
    </div>` : ""}
    <h3 style="margin-top:18px">${t("conversation")}</h3>
    <div class="chat">${c.messages.map(m => `<div class="msg ${esc(m.sender)}">${m.image_url ? `<a href="${esc(m.image_url)}" target="_blank" rel="noopener"><img src="${esc(m.image_url)}" style="max-width:100%;border-radius:12px;display:block;margin-bottom:6px" loading="lazy" alt="Ảnh trong đoạn chat"></a>` : ""}${esc(cleanMsg(m.body))}
      <div class="msg-meta">${esc(t("sender_" + m.sender))} · ${fmtTime(m.created_at)}</div></div>`).join("")}</div>
    <h3>${t("followup_history")}</h3>
    <div class="table-wrap"><table><tbody>
      ${c.history.map(h => `<tr><td>${fmtTime(h.sent_at || h.created_at)}</td>
        <td>${historyBadge(h.status)}</td><td>${esc(h.content)}</td></tr>`).join("")
        || `<tr><td class="empty">${t("empty_data")}</td></tr>`}
    </tbody></table></div>`;
  drawer.classList.remove("hidden");
}
async function setGender(id, gender) {
  try { await api(`/api/customers/${id}/set-gender`, { method: "POST", body: { gender } }); toast(t("saved")); }
  catch (e) { toast(e.message); }
}
async function custAction(id, action) {
  try {
    const r = await api(`/api/customers/${id}/${action}`, { method: "POST", body: {} });
    if (action === "send-now") {
      toast(r.sent ? "✓ " + (r.content || "") : reasonText(r.reason) + (r.detail ? ": " + r.detail : ""));
    } else toast(t("saved"));
    await openCustomer(id);
    if (VIEW === "customers") VIEWS.customers($("#view"));
  } catch (e) { toast(e.message); }
}
async function simulate(id, type) {
  try {
    await api(`/api/customers/${id}/simulate`, { method: "POST", body: { type } });
    toast(t("saved"));
    await openCustomer(id);
  } catch (e) { toast(e.message); }
}
async function aiMessage(id) {
  try {
    const r = await api(`/api/customers/${id}/ai-message`, { method: "POST",
      body: { style: $("#ai-style").value } });
    $("#ai-output").value = r.text;
  } catch (e) { toast(e.message); }
}
async function cancelSchedule(id) {
  await api(`/api/scheduled/${id}/cancel`, { method: "POST" });
  toast(t("saved")); go(VIEW);
}
async function deleteRow(kind, id) {
  if (!confirm(t("confirm_delete"))) return;
  try {
    await api(`/api/${kind}/${id}`, { method: "DELETE" });
    toast(t("deleted")); go(VIEW);
  } catch (e) { toast(e.message); }
}
async function toggleCampaign(id, active) {
  const c = CACHE.campaigns.find(x => x.id === id);
  await api(`/api/campaigns/${id}`, { method: "PUT", body: { ...c, active,
    page_ids: JSON.parse(c.page_ids || "[]"), steps: JSON.parse(c.steps || "[]"),
    work_days: JSON.parse(c.work_days || "[]") } });
  toast(t("saved")); go("campaigns");
}
async function pageAction(id, action) {
  try {
    const r = await api(`/api/pages/${id}/${action}`, { method: "POST", body: {} });
    toast("✓ " + JSON.stringify(r));
    go("pancake");
  } catch (e) { toast(e.message); go("pancake"); }
}
async function saveSettings() {
  try {
    await api("/api/settings", { method: "PUT", body: {
      language: $("#set-language").value, dry_run: $("#set-dry-run").value, care_all_customers: ($("#set-care-all") || {}).value || "1", update_url: ($("#set-update-url") || {}).value || "",
      timezone_offset_hours: $("#set-tz").value,
      messaging_window_hours: $("#set-window").value,
      max_sends_per_tick: ($("#set-max-sends") || {}).value || "5",
      send_gap_seconds: ($("#set-send-gap") || {}).value || "7",
      vary_icons: ($("#set-vary-icons") || {}).value || "1",
      poll_interval_seconds: $("#set-poll").value,
      data_retention_days: $("#set-retention").value,
      auto_reply_mode: ($("#set-auto-mode") || {}).value || "auto",
      quiet_start: ($("#set-quiet-start") || {}).value || "22:00",
      quiet_end: ($("#set-quiet-end") || {}).value || "07:00",
      daily_limit_per_page: ($("#set-daily-limit") || {}).value || "0",
      auto_reply_enabled: ($("#set-auto-reply") || {}).value || "0",
      auto_reply_knowledge: ($("#set-auto-knowledge") || {}).value || "",
      ai_provider: $("#set-ai-provider").value,
      ai_base_url: $("#set-ai-url").value,
      ai_model: $("#set-ai-model").value,
      ai_api_key: $("#set-ai-key").value,
      optout_keywords: $("#set-optout").value,
      order_keywords: $("#set-order").value,
      webhook_secret: $("#set-webhook").value,
    } });
    LANG = $("#set-language").value;
    localStorage.setItem("pac_lang", LANG);
    $("#lang-select").value = LANG;
    applyI18n(); renderNav();
    toast(t("saved")); go("settings");
  } catch (e) { toast(e.message); }
}
async function checkUpdate() {
  const st = $("#update-status");
  try {
    const r = await api("/api/update/check");
    $("#app-version").textContent = r.current_version;
    if (r.update_available) {
      st.textContent = "Có bản mới " + r.latest_version + (r.notes ? " — " + r.notes : "");
      $("#btn-apply-update").classList.remove("hidden");
    } else {
      st.textContent = "Đang dùng phiên bản mới nhất (" + r.current_version + ").";
      $("#btn-apply-update").classList.add("hidden");
    }
  } catch (e) { st.textContent = e.message; }
}
async function applyUpdate() {
  const st = $("#update-status");
  st.textContent = "Đang tải và áp dụng bản cập nhật…";
  try {
    const r = await api("/api/update/apply", { method: "POST", body: {} });
    st.textContent = r.updated
      ? "Đã cập nhật lên " + r.to_version + ". Hãy tắt app (nút Tắt ứng dụng) rồi mở lại để dùng bản mới. Dữ liệu và token giữ nguyên."
      : r.message;
    $("#btn-apply-update").classList.add("hidden");
  } catch (e) { st.textContent = e.message; }
}
async function changePassword() {
  try {
    await api("/api/change-password", { method: "POST", body: {
      current_password: $("#pw-current").value, new_password: $("#pw-new").value } });
    ME.must_change_password = 0;
    $("#must-change-banner").classList.add("hidden");
    toast(t("saved"));
  } catch (e) { toast(e.message); }
}

/* ------------------------------------------------------------------ biểu mẫu */
function openModal(html) {
  const m = $("#modal");
  m.innerHTML = `<div class="modal-card">${html}</div>`;
  m.classList.remove("hidden");
  m.onclick = e => { if (e.target === m) closeModal(); };
}
function closeModal() { $("#modal").classList.add("hidden"); }

function targetLabel(c) {
  if (!c || !c.target_mode || c.target_mode === "all") return t("target_all");
  if (c.target_mode === "custom") return `${c.target_from || "…"} → ${c.target_to || "…"}`;
  const lo = c.target_days_min, hi = c.target_days_max;
  if (lo === 0 && hi === 7) return t("target_recent7");
  if (lo === 0 && hi === 30) return t("target_recent30");
  if (lo === 30 && hi === 90) return t("target_old_1_3m");
  if (lo === 90 && (hi === null || hi === undefined)) return t("target_old_3m");
  return `${lo ?? 0}–${hi ?? "∞"} ${t("days_ago") || "ngày trước"}`;
}
function targetPreset(c) {
  if (!c || !c.target_mode || c.target_mode === "all") return "all";
  if (c.target_mode === "custom") return "custom";
  const lo = c.target_days_min, hi = c.target_days_max;
  if (lo === 0 && hi === 7) return "recent7";
  if (lo === 0 && hi === 30) return "recent30";
  if (lo === 30 && hi === 90) return "old_1_3m";
  if (lo === 90 && (hi === null || hi === undefined)) return "old_3m";
  return "custom";
}
function campaignForm(id) {
  api("/api/tags").then(r => {
    const dl = document.querySelector("#tag-list");
    if (dl) dl.innerHTML = (r.tags || []).map(x => `<option value="${esc(x)}">`).join("");
  }).catch(() => {});
  const c = id ? CACHE.campaigns.find(x => x.id === id) : null;
  const steps = c ? JSON.parse(c.steps || "[]") : [
    { delay_hours: 2, template_id: (CACHE.templates[0] || {}).id },
    { delay_hours: 12, template_id: (CACHE.templates[3] || CACHE.templates[0] || {}).id },
    { delay_hours: 20, template_id: (CACHE.templates[6] || CACHE.templates[0] || {}).id }];
  const pageIds = c ? JSON.parse(c.page_ids || "[]") : CACHE.pages.map(p => p.id);
  const workDays = c ? JSON.parse(c.work_days || "[]") : [0, 1, 2, 3, 4, 5, 6];
  const dayKeys = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
  openModal(`
    <h3>${c ? t("btn_edit") : t("btn_create")} — ${t("nav_campaigns")}</h3>
    <label>${t("campaign_name")}</label>
    <input id="cf-name" value="${esc(c ? c.name : "")}">
    <label>${t("campaign_pages")}</label>
    <div class="check-row">${CACHE.pages.map(p =>
      `<label><input type="checkbox" class="cf-page" value="${p.id}" ${pageIds.includes(p.id) ? "checked" : ""}> ${esc(p.name)}</label>`).join("")}</div>
    <div class="form-grid">
      <div><label>${t("campaign_group")}</label><select id="cf-group">
        ${["all", "price", "product", "hesitation"].map(g =>
          `<option value="${g}" ${c && c.customer_group === g ? "selected" : ""}>${t("group_" + g)}</option>`).join("")}
      </select></div>
      <div><label>${t("max_followups")}</label>
        <input id="cf-max" type="number" min="1" max="5" value="${c ? c.max_followups : 3}"></div>
      <div><label>${t("send_hours")} — ${t("step_n")} 1</label>
        <input id="cf-start" type="time" value="${c ? c.send_start : "07:00"}"></div>
      <div><label>${t("send_hours")} — ${t("step_n")} 2</label>
        <input id="cf-end" type="time" value="${c ? c.send_end : "22:00"}"></div>
      <div><label>${t("ai_style")}</label><select id="cf-style">
        ${["friendly", "professional", "sales"].map(s =>
          `<option value="${s}" ${c && c.ai_style === s ? "selected" : ""}>${t("style_" + s)}</option>`).join("")}
      </select></div>
      <div><label>${t("use_ai")}</label><div class="check-row">
        <label><input type="checkbox" id="cf-ai" ${c && c.use_ai ? "checked" : ""}> AI</label>
        <label><input type="checkbox" id="cf-active" ${!c || c.active ? "checked" : ""}> ${t("active")}</label>
      </div></div>
    </div>
    <div class="form-grid">
      <div><label>${t("target_range")}</label><select id="cf-target" onchange="document.querySelectorAll('.cf-custom-date').forEach(e=>e.classList.toggle('hidden', this.value!=='custom'))">
        ${[["all","target_all"],["recent7","target_recent7"],["recent30","target_recent30"],["old_1_3m","target_old_1_3m"],["old_3m","target_old_3m"],["custom","target_custom"]].map(([v,k]) =>
          `<option value="${v}" ${targetPreset(c) === v ? "selected" : ""}>${t(k)}</option>`).join("")}
      </select></div>
      <div><label>${t("target_basis")}</label><select id="cf-basis">
        <option value="last" ${!c || c.target_basis !== "first" ? "selected" : ""}>${t("basis_last")}</option>
        <option value="first" ${c && c.target_basis === "first" ? "selected" : ""}>${t("basis_first")}</option>
      </select></div>
      <div class="cf-custom-date ${targetPreset(c) === "custom" ? "" : "hidden"}"><label>${t("target_from")}</label>
        <input id="cf-from" type="date" value="${esc(c ? c.target_from || "" : "")}"></div>
      <div class="cf-custom-date ${targetPreset(c) === "custom" ? "" : "hidden"}"><label>${t("target_to")}</label>
        <input id="cf-to" type="date" value="${esc(c ? c.target_to || "" : "")}"></div>
    </div>
    <p class="muted">${t("target_hint")}</p>
    <div class="form-grid">
      <div><label>Thẻ Pancake bao gồm (chỉ gửi khách có thẻ này)</label>
        <input id="cf-include-tags" list="tag-list" placeholder="Ví dụ: Đã mua, VIP"
          value="${esc(c ? JSON.parse(c.include_tags || "[]").join(", ") : "")}"></div>
      <div><label>Thẻ Pancake loại trừ (không gửi khách có thẻ này)</label>
        <input id="cf-exclude-tags" list="tag-list" placeholder="Ví dụ: Đã chặn, Không quan tâm"
          value="${esc(c ? JSON.parse(c.exclude_tags || "[]").join(", ") : "")}"></div>
    </div>
    <datalist id="tag-list"></datalist>
    <p class="muted">Thẻ được đồng bộ tự động từ Pancake. Nhập nhiều thẻ cách nhau bằng dấu phẩy; để trống nếu không lọc theo thẻ.</p>
    <label>${t("work_days")}</label>
    <div class="check-row">${dayKeys.map((k, i) =>
      `<label><input type="checkbox" class="cf-day" value="${i}" ${workDays.includes(i) ? "checked" : ""}> ${t(k)}</label>`).join("")}</div>
    <label>${t("nav_schedule")}</label>
    <div id="cf-steps">${steps.map((s, i) => stepRow(s, i)).join("")}</div>
    <button class="btn small" onclick="addStepRow()">${t("add_step")}</button>
    <div class="action-row" style="margin-top:20px">
      <button class="btn primary" onclick="saveCampaign(${id || "null"})">${t("btn_save")}</button>
      <button class="btn" onclick="closeModal()">${t("btn_cancel")}</button>
    </div>`);
}
function stepRow(s, i) {
  return `<div class="step-row">
    <div><label>${t("step_n")} ${i + 1} — ${t("step_delay")}</label>
      <input type="number" step="0.5" min="0" class="cf-delay" value="${s.delay_hours}"></div>
    <div><label>${t("step_template")}</label><select class="cf-tpl">
      ${CACHE.templates.map(tpl =>
        `<option value="${tpl.id}" ${tpl.id === s.template_id ? "selected" : ""}>${esc(tpl.name)}</option>`).join("")}
    </select></div>
    <button class="btn small danger" onclick="this.parentElement.remove()">×</button>
  </div>`;
}
function addStepRow() {
  const wrap = $("#cf-steps");
  const i = wrap.children.length;
  wrap.insertAdjacentHTML("beforeend",
    stepRow({ delay_hours: 2, template_id: (CACHE.templates[0] || {}).id }, i));
}
async function saveCampaign(id) {
  const steps = [...document.querySelectorAll("#cf-steps .step-row")].map(row => ({
    delay_hours: parseFloat(row.querySelector(".cf-delay").value || 2),
    template_id: parseInt(row.querySelector(".cf-tpl").value) || null }));
  const body = {
    name: $("#cf-name").value.trim(),
    page_ids: [...document.querySelectorAll(".cf-page:checked")].map(x => parseInt(x.value)),
    customer_group: $("#cf-group").value,
    max_followups: parseInt($("#cf-max").value || 3),
    send_start: $("#cf-start").value, send_end: $("#cf-end").value,
    ai_style: $("#cf-style").value, use_ai: $("#cf-ai").checked,
    active: $("#cf-active").checked,
    work_days: [...document.querySelectorAll(".cf-day:checked")].map(x => parseInt(x.value)),
    steps };
  const preset = $("#cf-target").value;
  const ranges = { recent7: [0, 7], recent30: [0, 30], old_1_3m: [30, 90], old_3m: [90, null] };
  if (preset === "all") Object.assign(body, { target_mode: "all", target_days_min: null, target_days_max: null, target_from: "", target_to: "" });
  else if (preset === "custom") Object.assign(body, { target_mode: "custom", target_days_min: null, target_days_max: null,
    target_from: $("#cf-from").value, target_to: $("#cf-to").value });
  else Object.assign(body, { target_mode: "relative", target_days_min: ranges[preset][0], target_days_max: ranges[preset][1], target_from: "", target_to: "" });
  body.target_basis = $("#cf-basis").value;
  const parseTags = v => v.split(",").map(x => x.trim()).filter(Boolean);
  body.include_tags = parseTags($("#cf-include-tags").value);
  body.exclude_tags = parseTags($("#cf-exclude-tags").value);
  try {
    if (id) await api(`/api/campaigns/${id}`, { method: "PUT", body });
    else await api("/api/campaigns", { method: "POST", body });
    closeModal(); toast(t("saved")); go("campaigns");
  } catch (e) { toast(e.message); }
}

function templateForm(id) {
  const tpl = id ? CACHE.templates.find(x => x.id === id) : null;
  const cats = ["initial", "price", "product", "hesitation", "no_response", "reengagement", "window_closing", "general"];
  openModal(`
    <h3>${tpl ? t("btn_edit") : t("btn_create")} — ${t("nav_templates")}</h3>
    <label>${t("template_name")}</label><input id="tf-name" value="${esc(tpl ? tpl.name : "")}">
    <div class="form-grid">
      <div><label>${t("template_category")}</label><select id="tf-cat">
        ${cats.map(c => `<option value="${c}" ${tpl && tpl.category === c ? "selected" : ""}>${t("cat_" + c)}</option>`).join("")}
      </select></div>
      <div><label>${t("ai_style")}</label><select id="tf-style">
        ${["friendly", "professional", "sales"].map(s =>
          `<option value="${s}" ${tpl && tpl.style === s ? "selected" : ""}>${t("style_" + s)}</option>`).join("")}
      </select></div>
    </div>
    <label>${t("template_body")}</label>
    <textarea id="tf-body" style="min-height:130px">${esc(tpl ? tpl.body : "")}</textarea>
    <p class="hint">${esc(t("variables_hint"))}</p>
    <label>Ảnh kèm theo mẫu tin (không bắt buộc)</label>
    <input type="file" id="tf-image" accept="image/*">
    <div id="tf-image-preview">${tpl && tpl.image_data ?
      `<img src="${tpl.image_data}" style="max-width:220px;border-radius:12px;margin-top:8px">
       <button class="btn small danger" onclick="window._tplImage='';document.querySelector('#tf-image-preview').innerHTML=''">Xóa ảnh</button>` : ""}</div>
    <p class="hint">Ảnh sẽ được gửi ngay sau tin chữ (Pancake không cho gửi chữ và ảnh trong cùng một tin).</p>
    <div class="action-row" style="margin-top:16px">
      <button class="btn" onclick="aiTemplate()">${t("ai_generate_template")}</button>
      <button class="btn primary" onclick="saveTemplate(${id || "null"})">${t("btn_save")}</button>
      <button class="btn" onclick="closeModal()">${t("btn_cancel")}</button>
    </div>`);
}
async function aiTemplate() {
  const sample = { name: "Khách mẫu", product: "{{product_name}}" };
  try {
    const customers = await api("/api/customers");
    const first = customers.customers[0];
    if (first) {
      const r = await api(`/api/customers/${first.id}/ai-message`, { method: "POST",
        body: { style: $("#tf-style").value } });
      $("#tf-body").value = r.text
        .replace(first.name.split(" ").pop(), "{{customer_name}}")
        .replace(first.product, "{{product_name}}");
      return;
    }
  } catch (e) { toast(e.message); }
}
async function saveTemplate(id) {
  const body = { name: $("#tf-name").value.trim(), category: $("#tf-cat").value,
    style: $("#tf-style").value, body: $("#tf-body").value.trim() };
  const fileInput = $("#tf-image");
  if (fileInput && fileInput.files && fileInput.files[0]) {
    body.image_data = await new Promise(res => {
      const r = new FileReader();
      r.onload = () => res(r.result);
      r.readAsDataURL(fileInput.files[0]);
    });
  } else if (window._tplImage === "") {
    body.image_data = "";
  }
  window._tplImage = undefined;
  try {
    if (id) await api(`/api/templates/${id}`, { method: "PUT", body });
    else await api("/api/templates", { method: "POST", body });
    closeModal(); toast(t("saved")); go("templates");
  } catch (e) { toast(e.message); }
}

function pageForm(id) {
  const p = id ? CACHE.pages.find(x => x.id === id) : null;
  openModal(`
    <h3>${p ? t("btn_edit") : t("add_page")}</h3>
    <label>${t("page_name")}</label><input id="pf-name" value="${esc(p ? p.name : "")}">
    <label>${t("page_id")}</label><input id="pf-page-id" value="${esc(p ? p.page_id : "")}">
    <label>${t("page_mode")}</label><select id="pf-mode">
      <option value="live" ${p && p.mode === "live" ? "selected" : ""}>${t("mode_live")}</option>
      <option value="sandbox" ${p && p.mode === "sandbox" ? "selected" : ""}>${t("mode_sandbox")}</option>
    </select>
    <label>${t("page_token")}${p && p.has_token ? " — " + t("key_saved") + " (" + esc(p.token_masked) + ")" : ""}</label>
    <input id="pf-token" type="password" autocomplete="off">
    <p class="hint">${esc(t("pancake_howto"))}</p>
    <div class="action-row" style="margin-top:16px">
      <button class="btn primary" onclick="savePage(${id || "null"})">${t("btn_save")}</button>
      <button class="btn" onclick="closeModal()">${t("btn_cancel")}</button>
    </div>`);
}
async function savePage(id) {
  const body = { name: $("#pf-name").value.trim(), page_id: $("#pf-page-id").value.trim(),
    mode: $("#pf-mode").value, token: $("#pf-token").value.trim() };
  try {
    if (id) await api(`/api/pages/${id}`, { method: "PUT", body });
    else await api("/api/pages", { method: "POST", body });
    closeModal(); toast(t("saved")); go("pancake");
  } catch (e) { toast(e.message); }
}

/* ------------------------------------------------------------------ tài khoản */
function userForm(id) {
  const d = window._usersCache || { users: [], all_permissions: [] };
  const u = id ? d.users.find(x => x.id === id) : null;
  const perms = u ? u.permissions : ["dashboard.view", "customers.view"];
  openModal(`
    <h3>${u ? (u.active ? t("edit_user") : t("btn_approve")) : t("create_user")}</h3>
    <div class="form-grid">
      <div><label>${t("username")}</label>
        <input id="uf-username" value="${esc(u ? u.username : "")}" ${u ? "disabled" : ""}></div>
      <div><label>${t("display_name")}</label>
        <input id="uf-display" value="${esc(u ? u.display_name : "")}"></div>
      <div><label>${u ? t("reset_password") : t("password")}</label>
        <input id="uf-password" type="password" autocomplete="new-password"></div>
      <div><label>${t("role_label")}</label><select id="uf-role" onchange="
          document.querySelector('#uf-perms').style.opacity = this.value === 'admin' ? .35 : 1">
        <option value="staff" ${u && u.role === "staff" ? "selected" : ""}>${t("role_staff")}</option>
        <option value="admin" ${u && u.role === "admin" ? "selected" : ""}>${t("role_admin")}</option>
      </select></div>
    </div>
    <label>${t("permissions_label")}</label>
    <div id="uf-perms" class="check-row" style="flex-direction:column;gap:7px;align-items:flex-start">
      ${d.all_permissions.map(p => `<label>
        <input type="checkbox" class="uf-perm" value="${p}" ${perms.includes(p) ? "checked" : ""}>
        ${esc(t("perm_" + p))}</label>`).join("")}
    </div>
    <div class="check-row" style="margin-top:12px">
      <label><input type="checkbox" id="uf-active" ${!u || u.active ? "checked" : ""}>
        ${t("user_active")}</label>
    </div>
    <div class="action-row" style="margin-top:16px">
      <button class="btn primary" onclick="saveUser(${id || "null"})">${t("btn_save")}</button>
      <button class="btn" onclick="closeModal()">${t("btn_cancel")}</button>
    </div>`);
}
async function saveUser(id) {
  const body = {
    username: $("#uf-username").value.trim(),
    display_name: $("#uf-display").value.trim(),
    password: $("#uf-password").value,
    role: $("#uf-role").value,
    active: $("#uf-active").checked,
    permissions: [...document.querySelectorAll(".uf-perm:checked")].map(x => x.value),
  };
  try {
    if (id) await api(`/api/users/${id}`, { method: "PUT", body });
    else await api("/api/users", { method: "POST", body });
    closeModal(); toast(t("saved")); go("users");
  } catch (e) { toast(e.message); }
}
async function toggleUserActive(id, active) {
  const u = (window._usersCache.users || []).find(x => x.id === id);
  try {
    await api(`/api/users/${id}`, { method: "PUT", body: {
      display_name: u.display_name, role: u.role,
      permissions: u.permissions, active: !!active } });
    toast(t("saved")); go("users");
  } catch (e) { toast(e.message); }
}
async function deleteUser(id) {
  if (!confirm(t("confirm_delete"))) return;
  try {
    await api(`/api/users/${id}`, { method: "DELETE" });
    toast(t("deleted")); go("users");
  } catch (e) { toast(e.message); }
}

/* ------------------------------------------------------------------ thông báo + menu mobile */
function closeSidebar() {
  const sb = document.querySelector(".sidebar");
  if (sb) sb.classList.remove("open");
  const ov = $("#sidebar-overlay");
  if (ov) ov.classList.add("hidden");
}
let NOTIFICATIONS = [];
async function loadNotifications() {
  try {
    const d = await api("/api/notifications");
    NOTIFICATIONS = d.notifications;
    const badge = $("#notif-badge");
    badge.textContent = d.total > 99 ? "99+" : d.total;
    badge.classList.toggle("hidden", d.total === 0);
  } catch (e) { /* chưa đăng nhập hoặc không có quyền: bỏ qua */ }
}
function notifText(n) {
  const map = { due: "notif_due", pending_users: "notif_pending_users",
    page_error: "notif_page_error", replied: "notif_replied",
    converted: "notif_converted", failed: "notif_failed" };
  return t(map[n.type] || "notifications")
    .replace("{n}", n.count).replace("{name}", n.detail || "");
}
function toggleNotifications() {
  const panel = $("#notif-panel");
  const icons = { due: "🕐", pending_users: "👤", page_error: "⚠️",
    replied: "💬", converted: "🛒", failed: "❌" };
  panel.innerHTML = `<h4>${t("notifications")}</h4>` + (NOTIFICATIONS.length
    ? NOTIFICATIONS.map(n => `<div class="notif-item" onclick="go('${n.view}')">
        <span>${icons[n.type] || "🔔"}</span><span>${esc(notifText(n))}</span>
        <span class="muted">${fmtTime(n.time)}</span></div>`).join("")
    : `<div class="notif-item">${t("notif_empty")}</div>`);
  panel.classList.toggle("hidden");
  loadNotifications();
}

document.addEventListener("DOMContentLoaded", boot);

async function createBrand() {
  try {
    await api("/api/brands", { method: "POST", body: {
      name: $("#brand-name").value.trim(),
      knowledge: $("#brand-knowledge").value } });
    toast(t("saved")); go("brands");
  } catch (e) { toast(e.message); }
}
async function saveBrand(id) {
  try {
    await api("/api/brands/" + id, { method: "PUT", body: {
      knowledge: $("#brand-knowledge-" + id).value } });
    toast(t("saved"));
  } catch (e) { toast(e.message); }
}
async function deleteBrand(id) {
  if (!confirm("Xóa thương hiệu này? Fanpage sẽ trở về chưa gán.")) return;
  try { await api("/api/brands/" + id, { method: "DELETE" }); go("brands"); }
  catch (e) { toast(e.message); }
}
async function assignBrand(pageId, brandId) {
  try {
    const pages = await api("/api/pages");
    const p = (pages.pages || []).find(x => x.id === pageId);
    await api("/api/pages/" + pageId, { method: "PUT", body: {
      name: p.name, page_id: p.page_id, mode: p.mode,
      brand_id: brandId ? Number(brandId) : null } });
    toast(t("saved")); go("brands");
  } catch (e) { toast(e.message); }
}

async function createProduct() {
  try {
    await api("/api/products", { method: "POST", body: {
      name: $("#prod-name").value.trim(),
      brand_id: $("#prod-brand").value ? Number($("#prod-brand").value) : null,
      price_retail: Number($("#prod-retail").value || 0),
      price_promo: Number($("#prod-promo").value || 0),
      price_wholesale: Number($("#prod-wholesale").value || 0),
      sku: $("#prod-sku").value.trim(),
      category: $("#prod-cat").value.trim(),
      description: $("#prod-desc").value } });
    toast(t("saved")); go("products");
  } catch (e) { toast(e.message); }
}
async function deleteProduct(id) {
  if (!confirm("Xóa sản phẩm này khỏi catalog?")) return;
  try { await api("/api/products/" + id, { method: "DELETE" }); go("products"); }
  catch (e) { toast(e.message); }
}

async function loadAiDrafts() {
  const box = document.querySelector("#ai-drafts-box");
  if (!box) return;
  try {
    const d = await api("/api/ai-drafts");
    if (!d.drafts.length) { box.innerHTML = '<p class="muted">Không có nháp AI nào chờ duyệt.</p>'; return; }
    box.innerHTML = "<h4>Nháp AI chờ duyệt (" + d.drafts.length + ")</h4>" + d.drafts.map(x => `
      <div class="card" style="margin:8px 0">
        <b>${esc(x.customer_name)}</b> <span class="badge b-pending">${esc(x.intent)}</span>
        <p class="muted">Khách hỏi: ${esc(x.question)}</p>
        <textarea id="draft-${x.id}" style="min-height:70px">${esc(x.draft)}</textarea>
        <div class="action-row" style="margin-top:8px">
          <button class="btn small primary" onclick="approveDraft(${x.id})">Duyệt và gửi</button>
          <button class="btn small danger" onclick="rejectDraft(${x.id})">Bỏ nháp</button>
        </div></div>`).join("");
  } catch (e) { box.innerHTML = ""; }
}
async function approveDraft(id) {
  try {
    await api("/api/ai-drafts/" + id + "/approve", { method: "POST",
      body: { content: document.querySelector("#draft-" + id).value } });
    toast(t("saved")); loadAiDrafts();
  } catch (e) { toast(e.message); }
}
async function rejectDraft(id) {
  try { await api("/api/ai-drafts/" + id + "/reject", { method: "POST", body: {} }); loadAiDrafts(); }
  catch (e) { toast(e.message); }
}

async function orderDraftAction(id, action) {
  try { await api("/api/order-drafts/" + id + "/" + action, { method: "POST", body: {} }); go("orders"); }
  catch (e) { toast(e.message); }
}

async function runAiLab() {
  const box = document.querySelector("#lab-result");
  try {
    const r = await api("/api/ai-lab/test", { method: "POST", body: {
      question: document.querySelector("#lab-question").value,
      brand_id: document.querySelector("#lab-brand").value ?
        Number(document.querySelector("#lab-brand").value) : null } });
    box.innerHTML = `<p>Ý định: <span class="badge b-pending">${esc(r.intent)}</span>
      Quyết định: <b>${r.decision === "ESCALATE_TO_HUMAN" ? "Chuyển nhân viên" : "AI tự trả lời"}</b></p>
      <div class="msg system" style="max-width:100%">${esc(r.reply)}</div>`;
  } catch (e) { box.innerHTML = `<p class="error-text">${esc(e.message)}</p>`; }
}

async function createPromotion() {
  try {
    await api("/api/promotions", { method: "POST", body: {
      name: $("#promo-name").value.trim(),
      brand_id: $("#promo-brand").value ? Number($("#promo-brand").value) : null,
      content: $("#promo-content").value } });
    toast(t("saved")); go("promotions");
  } catch (e) { toast(e.message); }
}
async function togglePromotion(id) {
  try { await api("/api/promotions/" + id + "/toggle", { method: "POST", body: {} }); go("promotions"); }
  catch (e) { toast(e.message); }
}
async function deletePromotion(id) {
  if (!confirm("Xóa hẳn chương trình này? Nếu chỉ tạm dừng, hãy bấm Tắt để sau này bật lại.")) return;
  try { await api("/api/promotions/" + id, { method: "DELETE" }); go("promotions"); }
  catch (e) { toast(e.message); }
}

async function saveAutoReply() {
  try {
    const s = await api("/api/settings");
    await api("/api/settings", { method: "PUT", body: { ...s,
      auto_reply_mode: $("#ar-mode").value,
      quiet_start: $("#ar-quiet-start").value,
      quiet_end: $("#ar-quiet-end").value,
      daily_limit_per_page: $("#ar-daily-limit").value,
      silence_care_enabled: $("#ar-silence").value,
      silence_care_days: $("#ar-silence-days").value,
      auto_reply_knowledge: $("#ar-knowledge").value } });
    toast(t("saved")); go("autoreply");
  } catch (e) { toast(e.message); }
}
async function toggleAutoReply(on) {
  if (on && !confirm("Bật tự động trả lời khách hàng? Nếu đang Gửi thật, AI sẽ nhắn khách thật ngay khi khách nhắn tin.")) return;
  try {
    const s = await api("/api/settings");
    await api("/api/settings", { method: "PUT", body: { ...s, auto_reply_enabled: on ? "1" : "0" } });
    go("autoreply");
  } catch (e) { toast(e.message); }
}
async function toggleDryRun(dry) {
  if (!dry && !confirm("Chuyển sang GỬI THẬT? Tin chăm sóc và trả lời tự động sẽ gửi đến khách thật. Hãy chắc chắn đã kiểm tra log Dry-run.")) return;
  try {
    const s = await api("/api/settings");
    await api("/api/settings", { method: "PUT", body: { ...s, dry_run: dry ? "1" : "0" } });
    go("autoreply");
  } catch (e) { toast(e.message); }
}

function filterProducts() {
  const q = (document.querySelector("#prod-search").value || "").toLowerCase();
  const cat = document.querySelector("#prod-category").value;
  const range = document.querySelector("#prod-price").value;
  let shown = 0;
  document.querySelectorAll(".prod-row").forEach(row => {
    let ok = (!q || row.dataset.search.includes(q)) &&
             (!cat || row.dataset.category === cat);
    if (ok && range) {
      const [lo, hi] = range.split("-").map(Number);
      const price = Number(row.dataset.price || 0);
      ok = price >= lo && price <= hi;
    }
    row.style.display = ok ? "" : "none";
    if (ok) shown++;
  });
  document.querySelector("#prod-count").textContent = shown;
}

function switchCustomerTab(key, btn) {
  document.querySelectorAll(".cust-tab").forEach(x => x.style.display = "none");
  document.querySelector("#cust-tab-" + key).style.display = "";
  btn.parentElement.querySelectorAll("button").forEach(b => b.classList.remove("active"));
  btn.classList.add("active");
}

async function openProduct(id) {
  const d = await api("/api/products");
  const p = d.products.find(x => x.id === id);
  if (!p) { toast("Không tìm thấy sản phẩm"); return; }
  window._editProduct = p;
  const money = v => Number(v || 0).toLocaleString("vi-VN") + "đ";
  document.querySelector("#drawer").innerHTML = `
    <button class="btn small" onclick="closeDrawer()">Đóng</button>
    <h3 style="margin-top:12px">Chi tiết sản phẩm</h3>
    ${p.image_data ? `<img src="${p.image_data}" style="width:100%;max-height:300px;object-fit:contain;border-radius:14px;background:#fff">` : ""}
    <div style="display:flex;gap:8px;flex-wrap:wrap;margin:10px 0">
      ${(JSON.parse(p.extra_images || "[]")).map(src => `<img src="${src}" style="width:84px;height:84px;object-fit:cover;border-radius:10px">`).join("")}
    </div>
    <label>Thêm ảnh sản phẩm (chọn nhiều ảnh)</label>
    <input id="ep-extra-images" type="file" accept="image/*" multiple>
    <label>Tên sản phẩm</label><input id="ep-name" value="${esc(p.name)}">
    <div class="form-grid">
      <div><label>Mã SKU / Barcode</label><input id="ep-sku" value="${esc(p.sku || "")}"></div>
      <div><label>Phân loại</label><input id="ep-category" value="${esc(p.category || "")}"></div>
      <div><label>Giá bán lẻ (đ)</label><input id="ep-retail" type="number" value="${p.price_retail || 0}"></div>
      <div><label>Giá khuyến mãi (đ, 0 = không)</label><input id="ep-promo" type="number" value="${p.price_promo || 0}"></div>
    </div>
    <label>Mô tả / thành phần</label>
    <textarea id="ep-desc" style="min-height:110px">${esc(p.description || "")}</textarea>
    <label>Cách dùng / lưu ý tư vấn</label>
    <textarea id="ep-usage" style="min-height:80px">${esc(p.usage || "")}</textarea>
    <label>Đổi ảnh sản phẩm</label>
    <input id="ep-image" type="file" accept="image/*">
    <p class="hint">Giá hiện tại AI đang báo khách: <b>${money(p.price_promo || p.price_retail)}</b>.
    Sửa xong bấm Lưu, AI sẽ dùng thông tin mới ngay.</p>
    <button class="btn primary" onclick="saveProduct()">Lưu thay đổi</button>`;
  document.querySelector("#drawer").classList.remove("hidden");
}
async function saveProduct() {
  const p = window._editProduct;
  const body = { ...p,
    name: document.querySelector("#ep-name").value.trim(),
    sku: document.querySelector("#ep-sku").value.trim(),
    category: document.querySelector("#ep-category").value.trim(),
    price_retail: Number(document.querySelector("#ep-retail").value || 0),
    price_promo: Number(document.querySelector("#ep-promo").value || 0),
    description: document.querySelector("#ep-desc").value,
    usage: document.querySelector("#ep-usage").value };
  const extraFiles = document.querySelector("#ep-extra-images").files;
  if (extraFiles.length) {
    const existing = JSON.parse(p.extra_images || "[]");
    for (const f of extraFiles) {
      existing.push(await new Promise(res => {
        const r = new FileReader(); r.onload = () => res(r.result); r.readAsDataURL(f);
      }));
    }
    body.extra_images = JSON.stringify(existing);
  }
  const file = document.querySelector("#ep-image").files[0];
  if (file) {
    body.image_data = await new Promise(res => {
      const r = new FileReader(); r.onload = () => res(r.result); r.readAsDataURL(file);
    });
  }
  try {
    await api("/api/products/" + p.id, { method: "PUT", body });
    toast(t("saved")); closeDrawer(); go("products");
  } catch (e) { toast(e.message); }
}

function closeDrawer() {
  const d = document.querySelector("#drawer");
  if (d) { d.classList.add("hidden"); d.innerHTML = ""; }
}

function filterCustomerDetailPage() {
  const page = document.querySelector("#cust-detail-page").value;
  const q = (document.querySelector("#cust-detail-search").value || "").toLowerCase();
  document.querySelectorAll(".cust-detail-row").forEach(row => {
    const ok = (!page || row.dataset.page === page) &&
               (!q || row.dataset.search.includes(q));
    row.style.display = ok ? "" : "none";
  });
}

/* Lọc theo Page dùng chung cho mọi đầu mục */
function injectPageFilter(el) {
  if (document.querySelector("#global-page-filter")) return;
  const bar = document.createElement("div");
  bar.className = "card";
  bar.style.cssText = "display:flex;gap:12px;align-items:end;margin-bottom:14px;padding:12px 16px";
  bar.innerHTML = `<div style="min-width:280px"><label>Lọc theo Page</label>
    <select id="global-page-filter" onchange="applyGlobalPageFilter()">
      <option value="">Tất cả Page</option>
      ${CACHE.pages.map(p => `<option value="${esc(p.name)}">${esc(p.name)}</option>`).join("")}
    </select></div>
    <span class="hint" id="global-page-note">Đang xem dữ liệu của tất cả Page</span>`;
  el.prepend(bar);
}
function applyGlobalPageFilter() {
  const page = document.querySelector("#global-page-filter").value;
  document.querySelector("#global-page-note").textContent =
    page ? "Đang lọc dữ liệu của Page: " + page : "Đang xem dữ liệu của tất cả Page";
  // Lọc các hàng có gắn Page; hàng không gắn Page (mẫu tin, sản phẩm chung) vẫn hiện
  document.querySelectorAll("#view tr, #view .card").forEach(node => {
    if (node.querySelector("#global-page-filter")) return;
    const text = node.textContent || "";
    const mentionsPage = CACHE.pages.some(p => text.includes(p.name));
    if (!page || !mentionsPage || text.includes(page)) {
      if (node.dataset.pageHidden) { node.style.display = ""; delete node.dataset.pageHidden; }
    } else {
      node.style.display = "none"; node.dataset.pageHidden = "1";
    }
  });
  // Đồng bộ với bộ lọc Page riêng của Chi tiết khách hàng nếu có
  const own = document.querySelector("#cust-detail-page");
  if (own) { own.value = page; filterCustomerDetailPage(); }
}

function filterTemplates() {
  const cat = document.querySelector("#tpl-page-filter").value;
  document.querySelectorAll(".tpl-card").forEach(card => {
    card.style.display = (!cat || card.dataset.category === cat) ? "" : "none";
  });
}

function switchTemplateSection(section, btn) {
  btn.parentElement.querySelectorAll("button").forEach(b => b.classList.remove("active"));
  btn.classList.add("active");
  document.querySelectorAll(".tpl-card").forEach(card => {
    card.style.display = card.dataset.section === section ? "" : "none";
  });
}

const GUIDE_STEPS = [
  ["Tổng quan", "Nè nè, ở đây bạn xem nhanh số khách, tin đã gửi, khách phản hồi và đơn hàng theo ngày. Lọc theo Page ở trên cùng để xem riêng từng Page."],
  ["Khách hàng", "Đây là nhà của các khách yêu, danh sách đồng bộ từ Pancake mỗi 30 giây. Bấm vào khách để xem hội thoại, ảnh, thẻ, số điện thoại và ghi chú."],
  ["Chi tiết khách hàng", "Khách chia 4 tab: đã mua, chưa mua có số điện thoại, chưa mua cần chăm sóc, đã chặn Page. Lọc theo Page và tìm theo tên hoặc số điện thoại."],
  ["Tự động chăm sóc", "Bật tắt chăm sóc tự động, xem khách sắp đến lượt gửi tin. App chăm sóc mọi khách trừ khách chặn Page hoặc từ chối nhận tin."],
  ["Chiến dịch", "Tạo chiến dịch chăm sóc theo khoảng thời gian khách nhắn, lọc theo thẻ Pancake gồm và loại trừ, xem tiến độ gửi."],
  ["Mẫu tin nhắn", "Hai phần: mẫu chăm sóc khách và kịch bản tư vấn khách mới theo từng Page, từng sản phẩm. Anh sửa mẫu, AI dùng bản anh duyệt."],
  ["Quản lý thương hiệu", "Tạo thương hiệu, nhập kiến thức AI và gắn Page vào thương hiệu để AI tư vấn đúng từng Page, không lẫn giá và chính sách."],
  ["Quản lý sản phẩm", "Kho sản phẩm kèm ảnh, giá, mô tả. Lọc theo phân loại và khoảng giá, bấm Chi tiết để sửa thông tin và thêm nhiều ảnh."],
  ["Chương trình ưu đãi", "Thêm ưu đãi, bật chương trình đang chạy, tắt chương trình hết hạn, bật lại khi dùng tiếp. AI chỉ giới thiệu ưu đãi đang bật."],
  ["Tự động trả lời", "Bật tắt AI trả lời khách mới, chọn duyệt nháp hoặc tự gửi, giờ yên lặng, hỏi han khách im lặng. Tắt là app không tự gửi tin nào."],
  ["AI Lab", "Phòng thử AI: nhập câu hỏi mẫu, xem AI hiểu ý định gì và soạn câu trả lời ra sao, không gửi cho khách thật."],
  ["Trợ lý chốt đơn", "Khách có ý định mua, app tạo đơn nháp để nhân viên xác nhận. App không tự tạo đơn thật khi chưa kết nối POS."],
  ["Lịch sử hoạt động", "Xem mọi tin đã gửi, lỗi gửi và lý do. Kiểm tra tại đây trước khi bật gửi thật."],
  ["Báo cáo", "Thống kê hiệu quả chăm sóc theo ngày, chiến dịch và Page, xuất file khi cần."],
  ["Kết nối Pancake", "Thêm Page bằng Page ID và token lấy trong Pancake, kiểm tra kết nối và đồng bộ. Token chỉ nhập trong app, không gửi qua chat."],
  ["Cài đặt", "Giao diện sáng tối, chế độ Dry-run gửi thật, cập nhật phần mềm, sao lưu dữ liệu và bật lại hướng dẫn này."],
];
const GUIDE_TARGETS = ["dashboard","customers","customer_detail","automation","campaigns","templates","brands","products","promotions","autoreply","ailab","orders","history","reports","pancake","settings"];
let guideVoice = false;
function guideSpeak(text) {
  if (!guideVoice || !window.speechSynthesis) return;
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.lang = "vi-VN"; u.pitch = 1.6; u.rate = 1.02;
  const voices = speechSynthesis.getVoices().filter(v => v.lang && v.lang.startsWith("vi"));
  const female = voices.find(v => /female|nữ|hoaimy|linh/i.test(v.name)) || voices[0];
  if (female) u.voice = female;
  speechSynthesis.speak(u);
}
function showGuide(step) {
  step = step || 0;
  if (step === 0 && !localStorage.getItem("pac_guide_voice_asked")) {
    showGuideChoice();
    return;
  }
  const [title, body] = GUIDE_STEPS[step];
  const target = document.querySelector(`[data-view="${GUIDE_TARGETS[step]}"]`);
  document.querySelectorAll(".guide-highlight").forEach(e => e.classList.remove("guide-highlight"));
  let top = 90, left = 260;
  if (target) {
    target.classList.add("guide-highlight");
    target.scrollIntoView({block: "center"});
    const r = target.getBoundingClientRect();
    top = Math.max(16, Math.min(r.top - 10, innerHeight - 300));
    left = r.right + 18;
  }
  let tour = document.querySelector("#guide-tour");
  if (!tour) { tour = document.createElement("div"); tour.id = "guide-tour"; document.body.appendChild(tour); }
  tour.innerHTML = `
    <div class="guide-mascot" aria-hidden="true">
      <div class="mascot-body"><div class="mascot-eye left"></div><div class="mascot-eye right"></div>
      <div class="mascot-cheek left"></div><div class="mascot-cheek right"></div>
      <div class="mascot-mouth"></div><div class="mascot-arm"></div></div>
    </div>
    <div class="guide-bubble">
      <b>${title}</b> <span class="hint">(${step + 1}/${GUIDE_STEPS.length})</span>
      <p>${body}</p>
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px">
        ${step > 0 ? `<button class="btn" onclick="showGuide(${step - 1})">Quay lại</button>` : ""}
        ${step < GUIDE_STEPS.length - 1
          ? `<button class="btn primary" onclick="showGuide(${step + 1})">Tiếp theo nè</button>`
          : `<button class="btn primary" onclick="finishGuide()">Hoàn thành</button>`}
        <button class="btn" onclick="finishGuide()">Bỏ qua</button>
      </div>
    </div>`;
  tour.style.top = top + "px";
  tour.style.left = Math.min(left, innerWidth - 430) + "px";
  guideSpeak(title + ". " + body);
}
function showGuideChoice() {
  let tour = document.querySelector("#guide-tour");
  if (!tour) { tour = document.createElement("div"); tour.id = "guide-tour"; document.body.appendChild(tour); }
  tour.style.top = "90px"; tour.style.left = "270px";
  tour.innerHTML = `
    <div class="guide-mascot" aria-hidden="true"><div class="mascot-body">
      <div class="mascot-eye left"></div><div class="mascot-eye right"></div>
      <div class="mascot-cheek left"></div><div class="mascot-cheek right"></div>
      <div class="mascot-mouth"></div><div class="mascot-arm"></div></div></div>
    <div class="guide-bubble">
      <b>Xin chào, mình là Bé P-Care nè!</b>
      <p>Mình sẽ dắt bạn đi tham quan từng chức năng của P-Care Auto như một hướng dẫn viên nhỏ xinh. Bạn muốn mình nói bằng giọng dễ thương, hay đọc chữ trong bong bóng thoại?</p>
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px">
        <button class="btn primary" onclick="chooseGuideVoice(true)">Nghe giọng nói</button>
        <button class="btn" onclick="chooseGuideVoice(false)">Đọc văn bản</button>
        <button class="btn" onclick="finishGuide()">Bỏ qua hướng dẫn</button>
      </div>
    </div>`;
}
function chooseGuideVoice(voice) {
  guideVoice = voice;
  localStorage.setItem("pac_guide_voice_asked", "1");
  showGuide(0);
}
function finishGuide() {
  localStorage.setItem("pac_guide_done", "1");
  if (window.speechSynthesis) speechSynthesis.cancel();
  document.querySelectorAll(".guide-highlight").forEach(e => e.classList.remove("guide-highlight"));
  const tour = document.querySelector("#guide-tour");
  if (tour) tour.remove();
  closeDrawer();
}
