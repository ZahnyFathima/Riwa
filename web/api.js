// Throwaway UI helper: fetch wrapper that keeps the access JWT in memory and refreshes it.
// The refresh token lives in an httpOnly cookie the browser sends to /api/v1/auth only.
"use strict";

const Rawi = (() => {
  let accessToken = null;
  let me = null;

  async function raw(method, path, body, isForm) {
    const headers = {};
    if (accessToken) headers["Authorization"] = "Bearer " + accessToken;
    let payload;
    if (isForm) payload = body;
    else if (body !== undefined) { headers["Content-Type"] = "application/json"; payload = JSON.stringify(body); }
    return fetch(path, { method, headers, body: payload, credentials: "same-origin" });
  }

  async function refresh() {
    const r = await fetch("/api/v1/auth/refresh", { method: "POST", credentials: "same-origin" });
    if (!r.ok) { accessToken = null; me = null; return false; }
    const data = await r.json();
    accessToken = data.access_token; me = data.user;
    return true;
  }

  async function call(method, path, body, isForm) {
    let r = await raw(method, path, body, isForm);
    if (r.status === 401 && path.indexOf("/api/v1/auth/") !== 0 && await refresh()) {
      r = await raw(method, path, body, isForm);
    }
    if (r.status === 204) return null;
    const type = r.headers.get("content-type") || "";
    const data = type.includes("application/json") ? await r.json() : await r.blob();
    if (!r.ok) {
      const err = new Error((data && data.error && data.error.message) || ("HTTP " + r.status));
      err.code = data && data.error && data.error.code; err.details = data && data.error && data.error.details;
      throw err;
    }
    return data;
  }

  async function login(email, password) {
    const data = await call("POST", "/api/v1/auth/login", { email, password });
    accessToken = data.access_token; me = data.user; return me;
  }

  async function register(payload) {
    const data = await call("POST", "/api/v1/auth/register", payload);
    accessToken = data.access_token; me = data.user; return me;
  }

  async function logout() {
    try { await call("POST", "/api/v1/auth/logout"); } catch (e) { /* ignore */ }
    accessToken = null; me = null; location.href = "/#login";
  }

  // Require a logged-in user of `role`; otherwise go to the login page.
  async function boot(role) {
    if (!accessToken && !(await refresh())) { location.href = "/"; return null; }
    if (role && me.role !== role) { location.href = "/"; return null; }
    return me;
  }

  async function download(path, filename) {
    const blob = await call("GET", path);
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = filename; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  }

  return { call, get: (p) => call("GET", p), post: (p, b) => call("POST", p, b), put: (p, b) => call("PUT", p, b),
           patch: (p, b) => call("PATCH", p, b), del: (p) => call("DELETE", p),
           upload: (kind, file) => { const fd = new FormData(); fd.append("kind", kind); fd.append("file", file);
                                     return call("POST", "/api/v1/uploads", fd, true); },
           login, register, logout, boot, refresh, download, me: () => me };
})();

// ---- tiny DOM helpers (textContent only: user data is never parsed as HTML) ----
function el(tag, attrs, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "onclick" || k === "onsubmit" || k === "onchange") e.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null && v !== false) e.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined) continue;
    e.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return e;
}

