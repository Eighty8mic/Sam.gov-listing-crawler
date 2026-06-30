"""
Dee be Industries — SAM.gov Bid Dashboard
Run: streamlit run dashboard.py
"""

import base64
import json
import os
import re
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import streamlit as st
import yaml

# ── Paths ──────────────────────────────────────────────────────────────────────
BASE           = Path(__file__).parent
WATCH_STATE_F  = BASE / "data" / "watch_state.json"
PIPELINE_F     = BASE / "data" / "pipeline_state.json"
LEADS_CSV      = BASE / "data" / "leads.csv"
INTAKE_DIR     = BASE / "data" / "rfq_intake"
CONFIG_F       = BASE / "config.yaml"
TEMPLATES_DIR  = Path(r"C:\Users\School\Documents\deebeindustries.com\Proposal Templates")
LIBRARY_F      = BASE / "data" / "template_library.json"

# ── Lookup tables ──────────────────────────────────────────────────────────────
NAICS_LABELS = {
    "561720": "Janitorial Services",       "561740": "Carpet & Upholstery Cleaning",
    "561790": "Other Building Services",    "561210": "Facilities Support Services",
    "561730": "Landscaping / Grounds",      "561710": "Pest Control",
    "238210": "Electrical Contractors",     "238220": "Plumbing / HVAC",
    "238320": "Painting",                   "238350": "Finish Carpentry",
    "238990": "Specialty Trade Contractors","238910": "Site Preparation",
    "561612": "Security Guards",            "561621": "Security Systems",
    "722310": "Food Service Contractors",   "812331": "Linen Supply",
    "812332": "Industrial Launderers",      "484210": "Office Goods Moving",
    "811310": "Machinery Repair & Maint.",  "811412": "Appliance Repair",
    "562111": "Solid Waste Collection",     "562910": "Remediation Services",
}

NAICS_GROUPS = {
    "Facilities Services": ["561720","561740","561790","561210","561730","561710"],
    "Building Trades":     ["238210","238220","238320","238350","238990","238910"],
    "Security":            ["561612","561621"],
    "Food / Hospitality":  ["722310","812331","812332"],
    "Waste / Environmental":["562111","562910"],
    "Moving / Logistics":  ["484210"],
    "Equipment Maintenance":["811310","811412"],
}

PIPELINE_STATUSES = ["new","qualifying","drafting","review","approved","submitted","awarded","no_bid","lost"]
STATUS_LABELS = {
    "new":"🆕 New","qualifying":"🔍 Qualifying","drafting":"✏️ Drafting",
    "review":"👀 Under Review","approved":"✅ Approved","submitted":"📤 Submitted",
    "awarded":"🏆 Awarded","no_bid":"❌ No Bid","lost":"💔 Lost",
}
STATUS_COLORS = {
    "new":"#1565c0","qualifying":"#6a1b9a","drafting":"#e65100","review":"#f57f17",
    "approved":"#2e7d32","submitted":"#00695c","awarded":"#1b5e20",
    "no_bid":"#616161","lost":"#b71c1c",
}

PROPOSAL_SECTIONS = {
    "tech_volume":      "Technical / Management Volume",
    "past_performance": "Past Performance Volume",
    "price_volume":     "Price / Cost Volume",
    "qc_plan":          "Quality Control Plan",
}

TEMPLATE_FILES = {
    "Technical_Management_Approach_Template_Janitorial.md": ("📄", "Technical / Management Approach"),
    "Past_Performance_Volume_Template_Janitorial.md":        ("📄", "Past Performance Volume"),
    "Price_Narrative_Basis_of_Estimate_Janitorial.md":       ("📄", "Price Narrative / BOE"),
    "Janitorial_Price_Model.xlsx":                           ("📊", "Price Model (Excel)"),
    "QC_Plan_Template_Janitorial.md":                        ("📄", "Quality Control Plan"),
}

MATRIX_CATEGORIES = ["Submission(L)", "Evaluation(M)", "Performance/Scope", "Compliance/Regulatory", "Other"]

# ── Page config ────────────────────────────────────────────────────────────────
st.set_page_config(page_title="DBI Bid Dashboard", page_icon="🏢", layout="wide",
                   initial_sidebar_state="collapsed")

st.markdown("""
<style>
  [data-testid="block-container"] { padding-top: 1.5rem; }
  .status-pill {
    display:inline-block; padding:3px 12px; border-radius:14px;
    font-size:13px; font-weight:600; color:#fff; letter-spacing:.3px;
  }
  .dl-red    { color:#c62828; font-weight:700; font-size:15px; }
  .dl-orange { color:#e65100; font-weight:700; font-size:15px; }
  .dl-yellow { color:#f9a825; font-weight:700; font-size:15px; }
  .dl-green  { color:#2e7d32; font-weight:700; font-size:15px; }
  .dl-grey   { color:#9e9e9e; font-size:14px; }
  .card { background:#f8faff; border:1px solid #dde3f0; border-radius:10px; padding:16px 20px; margin-bottom:12px; }
</style>
""", unsafe_allow_html=True)

