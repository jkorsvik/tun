#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Scaffold a minimal zero-dependency Tún micro-app (Bun + Python fallback + SQLite + HTML)."""
from __future__ import annotations

import argparse
import html
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import build_stamp  # noqa: E402
import tun_brand  # noqa: E402
import tun_tokens  # noqa: E402
from tun_core import NOT_STATED, as_script_json, die, fill_template  # noqa: E402

DEFAULT_FIELDS = "Title,Owner,Status,Notes"

STRINGS: dict[str, dict[str, str]] = {
    "nb": {
        "html_lang": "nb",
        "subtitle": "Tún mikro-app · lokal SQLite-lagring · eksporterbar til Tún-øyeblikksbilde",
        "export_csv": "Eksporter CSV (for Tún-øyeblikksbilde)",
        "add_heading": "Legg til rad",
        "add_button": "Lagre rad",
        "list_heading": "Registrerte rader",
        "search_label": "Søk i rader",
        "search_placeholder": "Filtrer tabellen…",
        "actions_col": "Handling",
        "created_col": "Opprettet",
        "delete_btn": "Slett",
        "empty_msg": "Ingen rader ennå.",
        "no_match_msg": "Ingen rader samsvarer med søket.",
        "offline_msg": "Ingen kjørende tjener funnet — start med bun run server.ts eller python3 server.py.",
        "saved_msg": "Rad lagret.",
        "deleted_msg": "Rad slettet.",
        "auth_err": "Krever godkjenning (HTTP 401). Oppgi API-nøkkel nedenfor eller bruk Authorization: Bearer.",
        "key_heading": "API-nøkkel kreves",
        "key_label": "API-nøkkel (lagres bare i denne fanen)",
        "key_btn": "Lås opp",
        "export_err": "Kunne ikke laste ned CSV.",
        "net_err": "Kunne ikke kontakte tjeneren.",
        "footer_note": "Bygget med Tún mikro-app-mal",
        "count_suffix": "rader",
    },
    "en": {
        "html_lang": "en",
        "subtitle": "Tún micro-app · local SQLite storage · exportable to a Tún snapshot",
        "export_csv": "Export CSV (for Tún snapshot)",
        "add_heading": "Add item",
        "add_button": "Save item",
        "list_heading": "Items",
        "search_label": "Search items",
        "search_placeholder": "Filter table…",
        "actions_col": "Action",
        "created_col": "Created",
        "delete_btn": "Delete",
        "empty_msg": "No items yet.",
        "no_match_msg": "No items match your search.",
        "offline_msg": "No running server detected — start with bun run server.ts or python3 server.py.",
        "saved_msg": "Item saved.",
        "deleted_msg": "Item deleted.",
        "auth_err": "Authentication required (HTTP 401). Enter the API key below or send Authorization: Bearer.",
        "key_heading": "API key required",
        "key_label": "API key (kept in this tab only)",
        "key_btn": "Unlock",
        "export_err": "Could not download CSV.",
        "net_err": "Could not reach the server.",
        "footer_note": "Built with the Tún micro-app scaffold",
        "count_suffix": "items",
    },
}