function fmt(v) {
  if (v === null || v === undefined) return "";
  if (v === true) return "Yes";
  if (v === false) return "No";
  if (typeof v === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d/.test(v)) {
    const d = new Date(v); if (!isNaN(d)) return d.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
  }
  if (Array.isArray(v)) return v.map(fmt).join(", ");
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

// rows: array of objects. cols: optional list of keys. actions(row) -> array of nodes.
function table(rows, cols, actions) {
  if (!rows || rows.length === 0) return el("p", { class: "muted" }, "Nothing here.");
  cols = cols || Object.keys(rows[0]);
  const head = el("tr", {}, cols.map((c) => el("th", {}, colLabel(c))), actions ? el("th", {}, "") : null);
  const body = rows.map((r) => el("tr", {}, cols.map((c) => el("td", {}, fmt(r[c]))),
                                  actions ? el("td", { class: "actions" }, actions(r)) : null));
  return el("table", {}, el("thead", {}, head), el("tbody", {}, body));
}

// "price_aed" -> "Price (AED)", "name_en" -> "Name (EN)"
function colLabel(c) {
  const words = c.split("_");
  const last = words[words.length - 1];
  const tag = ["en", "ar", "aed", "id", "url"].includes(last) && words.length > 1 ? words.pop().toUpperCase() : null;
  const text = words.join(" ");
  return text.charAt(0).toUpperCase() + text.slice(1) + (tag ? ` (${tag})` : "");
}

// Dashboard layout: each <h2> and what follows it becomes a card; "New/Create/Register" forms fold behind a button.
function polish(root) {
  if (!(root instanceof HTMLElement) || !root.querySelector(":scope > h2")) return;
  const sections = [];
  let cur = null;
  for (const child of [...root.children]) {
    if (child.tagName === "H2") { cur = { h2: child, body: [] }; sections.push(cur); }
    else if (cur) cur.body.push(child);
  }
  for (const { h2, body } of sections) {
    const card = el("section", { class: "panel" });
    h2.before(card);
    const isCreate = /^(new|create|register)\b/i.test(h2.textContent) && body.some((b) => b.classList.contains("form"));
    if (isCreate) {
      const inner = el("div", { class: "hidden" }, body);
      const toggle = button("+ " + h2.textContent, () => { inner.classList.toggle("hidden"); toggle.classList.toggle("hidden"); }, "secondary add");
      h2.remove();
      card.classList.add("panel-create");
      card.append(toggle, inner);
    } else {
      card.append(el("div", { class: "panel-head" }, h2), ...body);
    }
  }
}

function show(target, ...nodes) {
  const t = typeof target === "string" ? document.getElementById(target) : target;
  t.replaceChildren(...nodes);
  if (t.id === "main") nodes.forEach(polish);
}

function flash(msg, isError) {
  const f = document.getElementById("flash");
  if (!f) { alert(msg); return; }
  f.textContent = msg; f.className = isError ? "flash error" : "flash";
  clearTimeout(flash._t); flash._t = setTimeout(() => { f.textContent = ""; f.className = "flash"; }, 6000);
}

// Wrap an async handler so errors show in the flash bar.
function safe(fn) {
  return async (...args) => {
    try { await fn(...args); } catch (e) {
      const details = e.details ? " " + e.details.map((d) => d.loc.slice(1).join(".") + ": " + d.msg).join("; ") : "";
      flash(e.message + details, true);
    }
  };
}

// Build a simple form from field specs: [name, label, type, options]
function form(fields, submitLabel, onSubmit) {
  const f = el("form", { class: "form" });
  for (const [name, label, type, opts] of fields) {
    let input;
    if (type === "select") input = el("select", { name }, (opts || []).map((o) => el("option", { value: o }, o)));
    else if (type === "textarea") input = el("textarea", { name, rows: 3 });
    else if (type === "checkbox") input = el("input", { name, type: "checkbox" });
    else input = el("input", { name, type: type || "text", step: type === "number" ? "any" : undefined });
    f.append(el("label", {}, label, input));
  }
  f.append(el("button", { type: "submit" }, submitLabel));
  f.addEventListener("submit", safe(async (ev) => {
    ev.preventDefault();
    const out = {};
    for (const [name, , type] of fields) {
      const input = f.elements[name];
      if (type === "checkbox") out[name] = input.checked;
      else if (input.value === "") continue;
      else if (type === "number") out[name] = Number(input.value);
      else if (type === "list") out[name] = input.value.split(",").map((s) => s.trim()).filter(Boolean);
      else if (type === "datetime-local") out[name] = new Date(input.value).toISOString();
      else if (type === "json") out[name] = JSON.parse(input.value);
      else out[name] = input.value;
    }
    await onSubmit(out, f);
  }));
  return f;
}

function button(label, handler, cls) { return el("button", { type: "button", class: cls || "", onclick: safe(handler) }, label); }

function nav(sections, render) {
  const n = el("nav", {});
  const select = (key) => {
    for (const b of n.querySelectorAll("button[data-key]")) b.classList.toggle("active", b.dataset.key === key);
  };
  for (const [key, label] of sections) {
    const b = button(label, () => { select(key); return render(key); }, "nav-item");
    b.dataset.key = key; n.append(b);
  }
  n.append(el("div", { class: "nav-spacer" }), button("Log out", () => Rawi.logout(), "nav-item logout"));
  const who = document.getElementById("who");
  const me = Rawi.me();
  if (who && me) who.textContent = me.email;
  select(sections[0][0]);
  return n;
}

// Shared message-thread view (business + creator portals).
async function threadsView() {
  const threads = await Rawi.get("/api/v1/threads");
  const out = el("div", {}, el("h2", {}, "Messages"));
  const pane = el("div", { class: "card" }, el("p", { class: "muted" }, "Pick a thread."));
  out.append(table(threads, ["gig_title_en", "business_name_en", "student_name", "last_message_at"], (t) => [
    button("Open", async () => {
      const page = await Rawi.get(`/api/v1/threads/${t.id}/messages?page_size=100`);
      const msgs = page.items.slice().reverse();
      pane.replaceChildren(
        el("h3", {}, t.gig_title_en || "Thread"),
        ...msgs.map((m) => el("p", {}, el("strong", {}, m.sender_user_id === Rawi.me().id ? "You" : "Them"), ": ", m.body,
                                m.was_redacted ? el("span", { class: "muted" }, " (contact details hidden)") : null,
                                m.sender_user_id !== Rawi.me().id ? button("Report", async () => {
                                  const reason = prompt("Why are you reporting this message?"); if (!reason) return;
                                  await Rawi.post("/api/v1/reports", { target_type: "message", target_id: m.id, reason });
                                  flash("Reported. An organiser will review it.");
                                }, "secondary") : null)),
        form([["body", "Message", "textarea"]], "Send", async (d) => {
          await Rawi.post(`/api/v1/threads/${t.id}/messages`, d); flash("Sent");
        }));
    }),
  ]), pane);
  return out;
}

async function notificationsView() {
  const page = await Rawi.get("/api/v1/me/notifications?page_size=50");
  await Rawi.post("/api/v1/me/notifications/read");
  return el("div", {}, el("h2", {}, "Notifications"), table(page.items, ["created_at", "template_key", "payload", "read_at"]));
}

function statusBanner(me) {
  if (me.status === "active") return null;
  const box = el("div", { class: "card" }, el("strong", {}, `Account status: ${me.status}`),
    me.status_note ? el("p", {}, me.status_note) : null,
    me.status === "pending" ? el("p", { class: "muted" }, "An organiser will review your profile. Until then you can only edit your profile.") : null);
  if (me.status === "rejected") box.append(button("Resubmit for approval", async () => { await Rawi.post("/api/v1/me/resubmit"); location.reload(); }));
  return box;
}