# ── Data helpers ───────────────────────────────────────────────────────────────
@st.cache_data(ttl=60)
def load_leads() -> pd.DataFrame:
    if not LEADS_CSV.exists():
        return pd.DataFrame()
    df = pd.read_csv(LEADS_CSV, dtype=str)
    df = df.drop_duplicates("notice_id", keep="last")
    df["response_deadline"] = pd.to_datetime(df["response_deadline"], errors="coerce", utc=True)
    df["posted_date"]       = pd.to_datetime(df["posted_date"],       errors="coerce", utc=True)
    today_ts = pd.Timestamp(date.today(), tz="UTC")
    df["days_left"] = (df["response_deadline"] - today_ts).dt.days
    df["naics_label"] = df["naics_code"].map(NAICS_LABELS).fillna(df["naics_code"])
    return df

def load_watch_state() -> dict:
    return json.loads(WATCH_STATE_F.read_text()) if WATCH_STATE_F.exists() else {}

def load_pipeline() -> dict:
    return json.loads(PIPELINE_F.read_text()) if PIPELINE_F.exists() else {}

def save_pipeline(state: dict):
    PIPELINE_F.parent.mkdir(parents=True, exist_ok=True)
    PIPELINE_F.write_text(json.dumps(state, indent=2))

def load_config() -> dict:
    return yaml.safe_load(CONFIG_F.read_text())

def save_config(cfg: dict):
    CONFIG_F.write_text(yaml.dump(cfg, allow_unicode=True, sort_keys=False))

def get_intake_files(solnum: str) -> list:
    d = INTAKE_DIR / solnum
    return sorted(d.iterdir(), key=lambda p: p.suffix) if d.exists() else []

def get_active_deadline(ws_entry: dict):
    """(days_left, display_str) for the nearest future deadline; (None, None) if none."""
    best_days, best_str = None, None
    for notice in ws_entry.get("notices", {}).values():
        raw = notice.get("responseDeadLine")
        if not raw:
            continue
        try:
            dl = datetime.fromisoformat(raw.replace("Z", "+00:00")).replace(tzinfo=None)
            days = (dl.date() - date.today()).days
            if days >= 0 and (best_days is None or days < best_days):
                best_days = days
                best_str  = dl.strftime("%b %d, %Y  %I:%M %p")
        except (ValueError, TypeError):
            continue
    return best_days, best_str

def dl_badge(days) -> str:
    if days is None:
        return "<span class='dl-grey'>No deadline</span>"
    if days < 0:
        return "<span class='dl-grey'>Expired</span>"
    if days <= 3:
        return f"<span class='dl-red'>🔴 {days} day{'s' if days != 1 else ''} left</span>"
    if days <= 7:
        return f"<span class='dl-orange'>🟠 {days} days left</span>"
    if days <= 14:
        return f"<span class='dl-yellow'>🟡 {days} days left</span>"
    return f"<span class='dl-green'>🟢 {days} days left</span>"

def status_pill(status: str) -> str:
    label = STATUS_LABELS.get(status, status)
    color = STATUS_COLORS.get(status, "#888")
    return f"<span class='status-pill' style='background:{color}'>{label}</span>"

def open_file(path: Path):
    """Open a file with its default Windows application."""
    os.startfile(str(path))

# ── Document / template helpers ────────────────────────────────────────────────
def show_pdf_viewer(pdf_path: Path):
    size_mb = pdf_path.stat().st_size / (1024 * 1024)
    if size_mb > 10:
        st.warning(f"PDF is {size_mb:.1f} MB — too large to embed inline.")
        if st.button("Open in default viewer", key=f"opdf_{pdf_path.name}"):
            open_file(pdf_path)
        return
    b64 = base64.b64encode(pdf_path.read_bytes()).decode()
    st.markdown(
        f'<iframe src="data:application/pdf;base64,{b64}" '
        f'width="100%" height="720px" '
        f'style="border:1px solid #444;border-radius:6px;"></iframe>',
        unsafe_allow_html=True,
    )

def highlight_placeholders(text: str) -> str:
    """Wrap {{PLACEHOLDER}} tokens in a colored span for markdown preview."""
    return re.sub(
        r"(\{\{[A-Z0-9_]+\}\})",
        r'<mark style="background:#ff6b2b33;color:#ff8c42;'
        r'padding:1px 4px;border-radius:3px;font-family:monospace">\1</mark>',
        text,
    )

def list_templates() -> list[Path]:
    """All editable files in the templates directory, sorted by name."""
    if not TEMPLATES_DIR.exists():
        return []
    return sorted(
        p for p in TEMPLATES_DIR.iterdir()
        if p.suffix.lower() in {".md", ".txt", ".csv"} and not p.name.startswith(".")
    )

