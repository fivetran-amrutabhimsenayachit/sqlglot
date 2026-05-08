#!/usr/bin/env python3
"""Generate a static HTML coverage dashboard from semantic registry JSON files."""

import json
import pathlib
from datetime import datetime, timezone

REGISTRY_DIR = pathlib.Path(__file__).parent.parent.parent / "semantic_registry"
OUTPUT = pathlib.Path(__file__).parent.parent / "dashboard.html"

STATUS_META = {
    "semantically-equivalent": {"label": "Equivalent",    "color": "#10b981", "dark": "#34d399"},
    "partially-equivalent":    {"label": "Partial",        "color": "#f59e0b", "dark": "#fbbf24"},
    "not-equivalent":          {"label": "Not Equivalent", "color": "#ef4444", "dark": "#f87171"},
    "unknown":                 {"label": "Unknown",        "color": "#6b7280", "dark": "#9ca3af"},
}

DIALECT_LABELS = {
    "snowflake_to_duckdb": ("Snowflake", "DuckDB"),
    "redshift_to_duckdb":  ("Redshift",  "DuckDB"),
    "bigquery_to_duckdb":  ("BigQuery",  "DuckDB"),
    "spark_to_duckdb":     ("Spark",     "DuckDB"),
}


def load_registries():
    registries = {}
    for path in sorted(REGISTRY_DIR.glob("*.json")):
        if path.stem not in DIALECT_LABELS:
            continue
        with open(path) as f:
            registries[path.stem] = json.load(f)
    return registries


def build_data_json(registries: dict) -> str:
    """Serialize all registry data for the JS layer."""
    out = {}
    for key, functions in registries.items():
        src, dst = DIALECT_LABELS.get(key, (key, "?"))
        rows = []
        for fn_name, info in sorted(functions.items()):
            # Build notes from registry metadata fields so every row has expandable detail
            notes_parts = []
            if info.get("sqlglot_transpilation"):
                transpilation = info["sqlglot_transpilation"]
                if transpilation.strip().lower() == "identity":
                    transpilation = "Pass-through (no transformation needed)"
                notes_parts.append(f"<strong>Transpilation:</strong> {transpilation}")
            if info.get("execution_host_note"):
                notes_parts.append(f"<strong>Execution note:</strong> {info['execution_host_note']}")
            if info.get("notes"):
                notes_parts.append(info["notes"])
            rows.append({
                "name": fn_name,
                "status": info.get("semantic_status", "unknown"),
                "pending": info.get("implementation_pending", False),
                "last_run": info.get("last_run", ""),
                "notes": "<br>".join(notes_parts),
                "counter_examples": info.get("counter_examples", []),
                "skipped_cases": info.get("skipped_cases", []),
            })
        out[key] = {"src": src, "dst": dst, "label": f"{src} → {dst}", "rows": rows}
    return json.dumps(out)