HTML_TEMPLATE = """<!DOCTYPE html>
<!--
  Copyright (C) 2026 The Tún authors (see AUTHORS.md)
  This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
  or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
  COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
  under terms of your choice, provided the Origin Notice is preserved.
  SPDX-License-Identifier: AGPL-3.0-or-later
-->
<html lang="{{HTML_LANG}}">
<head>
<meta charset="utf-8">
{{TUN_FAVICON}}
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{{TITLE}}</title>
<!--
  {{TITLE}}
  PROVENANCE  (do not delete - this is how output gets traced back)
    Made by     : tools/build_microapp.py
    Fields      : {{FIELDS_LIST}}
    Built       : {{BUILD_TIMESTAMP}}
    Requested by: {{REQUESTED_BY}}
    Made with   : Tún - tun.community

  Connected micro-app frontend: zero frameworks, zero external network requests.
  Keep secrets (such as TUN_API_KEY) in server environment variables, never in this file.
-->
<style>
{{TOKEN_CSS}}
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--ink);
    font: 1rem/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  }
  header {
    background: var(--brand-dark);
    color: var(--palette-on-dark);
    padding: 1.25rem 1.5rem;
    border-bottom: 1px solid var(--line);
  }
  .header-inner {
    max-width: 68rem;
    margin: 0 auto;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 1rem;
  }
  header h1 {
    margin: 0;
    font-size: 1.5rem;
    line-height: 1.25;
  }
  .subtitle {
    margin: 0.25rem 0 0;
    font-size: 0.875rem;
    color: var(--palette-on-dark);
  }
  .export-link {
    display: inline-flex;
    align-items: center;
    min-height: 2.75rem;
    padding: 0.5rem 1rem;
    border: 1px solid var(--palette-on-dark);
    border-radius: 0.375rem;
    background: var(--palette-on-dark);
    color: var(--palette-primary-darkest);
    text-decoration: none;
    font: inherit;
    font-weight: 600;
    font-size: 0.875rem;
    cursor: pointer;
  }
  .export-link:hover { text-decoration: underline; }
  .export-link:focus-visible { outline: 0.125rem solid var(--palette-on-dark); outline-offset: 0.2rem; }
  main {
    max-width: 68rem;
    margin: 1.5rem auto;
    padding: 0 1.5rem 2rem;
    display: grid;
    gap: 1.5rem;
  }
  .card {
    min-width: 0;
    background: var(--panel);
    border: 1px solid var(--line);
    border-radius: 0.5rem;
    padding: 1.25rem;
  }
  .card h2 {
    margin: 0 0 1rem;
    font-size: 1.125rem;
    line-height: 1.3;
  }
  .form-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(13rem, 100%), 1fr));
    gap: 0.9rem;
    align-items: end;
  }
  .field {
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 0.35rem;
  }
  label {
    font-size: 0.875rem;
    font-weight: 600;
    color: var(--ink);
  }
  input[type="text"],
  input[type="search"],
  input[type="password"] {
    width: 100%;
    min-height: 2.75rem;
    padding: 0.5rem 0.65rem;
    border: 1px solid var(--muted);
    border-radius: 0.375rem;
    background: var(--bg);
    color: var(--ink);
    font: inherit;
    font-size: 0.9375rem;
  }
  input:focus-visible,
  button:focus-visible {
    outline: 0.125rem solid var(--brand);
    outline-offset: 0.15rem;
  }
  .btn-primary {
    min-height: 2.75rem;
    padding: 0.55rem 1.1rem;
    border: 1px solid var(--brand);
    border-radius: 0.375rem;
    background: var(--brand);
    color: var(--on-brand);
    font: inherit;
    font-size: 0.9375rem;
    font-weight: 600;
    cursor: pointer;
    justify-self: start;
  }
  .btn-delete {
    min-height: 2.75rem;
    padding: 0.5rem 0.85rem;
    border: 1px solid var(--bad-ink);
    border-radius: 0.375rem;
    background: var(--bad-bg);
    color: var(--bad-ink);
    font: inherit;
    font-size: 0.875rem;
    font-weight: 600;
    cursor: pointer;
  }
  .toolbar {
    display: flex;
    flex-wrap: wrap;
    align-items: end;
    justify-content: space-between;
    gap: 1rem;
    margin-bottom: 1rem;
  }
  .toolbar .field {
    min-width: 0;
    flex: 1 1 14rem;
    max-width: 24rem;
  }
  .count {
    font-size: 0.875rem;
    color: var(--muted);
  }
  .status {
    min-height: 1.4rem;
    font-size: 0.875rem;
    color: var(--muted);
    margin: 0.5rem 0 0;
  }
  .status.error { color: var(--bad-ink); font-weight: 600; }
  .table-wrap { overflow-x: auto; }
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.9375rem;
  }
  th, td {
    text-align: left;
    padding: 0.6rem 0.75rem;
    border-bottom: 1px solid var(--line);
    vertical-align: top;
  }
  th {
    font-size: 0.875rem;
    text-transform: uppercase;
    letter-spacing: 0.03em;
    color: var(--muted);
    background: var(--panel);
  }
  .empty {
    padding: 1.25rem 0.75rem;
    color: var(--muted);
    font-style: italic;
  }
  footer {
    max-width: 68rem;
    margin: 0 auto 2rem;
    padding: 0 1.5rem;
    font-size: 0.875rem;
    color: var(--muted);
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    gap: 0.5rem;
  }
  {{TUN_CREDIT_CSS}}
</style>
</head>
<body>
<header>
  <div class="header-inner">
    <div>
      <h1>{{TITLE}}</h1>
      <p class="subtitle">{{SUBTITLE}}</p>
    </div>
    <button type="button" id="export-btn" class="export-link">{{EXPORT_CSV}}</button>
  </div>
</header>
<main>
  <section id="auth-card" class="card" aria-labelledby="auth-heading" hidden>
    <h2 id="auth-heading">{{KEY_HEADING}}</h2>
    <form id="auth-form" class="form-grid">
      <div class="field">
        <label for="api-key-input">{{KEY_LABEL}}</label>
        <input id="api-key-input" type="password" autocomplete="off" required>
      </div>
      <div class="field">
        <button type="submit" class="btn-primary">{{KEY_BTN}}</button>
      </div>
    </form>
  </section>

  <section class="card" aria-labelledby="add-heading">
    <h2 id="add-heading">{{ADD_HEADING}}</h2>
    <form id="item-form" class="form-grid">
{{FORM_FIELDS}}
      <div class="field">
        <button type="submit" class="btn-primary">{{ADD_BUTTON}}</button>
      </div>
    </form>
    <p id="status" class="status" role="status" aria-live="polite"></p>
  </section>

  <section class="card" aria-labelledby="list-heading">
    <div class="toolbar">
      <div>
        <h2 id="list-heading" style="margin-bottom:0.25rem">{{LIST_HEADING}}</h2>
        <span id="item-count" class="count">0 {{COUNT_SUFFIX}}</span>
      </div>
      <div class="field">
        <label for="search-input">{{SEARCH_LABEL}}</label>
        <input id="search-input" type="search" placeholder="{{SEARCH_PLACEHOLDER}}">
      </div>
    </div>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
{{TABLE_HEADERS}}
            <th scope="col">{{CREATED_COL}}</th>
            <th scope="col">{{ACTIONS_COL}}</th>
          </tr>
        </thead>
        <tbody id="items-body">
          <tr><td colspan="{{COL_SPAN}}" class="empty">{{EMPTY_MSG}}</td></tr>
        </tbody>
      </table>
    </div>
  </section>
</main>
<footer>
  <span>{{FOOTER_NOTE}} · {{BUILD_TIMESTAMP}}</span>
  {{TUN_CREDIT}}
</footer>
<script>
(() => {
  const FIELDS = {{FIELDS_JSON}};
  const MSG = {{MSG_JSON}};
  const EXPORT_NAME = {{EXPORT_NAME_JSON}};
  const form = document.getElementById("item-form");
  const authCard = document.getElementById("auth-card");
  const authForm = document.getElementById("auth-form");
  const apiKeyInput = document.getElementById("api-key-input");
  const exportBtn = document.getElementById("export-btn");
  const tbody = document.getElementById("items-body");
  const search = document.getElementById("search-input");
  const statusEl = document.getElementById("status");
  const countEl = document.getElementById("item-count");
  let allItems = [];

  function getApiKey() {
    try { return sessionStorage.getItem("tun_api_key") || ""; } catch (_e) { return ""; }
  }

  function setApiKey(key) {
    try {
      if (key) sessionStorage.setItem("tun_api_key", key);
      else sessionStorage.removeItem("tun_api_key");
    } catch (_e) {}
  }

  function authHeaders(extra) {
    const h = Object.assign({}, extra || {});
    const k = getApiKey();
    if (k) h["Authorization"] = "Bearer " + k;
    return h;
  }

  function requireAuth() {
    authCard.hidden = false;
    setStatus(MSG.auth_err, true);
    apiKeyInput.focus();
  }

  function setStatus(text, isError) {
    statusEl.textContent = text;
    statusEl.className = isError ? "status error" : "status";
  }

  function render() {
    const q = (search.value || "").trim().toLowerCase();
    const visible = q ? allItems.filter((item) => {
      const vals = FIELDS.map((f) => String((item.fields && item.fields[f]) || ""));
      vals.push(String(item.created_at || ""), String(item.created_by || ""));
      return vals.join(" ").toLowerCase().includes(q);
    }) : allItems;

    countEl.textContent = visible.length + " " + MSG.count_suffix;
    tbody.textContent = "";

    if (!visible.length) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = FIELDS.length + 2;
      td.className = "empty";
      td.textContent = allItems.length ? MSG.no_match_msg : MSG.empty_msg;
      tr.appendChild(td);
      tbody.appendChild(tr);
      return;
    }

    for (const item of visible) {
      const tr = document.createElement("tr");
      for (const f of FIELDS) {
        const td = document.createElement("td");
        td.textContent = String((item.fields && item.fields[f]) || "");
        tr.appendChild(td);
      }
      const tdCreated = document.createElement("td");
      tdCreated.textContent = String(item.created_at || "").replace("T", " ").slice(0, 16);
      tr.appendChild(tdCreated);

      const tdAct = document.createElement("td");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn-delete";
      btn.textContent = MSG.delete_btn;
      btn.setAttribute("aria-label", MSG.delete_btn + " #" + item.id);
      btn.addEventListener("click", () => deleteItem(item.id));
      tdAct.appendChild(btn);
      tr.appendChild(tdAct);
      tbody.appendChild(tr);
    }
  }

  async function loadItems() {
    if (window.location.protocol === "file:") {
      setStatus(MSG.offline_msg, false);
      render();
      return;
    }
    try {
      const res = await fetch("/api/items", { headers: authHeaders() });
      if (res.status === 401) { requireAuth(); return; }
      if (!res.ok) throw new Error("HTTP " + res.status);
      authCard.hidden = true;
      allItems = await res.json();
      render();
    } catch (_err) {
      setStatus(MSG.net_err, true);
    }
  }

  async function deleteItem(id) {
    try {
      const res = await fetch("/api/items/" + encodeURIComponent(id), {
        method: "DELETE",
        headers: authHeaders(),
      });
      if (res.status === 401) { requireAuth(); return; }
      if (!res.ok) { setStatus(MSG.net_err, true); return; }
      setStatus(MSG.deleted_msg, false);
      await loadItems();
    } catch (_err) {
      setStatus(MSG.net_err, true);
    }
  }

  authForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    setApiKey((apiKeyInput.value || "").trim());
    apiKeyInput.value = "";
    await loadItems();
  });

  exportBtn.addEventListener("click", async () => {
    if (window.location.protocol === "file:") { setStatus(MSG.offline_msg, false); return; }
    try {
      const res = await fetch("/api/export.csv", { headers: authHeaders() });
      if (res.status === 401) { requireAuth(); return; }
      if (!res.ok) { setStatus(MSG.export_err, true); return; }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = EXPORT_NAME;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (_err) {
      setStatus(MSG.export_err, true);
    }
  });

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fields = {};
    for (const f of FIELDS) {
      const input = form.elements.namedItem(f);
      fields[f] = input ? String(input.value || "").trim() : "";
    }
    try {
      const res = await fetch("/api/items", {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(fields),
      });
      if (res.status === 401) { requireAuth(); return; }
      if (!res.ok) { setStatus(MSG.net_err, true); return; }
      form.reset();
      setStatus(MSG.saved_msg, false);
      await loadItems();
    } catch (_err) {
      setStatus(MSG.net_err, true);
    }
  });

  search.addEventListener("input", render);
  loadItems();
})();
</script>
</body>
</html>
"""