def list_all_template_files() -> list[Path]:
    """All files in templates dir including xlsx."""
    if not TEMPLATES_DIR.exists():
        return []
    return sorted(
        p for p in TEMPLATES_DIR.iterdir()
        if p.suffix.lower() in {".md", ".txt", ".csv", ".xlsx"} and not p.name.startswith(".")
    )

def load_library() -> dict:
    return json.loads(LIBRARY_F.read_text()) if LIBRARY_F.exists() else {}

def save_library(lib: dict):
    LIBRARY_F.parent.mkdir(parents=True, exist_ok=True)
    LIBRARY_F.write_text(json.dumps(lib, indent=2))

def read_template(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def write_template(path: Path, content: str):
    path.write_text(content, encoding="utf-8")

READONLY_MATRIX_COLS = {"#", "section", "obligation", "category", "requirement", "reference"}

# ── Header ─────────────────────────────────────────────────────────────────────
hdr_l, hdr_r = st.columns([7, 2])
with hdr_l:
    st.title("🏢 Dee be Industries — Bid Dashboard")
with hdr_r:
    st.write("")
    st.write("")
    if st.button("▶ Run Watcher Now", use_container_width=True, type="secondary"):
        with st.spinner("Running watcher…"):
            r = subprocess.run(
                [sys.executable, str(BASE / "watcher.py")],
                cwd=str(BASE), capture_output=True, text=True, timeout=120,
            )
        if r.returncode == 0:
            st.success("Watcher completed.")
            load_leads.clear()
        else:
            st.error(f"Watcher error:\n{(r.stderr or r.stdout)[-500:]}")

st.divider()

# ── Tabs ───────────────────────────────────────────────────────────────────────
tab_ov, tab_leads, tab_watch, tab_docs, tab_pipe = st.tabs([
    "📊 Overview", "📋 Leads", "🎯 Watchboard", "📄 Documents", "🏗️ Pipeline",
])


# ══════════════════════════════════════════════════════════════════════════════
# TAB 1 — OVERVIEW
# ══════════════════════════════════════════════════════════════════════════════
with tab_ov:
    df       = load_leads()
    ws       = load_watch_state()
    pipeline = load_pipeline()

    # Metric row
    m1, m2, m3, m4 = st.columns(4)
    active_df = df[df["days_left"].notna() & (df["days_left"] >= 0)] if not df.empty else df
    in_flight = [v for v in pipeline.values() if v.get("status") not in ("no_bid","lost","awarded")]
    m1.metric("Total Leads", f"{len(df):,}")
    m2.metric("Open Opportunities", len(active_df))
    m3.metric("Watched Solicitations", len(ws))
    m4.metric("Bids In Progress", len(in_flight))

    st.subheader("Deadline Tracker")
    if ws:
        rows = []
        for solnum, entry in ws.items():
            days, dl_str = get_active_deadline(entry)
            pip = pipeline.get(solnum, {})
            rows.append({
                "Solicitation": entry.get("label", solnum),
                "Sol #": solnum,
                "Deadline": dl_str or "—",
                "Days Left": days if days is not None else 9999,
                "Status": STATUS_LABELS.get(pip.get("status","new"), "🆕 New"),
            })
        rows.sort(key=lambda r: r["Days Left"])
        tbl = pd.DataFrame(rows)
        tbl["Days Left"] = tbl["Days Left"].apply(lambda x: x if x != 9999 else "—")
        st.dataframe(tbl, use_container_width=True, hide_index=True)
    else:
        st.info("No solicitations are being watched yet. Add some from the Leads tab.")

    if not df.empty:
        st.subheader("Recent Leads (Last 48 hrs)")
        cutoff = pd.Timestamp(date.today(), tz="UTC") - pd.Timedelta(days=2)
        recent = df[df["posted_date"] >= cutoff]
        if not recent.empty:
            disp = recent[["title","agency","naics_label","set_aside","days_left","url"]].copy()
            disp.columns = ["Title","Agency","NAICS","Set-Aside","Days Left","Link"]
            st.dataframe(disp, use_container_width=True, hide_index=True,
                         column_config={"Link": st.column_config.LinkColumn("Link")})
        else:
            st.info("No leads posted in the last 48 hours. Run the crawler to refresh.")


# ══════════════════════════════════════════════════════════════════════════════
# TAB 2 — LEADS BROWSER
# ══════════════════════════════════════════════════════════════════════════════
with tab_leads:
    df = load_leads()
    if df.empty:
        st.warning("No leads found. Run `python main.py` to fetch opportunities.")
        st.stop()

    # Filters
    with st.expander("🔽 Filters", expanded=True):
        fc1, fc2, fc3, fc4 = st.columns(4)
        with fc1:
            group_filter = st.multiselect("NAICS Category", list(NAICS_GROUPS.keys()))
        with fc2:
            sa_opts = ["All"] + sorted(df["set_aside"].dropna().unique().tolist())
            sa_filter = st.selectbox("Set-Aside", sa_opts, key="leads_sa")
        with fc3:
            state_opts = ["All"] + sorted(df["state"].dropna().unique().tolist())
            state_filter = st.selectbox("State", state_opts, key="leads_state")
        with fc4:
            max_days = st.number_input("Max Days to Deadline", min_value=1, value=90, step=7)
        keyword = st.text_input("🔍 Keyword (title or agency)", "")

    # Apply filters
    fdf = df.copy()
    if group_filter:
        codes = [c for g in group_filter for c in NAICS_GROUPS[g]]
        fdf = fdf[fdf["naics_code"].isin(codes)]
    if sa_filter != "All":
        fdf = fdf[fdf["set_aside"] == sa_filter]
    if state_filter != "All":
        fdf = fdf[fdf["state"] == state_filter]
    fdf = fdf[fdf["days_left"].isna() | (fdf["days_left"] <= max_days)]
    if keyword:
        kw = keyword.lower()
        fdf = fdf[
            fdf["title"].str.lower().str.contains(kw, na=False) |
            fdf["agency"].str.lower().str.contains(kw, na=False)
        ]

    fdf = fdf.sort_values("days_left", na_position="last")
    st.caption(f"**{len(fdf):,}** of {len(df):,} leads match filters")

    disp = fdf[["title","agency","naics_label","set_aside","state","days_left","response_deadline","url"]].copy()
    disp.columns = ["Title","Agency","NAICS","Set-Aside","State","Days Left","Deadline","Link"]

    event = st.dataframe(
        disp,
        use_container_width=True,
        hide_index=True,
        on_select="rerun",
        selection_mode="multi-row",
        column_config={
            "Link":     st.column_config.LinkColumn("Link"),
            "Days Left":st.column_config.NumberColumn("Days Left", format="%d d"),
            "Deadline": st.column_config.DatetimeColumn("Deadline", format="MMM D YYYY"),
        },
    )

    # Add selected to watch list
    selected_idx = event.selection.rows if hasattr(event, "selection") else []
    if selected_idx:
        sel = fdf.iloc[selected_idx]
        st.info(f"{len(sel)} row(s) selected")
        if st.button(f"➕ Add {len(sel)} Selected to Watch List"):
            cfg = load_config()
            watched = cfg.setdefault("watch", {}).setdefault("solicitations", [])
            existing = {str(w.get("number","")) for w in watched}
            added = 0
            for _, row in sel.iterrows():
                nid = str(row.get("notice_id","")).strip()
                if nid and nid not in existing:
                    watched.append({"number": nid, "label": str(row["Title"])[:80]})
                    existing.add(nid)
                    added += 1
            save_config(cfg)
            st.success(f"Added {added} solicitation(s). Run the watcher to establish baselines.")


# ══════════════════════════════════════════════════════════════════════════════
# TAB 3 — WATCHBOARD
# ══════════════════════════════════════════════════════════════════════════════
with tab_watch:
    ws       = load_watch_state()
    pipeline = load_pipeline()

    if not ws:
        st.info("No solicitations in the watch list. Add some from the Leads tab or edit config.yaml.")
    else:
        for solnum, entry in ws.items():
            days, dl_str = get_active_deadline(entry)
            pip = pipeline.get(solnum, {"status": "new", "notes": ""})
            label = entry.get("label", solnum)

            with st.container():
                st.markdown(f"<div class='card'>", unsafe_allow_html=True)

                top_l, top_m, top_r = st.columns([4, 3, 3])
                with top_l:
                    st.markdown(f"### {label}")
                    st.caption(f"Sol # **{solnum}** · Last checked {entry.get('last_checked','—')[:10]}")
                with top_m:
                    st.markdown("**Response Deadline**")
                    if dl_str:
                        st.markdown(f"`{dl_str}`")
                    st.markdown(dl_badge(days), unsafe_allow_html=True)
                with top_r:
                    st.markdown("**Pipeline Status**")
                    st.markdown(status_pill(pip.get("status","new")), unsafe_allow_html=True)

                    # Inline status update
                    with st.expander("Change status"):
                        new_s = st.selectbox(
                            "Status", PIPELINE_STATUSES,
                            index=PIPELINE_STATUSES.index(pip.get("status","new")),
                            format_func=lambda s: STATUS_LABELS[s],
                            key=f"ws_status_{solnum}",
                        )
                        new_n = st.text_input("Note", value=pip.get("notes",""), key=f"ws_note_{solnum}")
                        if st.button("Save", key=f"ws_save_{solnum}"):
                            pipeline[solnum] = {
                                **pip, "status": new_s, "notes": new_n,
                                "label": label,
                                "last_updated": datetime.now().isoformat(timespec="seconds"),
                            }
                            save_pipeline(pipeline)
                            st.success("Saved.")
                            st.rerun()

                # Notice list
                notices = entry.get("notices", {})
                for nid, notice in notices.items():
                    ntype = notice.get("type","—")
                    ndl   = notice.get("responseDeadLine","")
                    ndocs = notice.get("resourceLinks", 0)
                    url   = notice.get("url", f"https://sam.gov/opp/{nid}/view")
                    dl_short = ndl[:10] if ndl else "—"
                    st.markdown(
                        f"&nbsp;&nbsp;**{ntype}** · due {dl_short} · {ndocs} attachment(s) "
                        f"· [Open on SAM.gov ↗]({url})",
                        unsafe_allow_html=True,
                    )

                # Intake summary
                files = get_intake_files(solnum)
                if files:
                    pdfs = sum(1 for f in files if f.suffix.lower() == ".pdf")
                    csvs = sum(1 for f in files if f.suffix.lower() == ".csv")
                    reviewed = len(pip.get("docs_reviewed", []))
                    st.caption(f"📁 {pdfs} PDF(s) · {csvs} compliance matrix(es) · {reviewed}/{len(files)} reviewed → see Documents tab")

                st.markdown("</div>", unsafe_allow_html=True)
                st.write("")


# ══════════════════════════════════════════════════════════════════════════════
# TAB 4 — DOCUMENTS
# ══════════════════════════════════════════════════════════════════════════════
with tab_docs:
    ws       = load_watch_state()
    pipeline = load_pipeline()

    sol_sub, tmpl_sub = st.tabs(["📄 Solicitation Documents", "📝 Proposal Templates"])

    # ══ Sub-tab A: Solicitation docs ══════════════════════════════════════════
    with sol_sub:
        intake_solnums = sorted(d.name for d in INTAKE_DIR.iterdir() if d.is_dir()) \
            if INTAKE_DIR.exists() else []

        if not intake_solnums:
            st.info("No documents downloaded yet. The watcher fetches attachments automatically.")
        else:
            sol_map    = {f"{ws.get(s,{}).get('label',s)} ({s})": s for s in intake_solnums}
            chosen_lbl = st.selectbox("Solicitation", list(sol_map.keys()), key="docs_sol")
            chosen     = sol_map[chosen_lbl]
            files      = get_intake_files(chosen)
            pip        = pipeline.get(chosen, {"docs_reviewed": []})
            reviewed   = set(pip.get("docs_reviewed", []))

            pdfs = [f for f in files if f.suffix.lower() == ".pdf"]
            csvs = [f for f in files if f.suffix.lower() == ".csv"]

            # ── PDF viewer ────────────────────────────────────────────────────
            if pdfs:
                st.markdown("#### PDF Documents")
                pdf_names  = [p.name for p in pdfs]
                chosen_pdf = st.selectbox("Select PDF", pdf_names, key="docs_pdf_sel") \
                    if len(pdfs) > 1 else pdf_names[0]
                pdf_path   = INTAKE_DIR / chosen / chosen_pdf

                rev_col, sz_col = st.columns([3, 1])
                with sz_col:
                    st.caption(f"{pdf_path.stat().st_size // 1024} KB")
                with rev_col:
                    is_rev = chosen_pdf in reviewed
                    if st.checkbox("Mark as reviewed ✓", value=is_rev, key=f"rev_{chosen}_{chosen_pdf}"):
                        reviewed.add(chosen_pdf)
                    else:
                        reviewed.discard(chosen_pdf)

                show_pdf_viewer(pdf_path)

            # ── Compliance matrix editor ──────────────────────────────────────
            if csvs:
                st.markdown("#### Compliance Matrices")
                csv_names  = [f.name for f in csvs]
                chosen_csv = st.selectbox("Select matrix", csv_names, key="docs_csv_sel") \
                    if len(csvs) > 1 else csv_names[0]
                csv_path   = INTAKE_DIR / chosen / chosen_csv

                mdf = pd.read_csv(csv_path, dtype=str).fillna("")

                # Stats
                comp_col = next((c for c in mdf.columns if "compliant" in c.lower()), None)
                total    = len(mdf)
                filled   = int((mdf[comp_col] != "").sum()) if comp_col else 0
                mc1, mc2, mc3 = st.columns(3)
                mc1.metric("Requirements", total)
                mc2.metric("Answered", filled)
                mc3.metric("Remaining", total - filled)

                # Category filter
                cat_sel = "All"
                view_df = mdf.copy()
                if "category" in mdf.columns:
                    cat_opts = ["All"] + sorted(mdf["category"].dropna().unique().tolist())
                    cat_sel  = st.selectbox("Filter by category", cat_opts, key="docs_cat")
                    if cat_sel != "All":
                        view_df = mdf[mdf["category"] == cat_sel].copy()

                # Column config — lock source cols, enable answer cols
                col_cfg = {}
                for c in mdf.columns:
                    if c.lower() in {col.lower() for col in READONLY_MATRIX_COLS}:
                        col_cfg[c] = st.column_config.TextColumn(c, disabled=True, width="medium")
                if comp_col:
                    col_cfg[comp_col] = st.column_config.SelectboxColumn(
                        comp_col, options=["", "Y", "N", "N/A"], width="small"
                    )
                prop_loc = next((c for c in mdf.columns if "location" in c.lower()), None)
                if prop_loc:
                    col_cfg[prop_loc] = st.column_config.TextColumn(prop_loc, width="large")

                edited_view = st.data_editor(
                    view_df, use_container_width=True, hide_index=True,
                    column_config=col_cfg, key=f"matrix_editor_{chosen}_{chosen_csv}",
                    num_rows="fixed",
                )

                # Merge filtered edits back into full df
                if cat_sel != "All":
                    for idx, row in edited_view.iterrows():
                        mdf.loc[idx] = row

                sc1, sc2 = st.columns([2, 3])
                with sc1:
                    if st.button("💾 Save Matrix", key=f"save_matrix_{chosen_csv}",
                                 use_container_width=True):
                        save_df = edited_view if cat_sel == "All" else mdf
                        save_df.to_csv(csv_path, index=False)
                        reviewed.add(chosen_csv)
                        pipeline[chosen] = {
                            **pip,
                            "docs_reviewed": sorted(reviewed | {chosen_csv}),
                            "label": ws.get(chosen, {}).get("label", chosen),
                            "last_updated": datetime.now().isoformat(timespec="seconds"),
                        }
                        save_pipeline(pipeline)
                        st.success(f"Saved {chosen_csv}")
                with sc2:
                    save_name = st.text_input(
                        "Save as template",
                        value=f"{chosen}_{chosen_csv.replace('_matrix.csv','')}",
                        key=f"csv_tmpl_name_{chosen_csv}",
                        label_visibility="collapsed",
                        placeholder="Save as template name…",
                    )
                    if st.button("📋 Save as Template", key=f"csv_as_tmpl_{chosen_csv}",
                                 use_container_width=True):
                        dest = TEMPLATES_DIR / f"{save_name}.csv"
                        edited_view.to_csv(dest, index=False)
                        st.success(f"Saved template: {dest.name}")

            # Review progress save
            if files:
                if st.button("💾 Save Review Progress", key="docs_rev_save"):
                    pipeline[chosen] = {
                        **pip,
                        "docs_reviewed": sorted(reviewed),
                        "label": ws.get(chosen, {}).get("label", chosen),
                        "last_updated": datetime.now().isoformat(timespec="seconds"),
                    }
                    save_pipeline(pipeline)
                    st.success(f"{len(reviewed)}/{len(files)} files marked as reviewed.")

    # ══ Sub-tab B: Proposal Templates ════════════════════════════════════════
    with tmpl_sub:
        if not TEMPLATES_DIR.exists():
            st.error(f"Templates directory not found: `{TEMPLATES_DIR}`")
        else:
            all_tmpl_files = list_all_template_files()

            # Selector + New Template button
            th1, th2 = st.columns([5, 2])
            with th1:
                tmpl_names = [f.name for f in all_tmpl_files]
                if not tmpl_names:
                    st.info("No templates found.")
                    chosen_tmpl_name = None
                else:
                    chosen_tmpl_name = st.selectbox("Select template", tmpl_names, key="tmpl_sel")
            with th2:
                st.write("")
                st.write("")
                if st.button("➕ New Blank Template", use_container_width=True):
                    st.session_state["new_tmpl_mode"] = True

            # New template creation form
            if st.session_state.get("new_tmpl_mode"):
                nn1, nn2 = st.columns([4, 2])
                with nn1:
                    new_tmpl_name = st.text_input(
                        "Template filename (no extension)", key="new_tmpl_name",
                        placeholder="e.g. Tech_Volume_SecurityServices"
                    )
                with nn2:
                    st.write("")
                    st.write("")
                    if st.button("Create", key="create_tmpl") and new_tmpl_name.strip():
                        new_path = TEMPLATES_DIR / f"{new_tmpl_name.strip()}.md"
                        if not new_path.exists():
                            write_template(new_path, f"# {new_tmpl_name}\n\n{{{{PLACEHOLDER}}}}\n")
                            st.session_state["new_tmpl_mode"] = False
                            st.success(f"Created {new_path.name}")
                            st.rerun()
                        else:
                            st.error("File already exists.")

            if not tmpl_names:
                st.stop()

            chosen_tmpl = TEMPLATES_DIR / chosen_tmpl_name
            suffix      = chosen_tmpl.suffix.lower()

            st.divider()

            # ── Markdown / text editor ────────────────────────────────────────
            if suffix in (".md", ".txt"):
                content = read_template(chosen_tmpl)

                view_tab, edit_tab = st.tabs(["👁️ Preview", "✏️ Edit"])

                with view_tab:
                    highlighted = highlight_placeholders(content)
                    st.markdown(highlighted, unsafe_allow_html=True)

                with edit_tab:
                    placeholders = re.findall(r"\{\{[A-Z0-9_]+\}\}", content)
                    if placeholders:
                        unique_ph = sorted(set(placeholders))
                        st.info(
                            f"**{len(unique_ph)} placeholder(s) to fill:** "
                            + "  ·  ".join(f"`{p}`" for p in unique_ph)
                        )

                    edited_content = st.text_area(
                        "Edit template",
                        value=content,
                        height=600,
                        key=f"editor_{chosen_tmpl_name}",
                        label_visibility="collapsed",
                    )

                    ea1, ea2, ea3 = st.columns([2, 3, 2])
                    with ea1:
                        if st.button("💾 Save", use_container_width=True,
                                     key=f"save_tmpl_{chosen_tmpl_name}"):
                            write_template(chosen_tmpl, edited_content)
                            st.success(f"Saved {chosen_tmpl_name}")
                    with ea2:
                        new_name_input = st.text_input(
                            "Save as",
                            value=chosen_tmpl.stem + "_copy",
                            key=f"saveas_{chosen_tmpl_name}",
                            label_visibility="collapsed",
                            placeholder="New template name…",
                        )
                    with ea3:
                        if st.button("📋 Save as New", use_container_width=True,
                                     key=f"saveas_btn_{chosen_tmpl_name}"):
                            dest = TEMPLATES_DIR / f"{new_name_input.strip()}{suffix}"
                            write_template(dest, edited_content)
                            st.success(f"Saved as {dest.name}")
                            st.rerun()

            # ── Excel viewer (read-only + open) ───────────────────────────────
            elif suffix == ".xlsx":
                try:
                    xl = pd.ExcelFile(chosen_tmpl)
                    sheet_names = xl.sheet_names
                    chosen_sheet = st.selectbox("Sheet", sheet_names, key="xl_sheet") \
                        if len(sheet_names) > 1 else sheet_names[0]
                    sheet_df = pd.read_excel(chosen_tmpl, sheet_name=chosen_sheet, dtype=str).fillna("")
                    st.dataframe(sheet_df, use_container_width=True, hide_index=True)
                    st.caption("Edit Excel files in Excel to preserve formulas and formatting.")
                except Exception as e:
                    st.error(f"Could not read Excel file: {e}")

                if st.button("Open in Excel", key=f"open_xl_{chosen_tmpl_name}"):
                    open_file(chosen_tmpl)

            # ── CSV template editor ───────────────────────────────────────────
            elif suffix == ".csv":
                csv_df = pd.read_csv(chosen_tmpl, dtype=str).fillna("")
                edited_csv = st.data_editor(
                    csv_df, use_container_width=True, hide_index=True,
                    num_rows="dynamic", key=f"csv_editor_{chosen_tmpl_name}",
                )
                ca1, ca2, ca3 = st.columns([2, 3, 2])
                with ca1:
                    if st.button("💾 Save", use_container_width=True,
                                 key=f"save_csv_{chosen_tmpl_name}"):
                        edited_csv.to_csv(chosen_tmpl, index=False)
                        st.success(f"Saved {chosen_tmpl_name}")
                with ca2:
                    csv_new_name = st.text_input(
                        "Save as", value=chosen_tmpl.stem + "_copy",
                        key=f"csv_saveas_{chosen_tmpl_name}",
                        label_visibility="collapsed",
                        placeholder="New template name…",
                    )
                with ca3:
                    if st.button("📋 Save as New", use_container_width=True,
                                 key=f"csv_saveas_btn_{chosen_tmpl_name}"):
                        dest = TEMPLATES_DIR / f"{csv_new_name.strip()}.csv"
                        edited_csv.to_csv(dest, index=False)
                        st.success(f"Saved as {dest.name}")
                        st.rerun()


# ══════════════════════════════════════════════════════════════════════════════
# TAB 5 — PIPELINE / APPROVAL
# ══════════════════════════════════════════════════════════════════════════════
with tab_pipe:
    ws       = load_watch_state()
    pipeline = load_pipeline()

    # Seed any watched solicitation not yet in pipeline
    changed = False
    for solnum, entry in ws.items():
        if solnum not in pipeline:
            pipeline[solnum] = {
                "status": "new", "notes": "",
                "docs_reviewed": [],
                "proposal_sections": {k: False for k in PROPOSAL_SECTIONS},
                "label": entry.get("label", solnum),
                "last_updated": datetime.now().isoformat(timespec="seconds"),
            }
            changed = True
    if changed:
        save_pipeline(pipeline)

    if not pipeline:
        st.info("No bids being tracked. Add solicitations to the watch list first.")
        st.stop()

    # Summary table
    st.subheader("Bid Pipeline")
    rows = []
    for solnum, pip in pipeline.items():
        days, dl_str = get_active_deadline(ws.get(solnum, {}))
        secs  = pip.get("proposal_sections", {})
        done  = sum(1 for v in secs.values() if v)
        total = len(PROPOSAL_SECTIONS)
        rows.append({
            "Solicitation":       pip.get("label", solnum),
            "Sol #":              solnum,
            "Status":             STATUS_LABELS.get(pip.get("status","new"),""),
            "Deadline":           dl_str or "—",
            "Days Left":          days if days is not None else 9999,
            "Proposal Progress":  f"{done}/{total} sections",
        })
    rows.sort(key=lambda r: r["Days Left"])
    tbl = pd.DataFrame(rows)
    tbl["Days Left"] = tbl["Days Left"].apply(lambda x: x if x != 9999 else "—")
    st.dataframe(tbl, use_container_width=True, hide_index=True)

    st.divider()

    # Per-bid detail
    st.subheader("Proposal Checklist & Approval")
    sol_map     = {pip.get("label", s): s for s, pip in pipeline.items()}
    chosen_lbl  = st.selectbox("Select bid", list(sol_map.keys()), key="pipe_sel")
    chosen      = sol_map[chosen_lbl]
    pip         = pipeline[chosen]
    days, dl_str = get_active_deadline(ws.get(chosen, {}))

    left, right = st.columns([3, 2])

    with left:
        st.markdown(f"**Status:** {status_pill(pip.get('status','new'))}", unsafe_allow_html=True)
        if dl_str:
            st.markdown(f"**Deadline:** `{dl_str}` &nbsp; {dl_badge(days)}", unsafe_allow_html=True)

        st.markdown("#### Proposal Sections")
        sections    = pip.get("proposal_sections", {k: False for k in PROPOSAL_SECTIONS})
        new_sections = {}
        for key, label in PROPOSAL_SECTIONS.items():
            new_sections[key] = st.checkbox(label, value=sections.get(key, False),
                                            key=f"sec_{chosen}_{key}")

        intake_files = get_intake_files(chosen)
        docs_rev     = pip.get("docs_reviewed", [])
        docs_done    = len(intake_files) > 0 and len(docs_rev) >= len(intake_files)
        st.markdown(
            f"**Documents reviewed:** {len(docs_rev)}/{len(intake_files)} "
            f"{'✅' if docs_done else '⏳ (see Documents tab)'}"
        )

        new_notes = st.text_area("Notes", value=pip.get("notes",""), height=120,
                                 key=f"pipe_notes_{chosen}")

    with right:
        st.markdown("#### Status")
        new_status = st.selectbox(
            "Update to",
            options=PIPELINE_STATUSES,
            index=PIPELINE_STATUSES.index(pip.get("status","new")),
            format_func=lambda s: STATUS_LABELS[s],
            key=f"pipe_status_{chosen}",
        )

        if st.button("💾 Save Changes", use_container_width=True, key=f"pipe_save_{chosen}"):
            pipeline[chosen] = {
                **pip,
                "status":           new_status,
                "notes":            new_notes,
                "proposal_sections":new_sections,
                "last_updated":     datetime.now().isoformat(timespec="seconds"),
            }
            save_pipeline(pipeline)
            st.success("Saved.")
            st.rerun()

        st.divider()
        st.markdown("#### Approve Bid Package")

        all_secs_done  = all(new_sections.values())
        ready_to_approve = all_secs_done and docs_done

        if ready_to_approve:
            if st.button("✅ Approve Bid Package", type="primary",
                         use_container_width=True, key=f"approve_{chosen}"):
                pipeline[chosen] = {
                    **pip,
                    "status":           "approved",
                    "notes":            new_notes,
                    "proposal_sections":new_sections,
                    "approved_at":      datetime.now().isoformat(timespec="seconds"),
                    "last_updated":     datetime.now().isoformat(timespec="seconds"),
                }
                save_pipeline(pipeline)
                st.balloons()
                st.success("Bid package approved — ready to submit!")
                st.rerun()
        else:
            blockers = []
            if not all_secs_done:
                missing = [PROPOSAL_SECTIONS[k] for k, v in new_sections.items() if not v]
                blockers.append("Incomplete sections: " + ", ".join(missing))
            if not docs_done:
                blockers.append(f"Documents: {len(docs_rev)}/{len(intake_files)} reviewed")
            for b in blockers:
                st.warning(f"⚠️ {b}")

        if pip.get("status") == "approved":
            st.divider()
            if st.button("📤 Mark as Submitted", use_container_width=True,
                         key=f"submit_{chosen}"):
                pipeline[chosen] = {
                    **pip,
                    "status":       "submitted",
                    "submitted_at": datetime.now().isoformat(timespec="seconds"),
                    "last_updated": datetime.now().isoformat(timespec="seconds"),
                }
                save_pipeline(pipeline)
                st.success("Marked as submitted.")
                st.rerun()

        if pip.get("approved_at"):
            st.caption(f"Approved: {pip['approved_at'][:19]}")
        if pip.get("submitted_at"):
            st.caption(f"Submitted: {pip['submitted_at'][:19]}")