def build_html(registries: dict) -> str:
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    data_json = build_data_json(registries)
    status_meta_json = json.dumps(STATUS_META)
    first_key = next(iter(registries), "")

    return f"""<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>SEE — Migration Coverage Dashboard</title>
  <style>
    /* ── reset & tokens ── */
    *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
    :root {{
      --bg:        #f0f4f8;
      --surface:   #ffffff;
      --surface2:  #f8fafc;
      --border:    #e2e8f0;
      --text:      #0f172a;
      --text2:     #475569;
      --text3:     #94a3b8;
      --accent:    #6366f1;
      --accent-bg: #eef2ff;
      --nav-bg:    #0f172a;
      --nav-text:  #e2e8f0;
      --shadow:    0 1px 4px rgba(0,0,0,.07), 0 4px 16px rgba(0,0,0,.05);
      --radius:    10px;
      --mono:      "SFMono-Regular", "Cascadia Code", Menlo, monospace;
    }}
    [data-theme="dark"] {{
      --bg:        #0d1117;
      --surface:   #161b22;
      --surface2:  #1c2128;
      --border:    #30363d;
      --text:      #e6edf3;
      --text2:     #8b949e;
      --text3:     #484f58;
      --accent:    #818cf8;
      --accent-bg: #1e1b4b;
      --nav-bg:    #010409;
      --nav-text:  #c9d1d9;
      --shadow:    0 1px 4px rgba(0,0,0,.4), 0 4px 16px rgba(0,0,0,.3);
    }}

    /* ── layout ── */
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            background: var(--bg); color: var(--text); line-height: 1.5; min-height: 100vh; }}

    nav {{
      background: var(--nav-bg); color: var(--nav-text);
      padding: 0 2rem; height: 56px; display: flex; align-items: center;
      justify-content: space-between; position: sticky; top: 0; z-index: 100;
      border-bottom: 1px solid rgba(255,255,255,.06);
    }}
    .nav-brand {{ display: flex; align-items: center; gap: .6rem; font-weight: 700; font-size: 1rem; letter-spacing: -.01em; }}
    .nav-brand .logo-chip {{
      background: var(--accent); color: #fff; border-radius: 6px;
      padding: .15rem .4rem; font-size: .72rem; font-weight: 800; letter-spacing: .04em;
    }}
    .nav-right {{ display: flex; align-items: center; gap: .75rem; }}
    .nav-generated {{ font-size: .72rem; color: var(--text3); }}

    .theme-btn {{
      background: rgba(255,255,255,.08); border: 1px solid rgba(255,255,255,.12);
      color: var(--nav-text); border-radius: 6px; padding: .3rem .65rem;
      cursor: pointer; font-size: .8rem; transition: background .15s;
    }}
    .theme-btn:hover {{ background: rgba(255,255,255,.15); }}

    main {{ max-width: 1200px; margin: 0 auto; padding: 2rem 1.5rem 4rem; }}

    /* ── dialect selector ── */
    .dialect-bar {{
      background: var(--surface); border: 1px solid var(--border);
      border-radius: var(--radius); padding: 1.25rem 1.5rem;
      margin-bottom: 1.75rem; box-shadow: var(--shadow);
      display: flex; align-items: center; gap: 1.5rem; flex-wrap: wrap;
    }}
    .dialect-bar label {{ font-size: .8rem; font-weight: 600; color: var(--text2);
                          text-transform: uppercase; letter-spacing: .06em; }}
    .dialect-selects {{ display: flex; align-items: center; gap: .75rem; flex-wrap: wrap; }}
    select {{
      appearance: none; background: var(--surface2); border: 1px solid var(--border);
      border-radius: 7px; padding: .45rem 2rem .45rem .75rem; font-size: .88rem;
      color: var(--text); cursor: pointer; outline: none;
      background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 12 12'%3E%3Cpath fill='%236b7280' d='M6 8L1 3h10z'/%3E%3C/svg%3E");
      background-repeat: no-repeat; background-position: right .6rem center;
      transition: border-color .15s;
    }}
    select:focus {{ border-color: var(--accent); }}
    .arrow-sep {{ font-size: 1.1rem; color: var(--text3); font-weight: 300; }}
    .swap-btn {{
      background: var(--accent-bg); border: 1px solid var(--accent);
      color: var(--accent); border-radius: 7px; padding: .4rem .7rem;
      cursor: pointer; font-size: .85rem; transition: background .15s;
    }}
    .swap-btn:hover {{ background: var(--accent); color: #fff; }}

    /* ── hero row ── */
    .hero {{ display: grid; grid-template-columns: 220px 1fr; gap: 1.5rem; margin-bottom: 1.75rem; }}
    @media (max-width: 700px) {{ .hero {{ grid-template-columns: 1fr; }} }}

    .readiness-card {{
      background: var(--surface); border: 1px solid var(--border);
      border-radius: var(--radius); box-shadow: var(--shadow);
      display: flex; flex-direction: column; align-items: center;
      justify-content: center; padding: 1.5rem 1rem; gap: .5rem;
    }}
    .readiness-label {{ font-size: .75rem; font-weight: 700; text-transform: uppercase;
                        letter-spacing: .08em; color: var(--text2); }}
    .donut-wrap {{ position: relative; width: 120px; height: 120px; }}
    .donut-wrap svg {{ width: 120px; height: 120px; transform: rotate(-90deg); }}
    .donut-score {{
      position: absolute; inset: 0; display: flex; flex-direction: column;
      align-items: center; justify-content: center; transform: none;
    }}
    .score-num {{ font-size: 1.9rem; font-weight: 800; letter-spacing: -.03em; color: var(--text); }}
    .score-sub {{ font-size: .7rem; color: var(--text3); margin-top: -.1rem; }}
    .readiness-note {{ font-size: .72rem; color: var(--text3); text-align: center; max-width: 180px; }}

    .stat-cards {{ display: grid; grid-template-columns: repeat(6, 1fr); gap: 1rem; }}
    @media (max-width: 1000px) {{ .stat-cards {{ grid-template-columns: repeat(3, 1fr); }} }}
    @media (max-width: 600px)  {{ .stat-cards {{ grid-template-columns: repeat(2, 1fr); }} }}
    .stat-card {{
      background: var(--surface); border: 1px solid var(--border);
      border-radius: var(--radius); box-shadow: var(--shadow);
      padding: 1.1rem 1.25rem; position: relative; overflow: hidden;
    }}
    .stat-card::before {{
      content: ""; position: absolute; top: 0; left: 0; right: 0; height: 3px;
    }}
    .stat-num {{ font-size: 2rem; font-weight: 800; letter-spacing: -.04em; line-height: 1; }}
    .stat-label {{ font-size: .75rem; font-weight: 600; text-transform: uppercase;
                   letter-spacing: .06em; color: var(--text2); margin-top: .3rem; }}
    .stat-pct {{ font-size: .8rem; color: var(--text3); margin-top: .15rem; }}
    .stat-bar {{ height: 3px; border-radius: 2px; margin-top: .6rem; background: var(--border); overflow: hidden; }}
    .stat-bar-fill {{ height: 100%; border-radius: 2px; transition: width .6s ease; }}
    .kpi-hint {{ font-size: .68rem; color: var(--text3); margin-top: .35rem; line-height: 1.3; }}
    .stat-card-clickable {{ cursor: pointer; transition: box-shadow .15s, transform .1s; }}
    .stat-card-clickable:hover {{ box-shadow: 0 4px 16px rgba(220,38,38,.15); transform: translateY(-1px); }}

    /* ── toolbar ── */
    .toolbar {{
      display: flex; align-items: center; gap: .75rem; flex-wrap: wrap;
      margin-bottom: 1rem;
    }}
    .search-wrap {{ position: relative; flex: 1; min-width: 200px; }}
    .search-wrap input {{
      width: 100%; background: var(--surface); border: 1px solid var(--border);
      border-radius: 7px; padding: .45rem .75rem .45rem 2.2rem; font-size: .88rem;
      color: var(--text); outline: none; transition: border-color .15s;
    }}
    .search-wrap input:focus {{ border-color: var(--accent); }}
    .search-icon {{
      position: absolute; left: .65rem; top: 50%; transform: translateY(-50%);
      color: var(--text3); pointer-events: none; font-size: .85rem;
    }}
    .filter-pills {{ display: flex; gap: .4rem; flex-wrap: wrap; }}
    .filter-pill {{
      border: 1px solid var(--border); background: var(--surface);
      color: var(--text2); border-radius: 9999px; padding: .3rem .75rem;
      font-size: .78rem; font-weight: 600; cursor: pointer; transition: all .15s;
      white-space: nowrap;
    }}
    .filter-pill.active {{ color: #fff; border-color: transparent; }}
    .filter-pill[data-status="all"].active {{ background: var(--accent); }}
    .toolbar-right {{ display: flex; gap: .5rem; margin-left: auto; }}
    .icon-btn {{
      background: var(--surface); border: 1px solid var(--border);
      color: var(--text2); border-radius: 7px; padding: .4rem .65rem;
      cursor: pointer; font-size: .82rem; transition: background .15s; white-space: nowrap;
    }}
    .icon-btn:hover {{ background: var(--surface2); color: var(--text); }}

    /* ── table ── */
    .table-wrap {{
      background: var(--surface); border: 1px solid var(--border);
      border-radius: var(--radius); box-shadow: var(--shadow); overflow: hidden;
    }}
    table {{ width: 100%; border-collapse: collapse; }}
    thead tr {{ background: var(--surface2); border-bottom: 1px solid var(--border); }}
    th {{
      padding: .65rem 1rem; text-align: left; font-size: .72rem; font-weight: 700;
      text-transform: uppercase; letter-spacing: .07em; color: var(--text2);
      cursor: pointer; user-select: none; white-space: nowrap;
    }}
    th:hover {{ color: var(--text); }}
    th .sort-icon {{ margin-left: .3rem; opacity: .35; }}
    th.sorted .sort-icon {{ opacity: 1; color: var(--accent); }}
    .expand-all-btn {{
      margin-left: .6rem; background: var(--accent-bg); border: 1px solid var(--accent);
      color: var(--accent); border-radius: 5px; padding: .18rem .55rem;
      font-size: .7rem; font-weight: 600; cursor: pointer;
      text-transform: none; letter-spacing: 0; transition: background .15s, color .15s;
      vertical-align: middle;
    }}
    .expand-all-btn:hover {{ background: var(--accent); color: #fff; }}
    .expand-all-btn.all-expanded {{ background: var(--accent); color: #fff; }}
    .fn-row td {{ padding: .7rem 1rem; border-top: 1px solid var(--border); vertical-align: middle; }}
    .fn-row {{ cursor: pointer; transition: background .1s; }}
    .fn-row:hover {{ background: var(--surface2); }}
    .fn-row.expanded {{ background: var(--surface2); }}
    .fn-name-cell {{ display: flex; align-items: center; gap: .5rem; }}
    .fn-name {{ font-family: var(--mono); font-size: .9rem; font-weight: 600; color: var(--text); }}
    .chevron {{ color: var(--text3); font-size: .7rem; transition: transform .2s; }}
    .fn-row.expanded .chevron {{ transform: rotate(90deg); color: var(--accent); }}

    .pill {{
      display: inline-flex; align-items: center; gap: .3rem;
      padding: .22rem .65rem; border-radius: 9999px;
      font-size: .75rem; font-weight: 700; white-space: nowrap;
    }}
    .pill-dot {{ width: 6px; height: 6px; border-radius: 50%; flex-shrink: 0; }}

    .badge {{ display: inline-block; padding: .18rem .5rem; border-radius: 5px;
              font-size: .73rem; font-weight: 600; }}
    .badge-pending {{ background: #fef3c7; color: #92400e; }}
    .badge-ok      {{ background: #dcfce7; color: #166534; }}
    [data-theme="dark"] .badge-pending {{ background: #451a03; color: #fbbf24; }}
    [data-theme="dark"] .badge-ok      {{ background: #052e16; color: #4ade80; }}

    .ce-count {{ font-family: var(--mono); font-size: .82rem; }}
    .date-cell {{ font-size: .78rem; color: var(--text3); white-space: nowrap; }}
    .no-results {{ text-align: center; padding: 3rem; color: var(--text3); font-size: .9rem; }}

    /* ── detail panel ── */
    .detail-row td {{
      padding: 0; border-top: none;
      background: var(--bg);
    }}
    .detail-inner {{
      padding: 1.25rem 1.5rem 1.5rem;
      border-top: 2px solid var(--accent);
      animation: slideDown .18s ease;
    }}
    @keyframes slideDown {{ from {{ opacity:0; transform:translateY(-4px) }} to {{ opacity:1; transform:none }} }}
    .detail-notes {{
      font-size: .85rem; color: var(--text2); line-height: 1.7;
      background: var(--surface); border: 1px solid var(--border);
      border-radius: 7px; padding: .85rem 1.1rem; margin-bottom: 1rem;
    }}
    .detail-section-title {{
      font-size: .72rem; font-weight: 700; text-transform: uppercase;
      letter-spacing: .07em; color: var(--text3); margin-bottom: .6rem;
    }}
    .ce-table {{ width: 100%; border-collapse: collapse; font-size: .82rem; border-radius: 7px; overflow: hidden; }}
    .ce-table th {{
      background: var(--surface2); padding: .45rem .75rem;
      font-size: .7rem; font-weight: 700; text-transform: uppercase;
      letter-spacing: .06em; color: var(--text2); cursor: default;
    }}
    .ce-table td {{ padding: .5rem .75rem; border-top: 1px solid var(--border); vertical-align: top; }}
    .ce-table tr:hover td {{ background: var(--surface2); }}
    .ce-sql {{ font-family: var(--mono); word-break: break-all; max-width: 260px; }}
    .ce-result {{ font-family: var(--mono); color: var(--text2); }}
    .ce-error {{ color: #ef4444; font-family: var(--mono); font-size: .78rem; }}
    .ce-expl {{ color: var(--text2); max-width: 260px; line-height: 1.5; }}
    .copy-sql {{ background: none; border: none; cursor: pointer; color: var(--text3);
                 font-size: .75rem; margin-left: .4rem; }}
    .copy-sql:hover {{ color: var(--accent); }}

    /* ── skipped cases ── */
    .skipped-table {{ width: 100%; border-collapse: collapse; font-size: .82rem; border-radius: 7px; overflow: hidden; margin-top: .75rem; }}
    .skipped-table th {{
      background: #fefce8; padding: .45rem .75rem;
      font-size: .7rem; font-weight: 700; text-transform: uppercase;
      letter-spacing: .06em; color: #92400e; cursor: default;
    }}
    [data-theme="dark"] .skipped-table th {{ background: #451a03; color: #fbbf24; }}
    .skipped-table td {{ padding: .5rem .75rem; border-top: 1px solid var(--border); vertical-align: top; }}
    .skipped-badge {{
      display: inline-block; padding: .15rem .5rem; border-radius: 5px;
      font-size: .72rem; font-weight: 600;
      background: #fef3c7; color: #92400e;
    }}
    [data-theme="dark"] .skipped-badge {{ background: #451a03; color: #fbbf24; }}

    /* ── empty state ── */
    .empty-pair {{ text-align:center; padding:3rem 1rem; color:var(--text3); }}
    .empty-pair h3 {{ font-size: 1rem; margin-bottom:.4rem; color:var(--text2); }}
  </style>
</head>
<body>

<nav>
  <div class="nav-brand">
    <span class="logo-chip">SEE</span>
    Migration Coverage Dashboard
  </div>
  <div class="nav-right">
    <span class="nav-generated">Generated {generated}</span>
    <button class="theme-btn" id="themeToggle">🌙 Dark</button>
  </div>
</nav>

<main>
  <!-- Dialect selector -->
  <div class="dialect-bar">
    <label>Dialect pair</label>
    <div class="dialect-selects">
      <select id="srcSelect"></select>
      <span class="arrow-sep">→</span>
      <select id="dstSelect"></select>
      <button class="swap-btn" id="swapBtn" title="Swap source and destination">⇄ Swap</button>
    </div>
  </div>

  <!-- Hero: readiness score + stat cards -->
  <div class="hero">
    <div class="readiness-card">
      <div class="readiness-label">Migration Readiness</div>
      <div class="donut-wrap">
        <svg viewBox="0 0 36 36">
          <circle cx="18" cy="18" r="15.9" fill="none" stroke="var(--border)" stroke-width="3"/>
          <circle id="donutArc" cx="18" cy="18" r="15.9" fill="none"
                  stroke="#10b981" stroke-width="3"
                  stroke-dasharray="0 100" stroke-linecap="round"
                  style="transition: stroke-dasharray .6s ease, stroke .3s"/>
        </svg>
        <div class="donut-score">
          <span class="score-num" id="scoreNum">—</span>
          <span class="score-sub">/ 100</span>
        </div>
      </div>
      <div class="readiness-note" id="readinessNote">Select a dialect pair to see the score.</div>
    </div>
    <div class="stat-cards" id="statCards"></div>
  </div>

  <!-- Toolbar -->
  <div class="toolbar">
    <div class="search-wrap">
      <span class="search-icon">🔍</span>
      <input type="text" id="searchInput" placeholder="Search functions…" autocomplete="off">
    </div>
    <div class="filter-pills" id="filterPills"></div>
    <div class="toolbar-right">
      <button class="icon-btn" id="exportBtn">⬇ Export CSV</button>
      <button class="icon-btn" id="pendingToggle">🔧 Pending only</button>
    </div>
  </div>

  <!-- Table -->
  <div class="table-wrap">
    <table id="fnTable">
      <thead>
        <tr>
          <th data-col="name">
            Function <span class="sort-icon">↕</span>
            <button class="expand-all-btn" id="expandAllBtn" title="Expand all rows">⊞ Expand all</button>
          </th>
          <th data-col="status">Status <span class="sort-icon">↕</span></th>
          <th data-col="pending">Implementation <span class="sort-icon">↕</span></th>
          <th data-col="ce">Counter-examples <span class="sort-icon">↕</span></th>
          <th data-col="last_run">Last run <span class="sort-icon">↕</span></th>
        </tr>
      </thead>
      <tbody id="fnBody"></tbody>
    </table>
  </div>
</main>

<script>
const REGISTRIES = {data_json};
const STATUS_META = {status_meta_json};

const STATUS_ORDER = ["semantically-equivalent","partially-equivalent","not-equivalent","unknown"];

// ── state ──
let currentKey  = "{first_key}";
let filterStatus = "all";
let searchText   = "";
let sortCol      = "status";
let sortAsc      = true;
let pendingOnly  = false;
let expandedRows = new Set();

// ── DOM refs ──
const srcSelect    = document.getElementById("srcSelect");
const dstSelect    = document.getElementById("dstSelect");
const swapBtn      = document.getElementById("swapBtn");
const searchInput  = document.getElementById("searchInput");
const filterPills  = document.getElementById("filterPills");
const fnBody       = document.getElementById("fnBody");
const statCards    = document.getElementById("statCards");
const scoreNum     = document.getElementById("scoreNum");
const donutArc     = document.getElementById("donutArc");
const readinessNote = document.getElementById("readinessNote");
const exportBtn    = document.getElementById("exportBtn");
const pendingToggle = document.getElementById("pendingToggle");
const themeToggle  = document.getElementById("themeToggle");

// ── populate dialect selects ──
function buildDialectSelects() {{
  const sources = [...new Set(Object.values(REGISTRIES).map(r => r.src))];
  const dests   = [...new Set(Object.values(REGISTRIES).map(r => r.dst))];
  sources.forEach(s => {{
    const o = document.createElement("option"); o.value = s; o.textContent = s;
    srcSelect.appendChild(o);
  }});
  dests.forEach(d => {{
    const o = document.createElement("option"); o.value = d; o.textContent = d;
    dstSelect.appendChild(o);
  }});
  // set initial values
  const initial = REGISTRIES[currentKey];
  if (initial) {{ srcSelect.value = initial.src; dstSelect.value = initial.dst; }}
}}

function keyFromSelects() {{
  const src = srcSelect.value; const dst = dstSelect.value;
  return Object.entries(REGISTRIES).find(([,r]) => r.src === src && r.dst === dst)?.[0] ?? null;
}}

function resetFilters() {{
  filterStatus = "all";
  searchText = "";
  pendingOnly = false;
  searchInput.value = "";
  pendingToggle.style.background = "";
  pendingToggle.style.borderColor = "";
  pendingToggle.style.color = "";
}}

function onDialectChange() {{
  const key = keyFromSelects();
  if (key) {{ currentKey = key; expandedRows.clear(); resetFilters(); render(); }}
}}

srcSelect.addEventListener("change", onDialectChange);
dstSelect.addEventListener("change", onDialectChange);
swapBtn.addEventListener("click", () => {{
  const s = srcSelect.value, d = dstSelect.value;
  // Check if the reversed pair exists in the registry before swapping
  const reversedKey = Object.entries(REGISTRIES).find(([,r]) => r.src === d && r.dst === s)?.[0];
  if (reversedKey) {{
    srcSelect.value = d; dstSelect.value = s;
    onDialectChange();
  }} else {{
    swapBtn.textContent = "No reverse pair";
    swapBtn.style.borderColor = "#ef4444";
    swapBtn.style.color = "#ef4444";
    setTimeout(() => {{
      swapBtn.textContent = "⇄ Swap";
      swapBtn.style.borderColor = "";
      swapBtn.style.color = "";
    }}, 1800);
  }}
}});

// ── filter pills ──
function buildFilterPills() {{
  filterPills.innerHTML = "";
  const all = document.createElement("button");
  all.className = "filter-pill" + (filterStatus === "all" ? " active" : "");
  all.dataset.status = "all";
  all.textContent = "All";
  all.style.setProperty("--pill-color", "var(--accent)");
  if (filterStatus === "all") all.style.background = "var(--accent)";
  all.addEventListener("click", () => {{ resetFilters(); buildFilterPills(); renderTable(); }});
  filterPills.appendChild(all);

  STATUS_ORDER.forEach(s => {{
    const m = STATUS_META[s];
    const btn = document.createElement("button");
    btn.className = "filter-pill" + (filterStatus === s ? " active" : "");
    btn.dataset.status = s;
    btn.textContent = m.label;
    if (filterStatus === s) btn.style.background = m.color;
    btn.style.borderColor = filterStatus === s ? "transparent" : m.color;
    btn.style.color = filterStatus === s ? "#fff" : m.color;
    btn.addEventListener("click", () => {{ filterStatus = s; buildFilterPills(); renderTable(); }});
    filterPills.appendChild(btn);
  }});
}}

// ── score & cards ──
function renderHero(rows) {{
  const counts = Object.fromEntries(STATUS_ORDER.map(s => [s, 0]));
  rows.forEach(r => {{ if (counts[r.status] !== undefined) counts[r.status]++; }});
  const total = rows.length || 1;

  // readiness score: equivalent=100, partial=50, not=0, unknown=0
  const score = Math.round(
    ((counts["semantically-equivalent"] * 100 + counts["partially-equivalent"] * 50) / total)
  );
  scoreNum.textContent = score;
  const color = score >= 75 ? "#10b981" : score >= 40 ? "#f59e0b" : "#ef4444";
  donutArc.setAttribute("stroke", color);
  donutArc.setAttribute("stroke-dasharray", `${{(score / 100 * 100).toFixed(1)}} 100`);
  readinessNote.textContent = score >= 80 ? "High confidence — safe to migrate." :
                              score >= 50 ? "Moderate — review diverging functions." :
                                            "Low — significant gaps remain.";

  statCards.innerHTML = "";
  const totalCard = document.createElement("div");
  totalCard.className = "stat-card";
  totalCard.style.cssText = "--c:#6366f1";
  totalCard.innerHTML = `<div class="stat-num">${{rows.length}}</div><div class="stat-label">Functions checked</div><div class="stat-bar"><div class="stat-bar-fill" style="width:100%;background:#6366f1"></div></div>`;
  statCards.appendChild(totalCard);

  STATUS_ORDER.filter(s => s !== "unknown").forEach(s => {{
    const m = STATUS_META[s]; const n = counts[s];
    const pct = Math.round(n / total * 100);
    const card = document.createElement("div");
    card.className = "stat-card";
    card.innerHTML = `
      <div class="stat-num" style="color:${{m.color}}">${{n}}</div>
      <div class="stat-label">${{m.label}}</div>
      <div class="stat-pct">${{pct}}%</div>
      <div class="stat-bar"><div class="stat-bar-fill" style="width:${{pct}}%;background:${{m.color}}"></div></div>`;
    card.style.setProperty("--c", m.color);
    card.style.cssText += `;border-top:3px solid ${{m.color}}`;
    statCards.appendChild(card);
  }});

  // ── KPI: blocked functions ──
  const blocked = rows.filter(r => r.status === "not-equivalent" && r.pending).length;
  const blockedCard = document.createElement("div");
  blockedCard.className = "stat-card stat-card-clickable";
  blockedCard.style.cssText = "border-top:3px solid #dc2626";
  blockedCard.title = "Click to see blocked functions";
  blockedCard.innerHTML = `
    <div class="stat-num" style="color:#dc2626">${{blocked}}</div>
    <div class="stat-label">Blocked</div>
    <div class="stat-pct" style="color:#dc2626;font-weight:600">${{blocked ? "Fix required — click to view" : "None ✓"}}</div>
    <div class="kpi-hint">not-equivalent + fix pending</div>`;
  blockedCard.addEventListener("click", () => {{
    if (!blocked) return;
    filterStatus = "not-equivalent";
    pendingOnly = true;
    pendingToggle.style.background = "var(--accent-bg)";
    pendingToggle.style.borderColor = "var(--accent)";
    pendingToggle.style.color = "var(--accent)";
    buildFilterPills();
    renderTable();
    document.querySelector(".table-wrap").scrollIntoView({{ behavior: "smooth", block: "start" }});
  }});
  statCards.appendChild(blockedCard);

  // ── KPI: data age distribution ──
  const now = Date.now();
  let ageFresh = 0, ageWeek = 0, ageStale = 0;
  rows.forEach(r => {{
    if (!r.last_run) {{ ageStale++; return; }}
    const days = Math.floor((now - new Date(r.last_run).getTime()) / 86400000);
    if (days === 0) ageFresh++;
    else if (days <= 7) ageWeek++;
    else ageStale++;
  }});
  const ageColor = ageStale > 0 ? "#f59e0b" : "#10b981";
  const ageCard = document.createElement("div");
  ageCard.className = "stat-card";
  ageCard.style.cssText = `border-top:3px solid ${{ageColor}}`;
  ageCard.innerHTML = `
    <div class="stat-label">Data Age</div>
    <div style="margin-top:.4rem;font-size:.82rem;display:flex;flex-direction:column;gap:.2rem">
      <div><span style="font-weight:700;color:#10b981">${{ageFresh}}</span> <span style="color:var(--text3)">today</span></div>
      <div><span style="font-weight:700;color:#6366f1">${{ageWeek}}</span> <span style="color:var(--text3)">1–7 days</span></div>
      <div><span style="font-weight:700;color:#f59e0b">${{ageStale}}</span> <span style="color:var(--text3)">&gt;7 days / unknown</span></div>
    </div>
    <div class="kpi-hint" style="margin-top:.4rem">${{ageStale > 0 ? "Some results may be stale — consider re-running." : "All results are current."}}</div>`;
  statCards.appendChild(ageCard);
}}

// ── table ──
function pillHTML(status) {{
  const m = STATUS_META[status] ?? {{ label: status, color: "#6b7280" }};
  const isDark = document.documentElement.dataset.theme === "dark";
  const c = isDark && m.dark ? m.dark : m.color;
  return `<span class="pill" style="background:${{c}}22;color:${{c}};border:1px solid ${{c}}44">
            <span class="pill-dot" style="background:${{c}}"></span>${{m.label}}</span>`;
}}

function badgeHTML(pending) {{
  return pending ? `<span class="badge badge-pending">Fix pending</span>`
                 : `<span class="badge badge-ok">Implemented</span>`;
}}

function isError(s) {{ const t = String(s ?? ""); return t.includes("Error") || t.includes("error"); }}

function ceRowHTML(ex) {{
  const src = isError(ex.source_result)
    ? `<span class="ce-error">${{ex.source_result}}</span>`
    : `<span class="ce-result">${{ex.source_result ?? "—"}}</span>`;
  const tgt = isError(ex.target_result)
    ? `<span class="ce-error">${{ex.target_result}}</span>`
    : `<span class="ce-result">${{ex.target_result ?? "—"}}</span>`;
  const input = (ex.input || "").replace(/</g,"&lt;");
  return `<tr>
    <td><span class="ce-sql">${{input}}</span>
        <button class="copy-sql" title="Copy SQL" onclick="copySql(this,'${{encodeURIComponent(ex.input || "")}}')">⧉</button></td>
    <td>${{src}}</td><td>${{tgt}}</td>
    <td class="ce-expl">${{ex.explanation || ""}}</td>
  </tr>`;
}}

function skippedRowHTML(sk) {{
  const input = (sk.input || "").replace(/</g,"&lt;");
  return `<tr>
    <td><span class="ce-sql">${{input}}</span>
        <button class="copy-sql" title="Copy SQL" onclick="copySql(this,'${{encodeURIComponent(sk.input || "")}}')">⧉</button></td>
    <td class="ce-expl">${{sk.reason || ""}}</td>
  </tr>`;
}}

function detailHTML(row) {{
  const notes = row.notes
    ? `<div class="detail-notes">${{row.notes}}</div>` : "";
  const ces = row.counter_examples.length ? `
    <div class="detail-section-title">Counter-examples (${{row.counter_examples.length}})</div>
    <table class="ce-table">
      <thead><tr><th>Input SQL</th><th>Source result</th><th>Target result</th><th>Explanation</th></tr></thead>
      <tbody>${{row.counter_examples.map(ceRowHTML).join("")}}</tbody>
    </table>` : "";
  const skipped = row.skipped_cases && row.skipped_cases.length ? `
    <div class="detail-section-title" style="margin-top:1rem">
      Skipped cases (${{row.skipped_cases.length}})
      <span class="skipped-badge" style="margin-left:.5rem;font-size:.68rem;text-transform:none;letter-spacing:0">stand-in limitations</span>
    </div>
    <table class="skipped-table">
      <thead><tr><th>Input SQL</th><th>Reason skipped</th></tr></thead>
      <tbody>${{row.skipped_cases.map(skippedRowHTML).join("")}}</tbody>
    </table>` : "";
  return `<tr class="detail-row"><td colspan="5"><div class="detail-inner">${{notes}}${{ces}}${{skipped}}</div></td></tr>`;
}}

function getRows() {{
  const reg = REGISTRIES[currentKey];
  if (!reg) return [];
  return reg.rows;
}}

function filteredSorted() {{
  let rows = getRows();
  if (searchText)   rows = rows.filter(r => r.name.toLowerCase().includes(searchText));
  if (filterStatus !== "all") rows = rows.filter(r => r.status === filterStatus);
  if (pendingOnly)  rows = rows.filter(r => r.pending);

  rows = [...rows].sort((a, b) => {{
    let av, bv;
    if (sortCol === "name")    {{ av = a.name; bv = b.name; }}
    else if (sortCol === "status") {{ av = STATUS_ORDER.indexOf(a.status); bv = STATUS_ORDER.indexOf(b.status); }}
    else if (sortCol === "pending") {{ av = a.pending ? 1 : 0; bv = b.pending ? 1 : 0; }}
    else if (sortCol === "ce") {{ av = a.counter_examples.length; bv = b.counter_examples.length; }}
    else if (sortCol === "last_run") {{ av = a.last_run; bv = b.last_run; }}
    if (av < bv) return sortAsc ? -1 : 1;
    if (av > bv) return sortAsc ?  1 : -1;
    return 0;
  }});
  return rows;
}}

function renderTable() {{
  const rows = filteredSorted();
  if (!rows.length) {{
    fnBody.innerHTML = `<tr><td colspan="5" class="no-results">No functions match your filters.</td></tr>`;
    return;
  }}
  fnBody.innerHTML = rows.map(r => {{
    const expanded = expandedRows.has(r.name);
    const hasDetail = r.notes || r.counter_examples.length || (r.skipped_cases && r.skipped_cases.length);
    const chevron = hasDetail ? `<span class="chevron">▶</span>` : `<span class="chevron" style="opacity:0">▶</span>`;
    const main = `<tr class="fn-row${{expanded ? " expanded" : ""}}" data-fn="${{r.name}}">
      <td><div class="fn-name-cell">${{chevron}}<span class="fn-name">${{r.name}}</span></div></td>
      <td>${{pillHTML(r.status)}}</td>
      <td>${{badgeHTML(r.pending)}}</td>
      <td class="ce-count">${{r.counter_examples.length || "—"}}</td>
      <td class="date-cell">${{r.last_run || "—"}}</td>
    </tr>`;
    return main + (expanded && hasDetail ? detailHTML(r) : "");
  }}).join("");

  // row click
  fnBody.querySelectorAll(".fn-row").forEach(tr => {{
    tr.addEventListener("click", () => {{
      const name = tr.dataset.fn;
      const row = getRows().find(r => r.name === name);
      if (!row || (!row.notes && !row.counter_examples.length && !(row.skipped_cases && row.skipped_cases.length))) return;
      if (expandedRows.has(name)) expandedRows.delete(name);
      else expandedRows.add(name);
      renderTable();
    }});
  }});

  syncExpandAllBtn();
}}

function render() {{
  const rows = getRows();
  renderHero(rows);
  buildFilterPills();
  renderTable();
}}

// ── expand / collapse all ──
function expandableRows() {{
  return filteredSorted().filter(r =>
    r.notes || r.counter_examples.length || (r.skipped_cases && r.skipped_cases.length)
  );
}}

function syncExpandAllBtn() {{
  const btn = document.getElementById("expandAllBtn");
  if (!btn) return;
  const expandable = expandableRows();
  const allExpanded = expandable.length > 0 && expandable.every(r => expandedRows.has(r.name));
  btn.textContent = allExpanded ? "⊟ Collapse all" : "⊞ Expand all";
  btn.classList.toggle("all-expanded", allExpanded);
}}

document.getElementById("expandAllBtn").addEventListener("click", (e) => {{
  e.stopPropagation(); // don't trigger column sort
  const expandable = expandableRows();
  const allExpanded = expandable.every(r => expandedRows.has(r.name));
  if (allExpanded) {{
    expandable.forEach(r => expandedRows.delete(r.name));
  }} else {{
    expandable.forEach(r => expandedRows.add(r.name));
  }}
  renderTable();
  syncExpandAllBtn();
}});

// ── sort ──
document.getElementById("fnTable").querySelectorAll("th[data-col]").forEach(th => {{
  th.addEventListener("click", () => {{
    const col = th.dataset.col;
    if (sortCol === col) sortAsc = !sortAsc;
    else {{ sortCol = col; sortAsc = true; }}
    document.querySelectorAll("th[data-col]").forEach(t => t.classList.remove("sorted"));
    th.classList.add("sorted");
    th.querySelector(".sort-icon").textContent = sortAsc ? "↑" : "↓";
    renderTable();
  }});
}});

// ── search ──
searchInput.addEventListener("input", () => {{ searchText = searchInput.value.toLowerCase().trim(); renderTable(); }});

// ── pending filter ──
pendingToggle.addEventListener("click", () => {{
  pendingOnly = !pendingOnly;
  pendingToggle.style.background = pendingOnly ? "var(--accent-bg)" : "";
  pendingToggle.style.borderColor = pendingOnly ? "var(--accent)" : "";
  pendingToggle.style.color = pendingOnly ? "var(--accent)" : "";
  renderTable();
}});

// ── export CSV ──
exportBtn.addEventListener("click", () => {{
  const rows = filteredSorted();
  const reg = REGISTRIES[currentKey] ?? {{ label: currentKey }};
  const csv = [
    ["Pair", "Function", "Status", "Implementation", "Counter-examples", "Last run"].join(","),
    ...rows.map(r => [
      reg.label, r.name, r.status,
      r.pending ? "Fix pending" : "Implemented",
      r.counter_examples.length, r.last_run
    ].map(v => `"${{v}}"`).join(","))
  ].join("\\n");
  const a = document.createElement("a");
  a.href = "data:text/csv," + encodeURIComponent(csv);
  a.download = `see-coverage-${{currentKey}}.csv`;
  a.click();
}});

// ── copy SQL ──
function copySql(btn, encoded) {{
  navigator.clipboard.writeText(decodeURIComponent(encoded));
  btn.textContent = "✓";
  setTimeout(() => btn.textContent = "⧉", 1200);
}}

// ── theme ──
themeToggle.addEventListener("click", () => {{
  const dark = document.documentElement.dataset.theme === "dark";
  document.documentElement.dataset.theme = dark ? "light" : "dark";
  themeToggle.textContent = dark ? "🌙 Dark" : "☀ Light";
  renderTable(); // re-render pills with updated color mode
}});

// ── init ──
buildDialectSelects();
render();
</script>
</body>
</html>"""


if __name__ == "__main__":
    registries = load_registries()
    html = build_html(registries)
    OUTPUT.write_text(html)
    print(f"Dashboard written to {OUTPUT}")