SERVER_TS_TEMPLATE = """// Generated by Tún (tools/build_microapp.py) — zero-dependency Bun + SQLite server.
// Run: bun run server.ts
import { Database } from "bun:sqlite";
import { timingSafeEqual } from "node:crypto";
import { fileURLToPath } from "node:url";

const FIELDS: string[] = __FIELDS_JSON__;
const EXPORT_NAME = __EXPORT_NAME_JSON__;
const PORT = Number(process.env.PORT || "8080");
const HOST = process.env.HOST || "127.0.0.1";
const API_KEY = process.env.TUN_API_KEY || "";
const TRUST_PROXY = process.env.TUN_TRUST_PROXY === "1";
const MAX_BODY_BYTES = 1_048_576;

const SEC_HEADERS: Record<string, string> = {
  "Content-Security-Policy":
    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'",
  "X-Content-Type-Options": "nosniff",
  "Referrer-Policy": "no-referrer",
  "X-Frame-Options": "DENY",
};

const INDEX_PATH = fileURLToPath(new URL("./index.html", import.meta.url));
const DB_PATH = fileURLToPath(new URL("./data.db", import.meta.url));

const db = new Database(DB_PATH, { create: true });
db.run("PRAGMA journal_mode=WAL;");
db.run("PRAGMA busy_timeout=5000;");
db.run(`
  CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    data TEXT NOT NULL,
    created_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
  )
`);

function isAuthorized(req: Request): boolean {
  if (!API_KEY) return true;
  const auth = req.headers.get("authorization") || "";
  const expected = `Bearer ${API_KEY}`;
  const a = Buffer.from(auth);
  const b = Buffer.from(expected);
  return a.length === b.length && timingSafeEqual(a, b);
}

function isSameOriginWrite(req: Request): boolean {
  const sfs = (req.headers.get("sec-fetch-site") || "").trim().toLowerCase();
  if (sfs && sfs !== "same-origin" && sfs !== "none") return false;
  const origin = (req.headers.get("origin") || "").trim();
  if (origin) {
    const host = (req.headers.get("host") || "").trim().toLowerCase();
    try {
      if (!host || new URL(origin).host.toLowerCase() !== host) return false;
    } catch {
      return false;
    }
  }
  return true;
}

function actorOf(req: Request): string {
  return TRUST_PROXY ? (req.headers.get("x-forwarded-user") || "").trim() : "";
}

function csvCell(val: unknown): string {
  let s = String(val ?? "");
  if (s && /^[=+\\-@\\t\\r]/.test(s)) s = "'" + s;
  return /[",\\r\\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

function jsonResp(payload: unknown, status = 200): Response {
  return Response.json(payload, { status, headers: SEC_HEADERS });
}

function rowToItem(row: { id: number; data: string; created_by: string; created_at: string }) {
  return { id: row.id, created_by: row.created_by, created_at: row.created_at, fields: JSON.parse(row.data) };
}

const server = Bun.serve({
  hostname: HOST,
  port: PORT,
  async fetch(req) {
    const url = new URL(req.url);
    const { pathname } = url;

    if (req.method === "GET" && pathname === "/") {
      return new Response(Bun.file(INDEX_PATH), {
        headers: { ...SEC_HEADERS, "Content-Type": "text/html; charset=utf-8" },
      });
    }
    if (req.method === "GET" && pathname === "/api/health") {
      return jsonResp({ ok: true });
    }
    if (req.method === "GET" && pathname === "/api/items") {
      if (!isAuthorized(req)) return jsonResp({ error: "unauthorized" }, 401);
      const rows = db.query("SELECT id, data, created_by, created_at FROM items ORDER BY id DESC").all() as any[];
      return jsonResp(rows.map(rowToItem));
    }
    if (req.method === "POST" && pathname === "/api/items") {
      if (!isAuthorized(req)) return jsonResp({ error: "unauthorized" }, 401);
      if (!isSameOriginWrite(req)) return jsonResp({ error: "cross-origin write forbidden" }, 403);
      const ctype = (req.headers.get("content-type") || "").split(";")[0].trim().toLowerCase();
      if (ctype !== "application/json") return jsonResp({ error: "Content-Type must be application/json" }, 415);
      const cl = req.headers.get("content-length");
      if (cl !== null) {
        const n = Number(cl);
        if (!Number.isInteger(n) || n < 0) return jsonResp({ error: "invalid Content-Length" }, 400);
        if (n > MAX_BODY_BYTES) return jsonResp({ error: "payload too large" }, 413);
      }
      const buf = await req.arrayBuffer();
      if (buf.byteLength > MAX_BODY_BYTES) return jsonResp({ error: "payload too large" }, 413);
      let raw: unknown;
      try { raw = JSON.parse(new TextDecoder().decode(buf)); } catch { return jsonResp({ error: "invalid JSON" }, 400); }
      if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
        return jsonResp({ error: "JSON object required" }, 400);
      }
      const src = (raw as Record<string, unknown>).fields && typeof (raw as Record<string, unknown>).fields === "object"
        ? (raw as Record<string, Record<string, unknown>>).fields
        : (raw as Record<string, unknown>);
      const fields: Record<string, string> = {};
      for (const f of FIELDS) fields[f] = String(src[f] ?? "");
      const user = actorOf(req);
      const now = new Date().toISOString();
      const res = db.query("INSERT INTO items (data, created_by, created_at) VALUES (?, ?, ?)").run(
        JSON.stringify(fields), user, now,
      );
      const id = Number(res.lastInsertRowid);
      console.log(`[POST /api/items] id=${id} user=${user || "-"}`);
      return jsonResp({ id, created_by: user, created_at: now, fields }, 201);
    }
    if (req.method === "DELETE" && pathname.startsWith("/api/items/")) {
      if (!isAuthorized(req)) return jsonResp({ error: "unauthorized" }, 401);
      if (!isSameOriginWrite(req)) return jsonResp({ error: "cross-origin write forbidden" }, 403);
      const id = Number(pathname.slice("/api/items/".length));
      if (!Number.isInteger(id) || id <= 0) return jsonResp({ error: "invalid id" }, 400);
      const res = db.query("DELETE FROM items WHERE id = ?").run(id);
      if (res.changes === 0) return jsonResp({ error: "not found" }, 404);
      const user = actorOf(req);
      console.log(`[DELETE /api/items/${id}] user=${user || "-"}`);
      return jsonResp({ deleted: true, id });
    }
    if (req.method === "GET" && pathname === "/api/export.csv") {
      if (!isAuthorized(req)) return jsonResp({ error: "unauthorized" }, 401);
      const rows = db.query("SELECT id, data, created_by, created_at FROM items ORDER BY id ASC").all() as any[];
      const header = ["id", ...FIELDS, "created_by", "created_at"].map(csvCell).join(",");
      const lines = [header, ...rows.map((r) => {
        const f = JSON.parse(r.data) as Record<string, string>;
        return [r.id, ...FIELDS.map((k) => f[k] ?? ""), r.created_by, r.created_at].map(csvCell).join(",");
      })];
      return new Response(lines.join("\\r\\n") + "\\r\\n", {
        headers: {
          ...SEC_HEADERS,
          "Content-Type": "text/csv; charset=utf-8",
          "Content-Disposition": `attachment; filename="${EXPORT_NAME}"`,
        },
      });
    }
    return jsonResp({ error: "not found" }, 404);
  },
});

console.log(`Tún micro-app listening on http://${server.hostname}:${server.port}`);
"""

SERVER_PY_TEMPLATE = """#!/usr/bin/env python3
\"\"\"Generated by Tún (tools/build_microapp.py) — stdlib-only Python + SQLite fallback server.\"\"\"
from __future__ import annotations

import csv
import datetime as dt
import hmac
import io
import json
import os
import pathlib
import sqlite3
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FIELDS = __FIELDS_JSON__
EXPORT_NAME = __EXPORT_NAME_JSON__
HERE = pathlib.Path(__file__).resolve().parent
INDEX_PATH = HERE / "index.html"
DB_PATH = HERE / "data.db"
MAX_BODY_BYTES = 1_048_576
FORMULA_PREFIXES = ("=", "+", "-", "@", "\\t", "\\r")
SEC_HEADERS = (
    (
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; frame-ancestors 'none'",
    ),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
    ("X-Frame-Options", "DENY"),
)


def open_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def init_db() -> None:
    with open_db() as conn:
        conn.execute(
            \"\"\"CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                data TEXT NOT NULL,
                created_by TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )\"\"\"
        )


def is_authorized(auth_header: str) -> bool:
    api_key = os.environ.get("TUN_API_KEY", "")
    if not api_key:
        return True
    return hmac.compare_digest(auth_header, f"Bearer {api_key}")


def safe_csv_cell(val: object) -> str:
    text = "" if val is None else str(val)
    return "'" + text if text and text[0] in FORMULA_PREFIXES else text


class MicroAppServer(ThreadingHTTPServer):
    allow_reuse_address = True


class Handler(BaseHTTPRequestHandler):
    def _send_sec_headers(self) -> None:
        for k, v in SEC_HEADERS:
            self.send_header(k, v)

    def _send_json(self, code: int, payload: object) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self._send_sec_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, code: int, body: bytes, content_type: str, extra: dict[str, str] | None = None) -> None:
        self.send_response(code)
        self._send_sec_headers()
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _same_origin_write(self) -> bool:
        sfs = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if sfs and sfs not in ("same-origin", "none"):
            return False
        origin = (self.headers.get("Origin") or "").strip()
        if origin:
            host = (self.headers.get("Host") or "").strip().lower()
            parsed = urllib.parse.urlsplit(origin)
            if not host or parsed.netloc.lower() != host:
                return False
        return True

    def _actor(self) -> str:
        if os.environ.get("TUN_TRUST_PROXY") == "1":
            return (self.headers.get("X-Forwarded-User") or "").strip()
        return ""

    def do_GET(self) -> None:  # noqa: N802
        path = urllib.parse.urlsplit(self.path).path
        if path == "/":
            self._send_bytes(200, INDEX_PATH.read_bytes(), "text/html; charset=utf-8")
            return
        if path == "/api/health":
            self._send_json(200, {"ok": True})
            return
        if path == "/api/items":
            if not is_authorized(self.headers.get("Authorization", "")):
                self._send_json(401, {"error": "unauthorized"})
                return
            with open_db() as conn:
                rows = conn.execute("SELECT id, data, created_by, created_at FROM items ORDER BY id DESC").fetchall()
            items = [{"id": r[0], "created_by": r[2], "created_at": r[3], "fields": json.loads(r[1])} for r in rows]
            self._send_json(200, items)
            return
        if path == "/api/export.csv":
            if not is_authorized(self.headers.get("Authorization", "")):
                self._send_json(401, {"error": "unauthorized"})
                return
            with open_db() as conn:
                rows = conn.execute("SELECT id, data, created_by, created_at FROM items ORDER BY id ASC").fetchall()
            buf = io.StringIO()
            writer = csv.writer(buf, lineterminator="\\r\\n")
            writer.writerow([safe_csv_cell(c) for c in ("id", *FIELDS, "created_by", "created_at")])
            for rid, raw_data, created_by, created_at in rows:
                f = json.loads(raw_data)
                row_vals = [rid, *(f.get(k, "") for k in FIELDS), created_by, created_at]
                writer.writerow([safe_csv_cell(v) for v in row_vals])
            self._send_bytes(
                200,
                buf.getvalue().encode("utf-8"),
                "text/csv; charset=utf-8",
                {"Content-Disposition": f'attachment; filename="{EXPORT_NAME}"'},
            )
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = urllib.parse.urlsplit(self.path).path
        if path != "/api/items":
            self._send_json(404, {"error": "not found"})
            return
        if not is_authorized(self.headers.get("Authorization", "")):
            self._send_json(401, {"error": "unauthorized"})
            return
        if not self._same_origin_write():
            self._send_json(403, {"error": "cross-origin write forbidden"})
            return
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            self._send_json(415, {"error": "Content-Type must be application/json"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(400, {"error": "invalid Content-Length"})
            return
        if length < 0:
            self._send_json(400, {"error": "invalid Content-Length"})
            return
        if length > MAX_BODY_BYTES:
            self._send_json(413, {"error": "payload too large"})
            return
        try:
            raw = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._send_json(400, {"error": "invalid JSON"})
            return
        if not isinstance(raw, dict):
            self._send_json(400, {"error": "JSON object required"})
            return
        src = raw["fields"] if isinstance(raw.get("fields"), dict) else raw
        fields = {f: str(src.get(f, "") or "") for f in FIELDS}
        user = self._actor()
        now = dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")
        with open_db() as conn:
            cur = conn.execute(
                "INSERT INTO items (data, created_by, created_at) VALUES (?, ?, ?)",
                (json.dumps(fields, ensure_ascii=False), user, now),
            )
            item_id = int(cur.lastrowid)
        print(f"[POST /api/items] id={item_id} user={user or '-'}", flush=True)
        self._send_json(201, {"id": item_id, "created_by": user, "created_at": now, "fields": fields})

    def do_DELETE(self) -> None:  # noqa: N802
        path = urllib.parse.urlsplit(self.path).path
        if not path.startswith("/api/items/"):
            self._send_json(404, {"error": "not found"})
            return
        if not is_authorized(self.headers.get("Authorization", "")):
            self._send_json(401, {"error": "unauthorized"})
            return
        if not self._same_origin_write():
            self._send_json(403, {"error": "cross-origin write forbidden"})
            return
        raw_id = path[len("/api/items/"):]
        if not raw_id.isdigit() or int(raw_id) <= 0:
            self._send_json(400, {"error": "invalid id"})
            return
        item_id = int(raw_id)
        with open_db() as conn:
            cur = conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
            deleted = cur.rowcount
        if not deleted:
            self._send_json(404, {"error": "not found"})
            return
        user = self._actor()
        print(f"[DELETE /api/items/{item_id}] user={user or '-'}", flush=True)
        self._send_json(200, {"deleted": True, "id": item_id})


def main() -> int:
    init_db()
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8080"))
    server = MicroAppServer((host, port), Handler)
    print(f"Tún micro-app listening on http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
"""

README_TEMPLATE = """# {title}

Minimal zero-dependency **Tún micro-app** (local SQLite storage + CSV snapshot export).

- **Fields:** {fields_list}
- **Built:** {build_ts}
- **Requested by:** {requested_by}

## Run

With **Bun** (zero npm packages):

```bash
bun run server.ts
```

Or with **Python 3.9+** (stdlib only, no packages to install):

```bash
python3 server.py
```

Then open `http://127.0.0.1:8080` (override with `PORT=3000` or `HOST=0.0.0.0`).
Both servers share the exact same SQLite database (`data.db`, WAL mode with 5 s busy timeout) and API surface.

## API

- `GET /` — frontend (`index.html`)
- `GET /api/health` — `{{"ok": true}}`
- `GET /api/items` — list all items (JSON)
- `POST /api/items` — create an item (JSON, `Content-Type: application/json`, max 1 MB)
- `DELETE /api/items/:id` — delete an item by id
- `GET /api/export.csv` — download a formula-neutralised CSV snapshot for Tier 1 Tún builders

## Authentication & security boundary

- Set `TUN_API_KEY` in the server environment to require `Authorization: Bearer <TUN_API_KEY>` on **every** `/api/*` route (reads, writes, and `/api/export.csv`; only `/` and `/api/health` stay public). When the browser gets HTTP 401, `index.html` reveals a session-only unlock form and stores the key in `sessionStorage` for that tab.
- Set `TUN_TRUST_PROXY=1` **only** when running behind an authenticating reverse proxy / IdP that strips client-supplied headers; only then is `X-Forwarded-User` recorded in `created_by`.
- Writes (`POST`, `DELETE`) enforce same-origin checks (`Origin` / `Sec-Fetch-Site`), JSON `Content-Type`, and a 1 MB request cap. All responses carry `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, and `X-Frame-Options: DENY`.
- **Never bake secrets or API keys into `index.html`.** Keep `TUN_API_KEY` strictly in server environment variables, and enforce audience access control at the server/proxy boundary.
"""


def parse_fields(raw: str) -> list[str]:
    fields: list[str] = []
    seen: set[str] = set()
    for part in raw.split(","):
        name = part.strip()
        if not name or name in seen:
            continue
        seen.add(name)
        fields.append(name)
    if not fields:
        die("--fields must name at least one non-empty field")
    return fields


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "microapp"


def build_form_fields(fields: list[str]) -> str:
    lines: list[str] = []
    for idx, field in enumerate(fields):
        fid = f"field-{idx}"
        esc_label = html.escape(field)
        esc_name = html.escape(field, quote=True)
        req = " required" if idx == 0 else ""
        lines.append(
            f'      <div class="field">\n'
            f'        <label for="{fid}">{esc_label}</label>\n'
            f'        <input id="{fid}" name="{esc_name}" type="text"{req}>\n'
            f'      </div>'
        )
    return "\n".join(lines)


def build_table_headers(fields: list[str]) -> str:
    return "\n".join(f'            <th scope="col">{html.escape(f)}</th>' for f in fields)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--title", required=True, help="micro-app title shown in the header and <title>")
    ap.add_argument("--fields", default=DEFAULT_FIELDS,
                    help=f"comma-separated field names (default: {DEFAULT_FIELDS!r})")
    ap.add_argument("--out", required=True, type=pathlib.Path, help="output directory path")
    ap.add_argument("--requested-by", default="", help="requester role, not a personal name")
    ap.add_argument("--lang", choices=("nb", "en"), default="nb",
                    help="UI language for chrome and labels (default: nb)")
    tun_brand.add_arguments(ap)
    args = ap.parse_args(argv)

    fields = parse_fields(args.fields)
    requested_by = args.requested_by.strip() or NOT_STATED
    build_ts = build_stamp.local()
    export_name = f"{slugify(args.title)}-export.csv"
    t = STRINGS[args.lang]

    token_css, _ = tun_tokens.load_token_css(auto_dark=True)
    tmpl = tun_brand.prepare(HTML_TEMPLATE, args)

    js_messages = {
        "delete_btn": t["delete_btn"],
        "empty_msg": t["empty_msg"],
        "no_match_msg": t["no_match_msg"],
        "offline_msg": t["offline_msg"],
        "saved_msg": t["saved_msg"],
        "deleted_msg": t["deleted_msg"],
        "auth_err": t["auth_err"],
        "export_err": t["export_err"],
        "net_err": t["net_err"],
        "count_suffix": t["count_suffix"],
    }

    index_html = fill_template(
        tmpl,
        {
            "HTML_LANG": t["html_lang"],
            "TOKEN_CSS": tun_tokens.strip_css_comments(token_css),
            "TITLE": html.escape(args.title),
            "SUBTITLE": html.escape(t["subtitle"]),
            "EXPORT_CSV": html.escape(t["export_csv"]),
            "KEY_HEADING": html.escape(t["key_heading"]),
            "KEY_LABEL": html.escape(t["key_label"]),
            "KEY_BTN": html.escape(t["key_btn"]),
            "ADD_HEADING": html.escape(t["add_heading"]),
            "ADD_BUTTON": html.escape(t["add_button"]),
            "LIST_HEADING": html.escape(t["list_heading"]),
            "SEARCH_LABEL": html.escape(t["search_label"]),
            "SEARCH_PLACEHOLDER": html.escape(t["search_placeholder"], quote=True),
            "CREATED_COL": html.escape(t["created_col"]),
            "ACTIONS_COL": html.escape(t["actions_col"]),
            "EMPTY_MSG": html.escape(t["empty_msg"]),
            "FOOTER_NOTE": html.escape(t["footer_note"]),
            "COUNT_SUFFIX": html.escape(t["count_suffix"]),
            "FIELDS_LIST": html.escape(", ".join(fields)),
            "BUILD_TIMESTAMP": html.escape(build_ts),
            "REQUESTED_BY": html.escape(requested_by),
            "FORM_FIELDS": build_form_fields(fields),
            "TABLE_HEADERS": build_table_headers(fields),
            "COL_SPAN": str(len(fields) + 2),
            "FIELDS_JSON": as_script_json(fields),
            "MSG_JSON": as_script_json(js_messages),
            "EXPORT_NAME_JSON": as_script_json(export_name),
        },
        check_leftover=True,
    )

    fields_json = json.dumps(fields, ensure_ascii=False)
    export_json = json.dumps(export_name, ensure_ascii=False)

    server_ts = (
        SERVER_TS_TEMPLATE
        .replace("__FIELDS_JSON__", fields_json)
        .replace("__EXPORT_NAME_JSON__", export_json)
    )
    server_py = (
        SERVER_PY_TEMPLATE
        .replace("__FIELDS_JSON__", fields_json)
        .replace("__EXPORT_NAME_JSON__", export_json)
    )
    readme_md = README_TEMPLATE.format(
        title=args.title,
        fields_list=", ".join(fields),
        build_ts=build_ts,
        requested_by=requested_by,
    )

    out_dir: pathlib.Path = args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "index.html").write_text(index_html, encoding="utf-8")
    (out_dir / "server.ts").write_text(server_ts, encoding="utf-8")
    (out_dir / "server.py").write_text(server_py, encoding="utf-8")
    (out_dir / "README.md").write_text(readme_md, encoding="utf-8")

    print(f"scaffolded micro-app in {out_dir}  ({len(fields)} fields: {', '.join(fields)})")
    print(f"  run (Bun)   : bun run {out_dir / 'server.ts'}")
    print(f"  run (Python): python3 {out_dir / 'server.py'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
