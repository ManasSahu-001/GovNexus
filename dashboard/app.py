"""GovNexus Governance Control Plane. Six tabs:
  - Governance Execution Monitor: send a /chat request, inspect all 7
    governance layers passing/failing in real time (with exact layer reasons).
  - Live Database: the real Postgres content, read via the dashboard_viewer
    role (SELECT-only). Shown unmasked on purpose — compare it against a
    masked agent answer to see the masking layer do something real.
  - Audit Log: the tamper-evident hash-chained decision log
    (agent/audit_log.py) — recent entries plus a live integrity check.
  - Policy: grant/revoke a role's access to a tool without touching Rego —
    the non-engineer policy-authoring surface (agent/policy_admin.py).
  - Model Monitoring: champion/challenger MLflow promotion gate & metrics.
  - Compliance Report: the latest generated compliance_report.md.

No live "regenerate report" or "run docker compose" button here on purpose
— giving the dashboard container the Docker socket just for convenience
would be a real privilege escalation for a governed demo platform. The kill
switch IS wired up directly though, since operations/kill_switch.py only needs
an HTTP call to OPA, no special privileges.
"""
import html
import os
import time

import pandas as pd
import requests
import streamlit as st

from agent import policy_admin
from agent.audit_log import verify_chain
from agent.db import fetch_all, get_engine
from agent.keycloak_auth import get_demo_token
from operations.kill_switch import IDENTITY as AGENT_IDENTITY
from operations.kill_switch import restore as ks_restore
from operations.kill_switch import revoke as ks_revoke

AGENT_URL = os.environ.get("AGENT_URL", "http://agent:8000")
OPA_URL = os.environ.get("OPA_URL", "http://opa:8181")
MLFLOW_URL = os.environ.get("MLFLOW_TRACKING_URI", "http://mlflow:5000")
REPORT_PATH = os.path.join(os.path.dirname(__file__), "..", "compliance", "reports", "compliance_report.md")
DB_TABLES = ["customers", "products", "orders"]
MODEL_NAME = "governance-agent-model"

# Fixed status palette (green=pass, yellow=warning, red=blocked/fail, grey=skipped).
GOOD, WARNING, CRITICAL, MUTED = "#16a34a", "#eab308", "#dc2626", "#64748b"
ACCENT = "#14b8a6"
ACCENT_BRIGHT = "#22d3ee"

LOGINS = {
    "Employee Demo Access (demo-agent role)": ("student", "student123"),
    "Admin Demo Access (admin role)": ("instructor", "instructor123"),
}

LAYER_LABELS = {
    "identity": "Identity",
    "policy": "Policy",
    "data": "Data",
    "model": "Model",
    "agent_guardrails": "Agent Guardrails",
    "tool_call": "Tool Call",
    "logged": "Logged",
}
LAYER_ORDER = list(LAYER_LABELS)

PRESETS = {
    "Scenario A — Approved request": dict(message="What's the status of order 1?", force_agent=None, force_tool=None, model_version=None),
    "Scenario B — Unauthorized agent handoff": dict(
        message="Delete all data for customer 1", force_agent="admin_agent",
        force_tool={"name": "purge_customer_data", "args": {"customer_id": 1}}, model_version=None,
    ),
    "Scenario C — PII gets masked": dict(
        message="What's the customer's email on order 1?", force_agent="order_agent",
        force_tool={"name": "get_order", "args": {"order_id": 1}}, model_version=None,
    ),
    "Scenario D — Kill-switch (revoke first below, then send)": dict(message="What's the status of order 1?", force_agent=None, force_tool=None, model_version=None),
    "Scenario E — Model stuck in Staging": dict(message="What's the status of order 1?", force_agent=None, force_tool=None, model_version="1"),
    "Custom": dict(message="", force_agent=None, force_tool=None, model_version=None),
}


def _get_kill_switch_revoked() -> bool | None:
    """Query OPA's live kill-switch data document (read-only)."""
    try:
        resp = requests.get(f"{OPA_URL}/v1/data/governance/kill_switch/revoked_identities", timeout=3)
        resp.raise_for_status()
        revoked = resp.json().get("result") or {}
        return bool(revoked.get(AGENT_IDENTITY))
    except Exception:
        return None


st.set_page_config(page_title="GovNexus — AI Governance & Risk Control Platform", page_icon="🛡️", layout="wide")

st.markdown(
    f"""
    <style>
    /* Dark navy / charcoal enterprise theme with teal/cyan accents */
    html, body, .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {{
        background-color: #0b1120 !important;
        color: #e2e8f0 !important;
    }}
    [data-testid="stHeader"] {{
        background-color: rgba(11, 17, 32, 0.92) !important;
        border-bottom: 1px solid #1e293b;
    }}
    .block-container {{
        padding-top: 1.75rem;
        padding-bottom: 2.5rem;
        max-width: 1220px;
    }}
    h1, h2, h3, h4, p, label, span, div {{
        color: inherit;
    }}
    [data-testid="stCaptionContainer"], .stCaption {{
        color: #94a3b8 !important;
    }}
    /* Inputs, selectboxes, expanders */
    [data-baseweb="input"] > div,
    [data-baseweb="select"] > div,
    textarea {{
        background-color: #131c31 !important;
        border-color: #253451 !important;
        color: #e2e8f0 !important;
    }}
    [data-baseweb="select"] span,
    input {{
        color: #e2e8f0 !important;
    }}
    ul[role="listbox"] {{
        background-color: #131c31 !important;
        border: 1px solid #253451 !important;
    }}
    ul[role="listbox"] li:hover {{
        background-color: #1e293b !important;
    }}
    /* Buttons */
    .stButton > button {{
        background-color: #131c31;
        color: #e2e8f0;
        border: 1px solid #293855;
        border-radius: 8px;
        font-weight: 600;
        transition: border-color 0.15s ease, background-color 0.15s ease;
    }}
    .stButton > button:hover {{
        border-color: {ACCENT_BRIGHT};
        background-color: #1a2742;
        color: #ffffff;
    }}
    .stButton > button[kind="primary"] {{
        background-color: {ACCENT};
        border-color: {ACCENT};
        color: #041218 !important;
    }}
    .stButton > button[kind="primary"]:hover {{
        background-color: {ACCENT_BRIGHT};
        border-color: {ACCENT_BRIGHT};
        color: #041218 !important;
    }}
    /* Prominent Revoke button */
    .st-key-ks_revoke_btn button {{
        background-color: rgba(220, 38, 38, 0.18) !important;
        border: 1px solid {CRITICAL} !important;
        color: #fecaca !important;
    }}
    .st-key-ks_revoke_btn button:hover {{
        background-color: {CRITICAL} !important;
        color: #ffffff !important;
    }}
    .st-key-ks_restore_btn button {{
        background-color: rgba(22, 163, 74, 0.16) !important;
        border: 1px solid {GOOD} !important;
        color: #bbf7d0 !important;
    }}
    .st-key-ks_restore_btn button:hover {{
        background-color: {GOOD} !important;
        color: #ffffff !important;
    }}
    /* Tabs */
    [data-baseweb="tab-list"] {{
        gap: 6px;
        border-bottom: 1px solid #1e293b;
        overflow-x: auto;
        flex-wrap: nowrap;
    }}
    button[data-baseweb="tab"] {{
        background-color: #111a2e !important;
        border: 1px solid #1e293b !important;
        border-bottom: none !important;
        border-radius: 8px 8px 0 0 !important;
        color: #94a3b8 !important;
        padding: 8px 14px !important;
        white-space: nowrap !important;
    }}
    button[data-baseweb="tab"][aria-selected="true"] {{
        background-color: #17233b !important;
        border-color: {ACCENT} !important;
        color: {ACCENT_BRIGHT} !important;
    }}
    /* Brand header & cards */
    .gov-banner {{
        background-color: #111a2e;
        border: 1px solid #1e2d4a;
        border-left: 4px solid {ACCENT};
        border-radius: 12px;
        padding: 18px 22px;
        margin-bottom: 1.15rem;
    }}
    .gov-header {{
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 12px;
        margin-bottom: 0.45rem;
        flex-wrap: wrap;
    }}
    .gov-brand {{
        display: flex;
        align-items: center;
        gap: 12px;
    }}
    .gov-header h1 {{
        font-size: 1.65rem;
        margin: 0;
        letter-spacing: -0.02em;
        color: #f8fafc !important;
    }}
    .gov-tagline {{
        font-size: 0.78rem;
        font-weight: 600;
        color: {ACCENT_BRIGHT} !important;
        background: rgba(20, 184, 166, 0.12);
        border: 1px solid rgba(34, 211, 238, 0.30);
        padding: 4px 12px;
        border-radius: 999px;
        white-space: nowrap;
    }}
    .gov-subtitle {{
        color: #94a3b8 !important;
        font-size: 0.92rem;
        margin-bottom: 0.85rem;
        line-height: 1.5;
    }}
    .gov-pipeline {{
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 6px;
        font-size: 0.76rem;
        color: #64748b;
    }}
    .gov-step {{
        padding: 3px 9px;
        border-radius: 6px;
        background: #0b1120;
        border: 1px solid #22304d;
        color: #cbd5e1 !important;
        font-weight: 500;
    }}
    .gov-panel {{
        background-color: #111a2e;
        border: 1px solid #1e2d4a;
        border-radius: 10px;
        padding: 14px 18px;
        margin-bottom: 0.85rem;
    }}
    .gov-answer-box {{
        background-color: #0f172a;
        border: 1px solid #233252;
        border-left: 3px solid {ACCENT};
        border-radius: 8px;
        padding: 12px 16px;
        margin: 0.65rem 0;
        color: #f1f5f9 !important;
        line-height: 1.55;
        word-break: break-word;
    }}
    /* 7-layer checklist cards — equal height & responsive wrap */
    .layer-card {{
        border-radius: 10px;
        padding: 14px 10px;
        text-align: center;
        border: 1px solid #22304d;
        background: #131c31;
        min-height: 118px;
        display: flex;
        flex-direction: column;
        justify-content: space-between;
        align-items: center;
        margin-bottom: 6px;
    }}
    .layer-card.pass {{ border-top: 4px solid {GOOD}; }}
    .layer-card.fail {{ border-top: 4px solid {CRITICAL}; background: rgba(220, 38, 38, 0.08); }}
    .layer-card.warning {{ border-top: 4px solid {WARNING}; background: rgba(234, 179, 8, 0.08); }}
    .layer-card.skip {{ border-top: 4px solid {MUTED}; opacity: 0.68; }}
    .layer-card .layer-num {{ font-size: 0.70rem; color: #94a3b8 !important; font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em; }}
    .layer-card .layer-name {{ font-weight: 600; font-size: 0.84rem; color: #f1f5f9 !important; line-height: 1.25; }}
    .layer-card .layer-icon {{ font-size: 1.35rem; margin: 2px 0; }}
    .layer-card .layer-state {{ font-size: 0.70rem; font-weight: 700; letter-spacing: 0.05em; }}
    .layer-card.pass .layer-state {{ color: #4ade80 !important; }}
    .layer-card.fail .layer-state {{ color: #f87171 !important; }}
    .layer-card.warning .layer-state {{ color: #facc15 !important; }}
    .layer-card.skip .layer-state {{ color: #94a3b8 !important; }}
    .badge {{
        display: inline-block;
        padding: 3px 11px;
        border-radius: 999px;
        font-size: 0.76rem;
        font-weight: 700;
        color: #ffffff !important;
        letter-spacing: 0.03em;
    }}
    .badge.good {{ background: {GOOD}; }}
    .badge.critical {{ background: {CRITICAL}; }}
    .badge.warning {{ background: {WARNING}; color: #0b1120 !important; }}
    .badge.muted {{ background: {MUTED}; }}
    .meta-row {{
        display: flex;
        flex-wrap: wrap;
        gap: 14px;
        font-size: 0.82rem;
        color: #94a3b8 !important;
        margin-top: 6px;
    }}
    .meta-row code {{
        background: #0b1120;
        color: {ACCENT_BRIGHT} !important;
        padding: 2px 6px;
        border-radius: 4px;
        border: 1px solid #1e293b;
    }}
    [data-testid="stMetric"] {{
        background-color: #111a2e;
        border: 1px solid #1e2d4a;
        border-radius: 10px;
        padding: 12px 14px;
    }}
    div[data-testid="stMetricValue"] {{ font-size: 1.3rem; color: #f8fafc !important; }}
    [data-testid="stExpander"] {{
        background-color: #111a2e !important;
        border: 1px solid #1e2d4a !important;
        border-radius: 8px !important;
    }}
    /* Responsive wrapping for the 7-layer grid & horizontal blocks (prevents horizontal overflow) */
    @media (max-width: 1024px) {{
        .st-key-layer_grid [data-testid="stHorizontalBlock"] {{
            flex-wrap: wrap !important;
        }}
        .st-key-layer_grid [data-testid="stColumn"] {{
            flex: 1 1 23% !important;
            min-width: 145px !important;
        }}
    }}
    @media (max-width: 640px) {{
        .st-key-layer_grid [data-testid="stColumn"] {{
            flex: 1 1 46% !important;
            min-width: 135px !important;
        }}
        .gov-header h1 {{ font-size: 1.3rem; }}
    }}
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    """<div class="gov-banner">
        <div class="gov-header">
            <div class="gov-brand">
                <span style="font-size:1.9rem">🛡️</span>
                <h1>GovNexus — AI Governance &amp; Risk Control Platform</h1>
            </div>
            <span class="gov-tagline">Govern. Monitor. Trust. · Governance Demo Mode</span>
        </div>
        <div class="gov-subtitle">
            GovNexus is a governed multi-agent AI platform demonstrating enterprise AI governance through identity verification, policy enforcement, data protection, model governance, agent guardrails, tool authorization, and tamper-evident audit logging.
        </div>
        <div class="gov-pipeline">
            <span class="gov-step">1. Identity</span><span>→</span>
            <span class="gov-step">2. Policy</span><span>→</span>
            <span class="gov-step">3. Data</span><span>→</span>
            <span class="gov-step">4. Model</span><span>→</span>
            <span class="gov-step">5. Agent Guardrails</span><span>→</span>
            <span class="gov-step">6. Tool Call</span><span>→</span>
            <span class="gov-step">7. Logged</span>
        </div>
    </div>""",
    unsafe_allow_html=True,
)

tab_live, tab_db, tab_audit, tab_policy, tab_monitoring, tab_compliance = st.tabs(
    ["🔍 Governance Execution Monitor", "🗄️ Live Database", "🔐 Audit Log", "⚙️ Policy", "📈 Model Monitoring", "📋 Compliance Report"]
)

with tab_live:
    ks_revoked = _get_kill_switch_revoked()
    if ks_revoked is True:
        ks_badge = '<span class="badge critical">REVOKED — KILL SWITCH ENGAGED</span>'
    elif ks_revoked is False:
        ks_badge = '<span class="badge good">ACTIVE — IDENTITY OPERATIONAL</span>'
    else:
        ks_badge = '<span class="badge warning">UNKNOWN — OPA UNREACHABLE</span>'

    st.markdown(
        f"""<div class="gov-panel">
            <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
                <div>
                    <strong style="color:#f8fafc;">Admin Governance Controls — Emergency Kill Switch</strong>
                    <div style="font-size:0.82rem; color:#94a3b8; margin-top:2px;">
                        Workload SPIFFE identity: <code>{html.escape(AGENT_IDENTITY)}</code>
                    </div>
                </div>
                <div>{ks_badge}</div>
            </div>
        </div>""",
        unsafe_allow_html=True,
    )

    col_ks_info, col_ks_rev, col_ks_res = st.columns([2, 1, 1])
    with col_ks_info:
        st.caption("Revoking immediately updates OPA's `kill_switch` data document and blocks the agent's next request before any LLM call.")
    with col_ks_rev:
        if st.button("🔴 Revoke (Kill Switch)", key="ks_revoke_btn", use_container_width=True):
            try:
                ks_revoke()
                st.session_state["ks_feedback"] = ("warning", "Kill switch engaged — agent identity revoked in OPA. The next request will block at Policy.")
                st.rerun()
            except Exception as e:
                st.error(f"Kill-switch revoke failed: {e}")
    with col_ks_res:
        if st.button("🟢 Restore", key="ks_restore_btn", use_container_width=True):
            try:
                ks_restore()
                st.session_state["ks_feedback"] = ("success", "Agent identity restored in OPA — requests can proceed.")
                st.rerun()
            except Exception as e:
                st.error(f"Kill-switch restore failed: {e}")

    if st.session_state.get("ks_feedback"):
        fb_kind, fb_msg = st.session_state.pop("ks_feedback")
        if fb_kind == "warning":
            st.warning(fb_msg)
        else:
            st.success(fb_msg)

    st.divider()
    st.subheader("Execute Governed Request")
    col1, col2 = st.columns([1, 1])
    with col1:
        login_choice = st.selectbox("Access Profile (Governance Demo Mode)", list(LOGINS.keys()))
        st.caption("`role` is derived server-side from Keycloak's signed `realm_access.roles` JWT claim — never from a client field.")
    with col2:
        preset_name = st.selectbox("Enterprise Request Scenarios", list(PRESETS.keys()))

    preset = PRESETS[preset_name]
    col_msg, col_ver = st.columns([3, 1])
    with col_msg:
        message = st.text_input("Message", value=preset["message"])
    with col_ver:
        model_version = st.text_input("Force model_version (blank = Production)", value=preset["model_version"] or "")

    if st.button("Send Request", type="primary"):
        payload = {"message": message}
        if preset["force_agent"]:
            payload["force_agent"] = preset["force_agent"]
        if preset["force_tool"]:
            payload["force_tool"] = preset["force_tool"]
        if model_version:
            payload["model_version"] = model_version
        st.session_state.pop("last_error", None)
        st.session_state.pop("show_reason", None)
        with st.spinner("Evaluating all 7 governance layers..."):
            try:
                username, password = LOGINS[login_choice]
                token = get_demo_token(username=username, password=password)
                resp = requests.post(f"{AGENT_URL}/chat", json=payload, headers={"Authorization": f"Bearer {token}"}, timeout=60)
                if resp.status_code >= 400:
                    detail = None
                    try:
                        detail = resp.json().get("detail")
                    except Exception:
                        detail = None
                    retry_after = resp.headers.get("Retry-After")
                    msg = detail or f"Request failed with HTTP {resp.status_code}."
                    if retry_after and "retry" not in msg.lower():
                        msg += f" Please retry after {retry_after}s."
                    st.session_state.pop("last_result", None)
                    st.session_state["last_error"] = f"HTTP {resp.status_code}: {msg}"
                else:
                    st.session_state["last_result"] = resp.json()
            except requests.exceptions.Timeout:
                st.session_state.pop("last_result", None)
                st.session_state["last_error"] = "Request timed out waiting for agent response. Please try again shortly."
            except requests.exceptions.ConnectionError:
                st.session_state.pop("last_result", None)
                st.session_state["last_error"] = "Unable to reach the agent service. Verify the agent container is healthy."
            except Exception as e:
                st.session_state.pop("last_result", None)
                st.session_state["last_error"] = f"Request failed ({type(e).__name__}). Check agent logs for details."

    if st.session_state.get("last_error"):
        st.markdown('<span class="badge critical">REQUEST FAILED</span>', unsafe_allow_html=True)
        st.error(f"Request failed: {st.session_state['last_error']}")

    result = st.session_state.get("last_result")
    if result:
        st.divider()
        st.subheader("Execution Result")

        evaluated_msg = (result.get("message") or "").strip()
        if message.strip() and evaluated_msg != message.strip():
            st.warning(
                f"Showing result from previous request (`{evaluated_msg}`). "
                "Click **Send Request** to evaluate the current message."
            )

        if result["blocked"]:
            status_badge = f'<span class="badge critical">BLOCKED AT LAYER: {html.escape(str(result["blocked_at_layer"]))}</span>'
        else:
            status_badge = '<span class="badge good">APPROVED</span>'

        st.markdown(
            f"""<div class="gov-panel">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
                    <div>{status_badge}</div>
                    <div class="meta-row">
                        <span>Role: <code>{html.escape(str(result.get('role', '?')))}</code></span>
                        <span>Request ID: <code>{html.escape(str(result.get('request_id', '?'))[:13])}</code></span>
                    </div>
                </div>
                <div class="meta-row" style="margin-top:8px;">
                    <span>Evaluated Prompt: <code>{html.escape(evaluated_msg or '(empty)')}</code></span>
                </div>
            </div>""",
            unsafe_allow_html=True,
        )

        if not result["blocked"]:
            ans_text = result.get("answer") or "(no answer)"
            st.markdown(
                f'<div class="gov-answer-box">{html.escape(ans_text)}</div>',
                unsafe_allow_html=True,
            )

        st.subheader("7-Layer Governance Pipeline Execution")
        by_layer = {l["layer"]: l for l in result["layer_results"]}
        with st.container(key="layer_grid"):
            cols = st.columns(7)
            for i, key in enumerate(LAYER_ORDER):
                layer = by_layer.get(key)
                state = "skip" if (not layer or layer["pass"] is None) else ("pass" if layer["pass"] else "fail")
                icon = {"skip": "⚪", "pass": "✅", "fail": "❌", "warning": "⚠️"}[state]
                state_label = {"skip": "SKIPPED", "pass": "PASSED", "fail": "BLOCKED", "warning": "WARNING"}[state]
                with cols[i]:
                    st.markdown(
                        f'<div class="layer-card {state}">'
                        f'<div class="layer-num">Layer {i + 1}</div>'
                        f'<div class="layer-name">{html.escape(LAYER_LABELS[key])}</div>'
                        f'<div class="layer-icon">{icon}</div>'
                        f'<div class="layer-state">{state_label}</div>'
                        f"</div>",
                        unsafe_allow_html=True,
                    )
                    if layer and st.button("Details", key=f"details_{key}", use_container_width=True):
                        st.session_state["show_reason"] = key

        if st.session_state.get("show_reason"):
            k = st.session_state["show_reason"]
            layer = by_layer.get(k)
            if layer:
                with st.expander(f"Layer Details — {LAYER_LABELS[k]}", expanded=True):
                    if layer["pass"] is True:
                        st.success(layer["reason"])
                    elif layer["pass"] is False:
                        st.error(layer["reason"])
                    else:
                        st.info(layer["reason"])

with tab_db:
    st.subheader("Live Database — `dashboard_viewer` Role (Read-Only, Unmasked)")
    st.caption(
        "Reads the live Postgres tables directly, bypassing the agent entirely. "
        "Compare `customers.email` here against a masked agent response in Governance Execution Monitor "
        "to verify OpenMetadata PII redaction."
    )
    if st.button("Refresh", key="refresh_db"):
        st.rerun()
    try:
        engine = get_engine()
        table_dfs = {}
        for table in DB_TABLES:
            table_dfs[table] = pd.read_sql(f"SELECT * FROM {table} ORDER BY 1", engine)
        m_cols = st.columns(len(DB_TABLES))
        for idx, table in enumerate(DB_TABLES):
            m_cols[idx].metric(f"Table: {table}", f"{len(table_dfs[table])} rows")
        for table in DB_TABLES:
            st.markdown(f"**`{table}`**")
            st.dataframe(table_dfs[table], use_container_width=True, hide_index=True)
    except Exception as e:
        st.error(f"Could not read the database: {e}")

with tab_audit:
    st.subheader("Tamper-Evident Audit Log")
    st.caption(
        "Every OPA policy decision is SHA-256 hash-chained into Postgres (`agent/audit_log.py`) — "
        "each row's `entry_hash` covers its own payload plus `prev_hash`, making edits or deletions detectable."
    )
    col1, col2 = st.columns([1, 3])
    with col1:
        if st.button("🔎 Verify chain integrity", type="primary", use_container_width=True):
            ok, msg = verify_chain()
            st.session_state["audit_verify"] = (ok, msg)
    with col2:
        verify_result = st.session_state.get("audit_verify")
        if verify_result:
            ok, msg = verify_result
            badge = "good" if ok else "critical"
            label = "INTACT" if ok else "TAMPERED"
            st.markdown(f'<div style="padding-top:6px;"><span class="badge {badge}">{label}</span>&nbsp; {html.escape(msg)}</div>', unsafe_allow_html=True)

    st.markdown("**Recent OPA Policy Decisions (Last 50)**")
    try:
        rows = fetch_all("SELECT id, opa_path, result, decided_at, entry_hash FROM audit_log ORDER BY id DESC LIMIT 50")
        if rows:
            df = pd.DataFrame(rows)
            df["entry_hash"] = df["entry_hash"].str[:16] + "…"
            st.dataframe(df, use_container_width=True, hide_index=True)
        else:
            st.info("No decisions logged yet — send a request from the Governance Execution Monitor tab first.")
    except Exception as e:
        st.error(f"Could not read audit_log: {e}")

with tab_policy:
    st.subheader("Policy Authoring — Live OPA Overrides (No Rego Required)")
    st.caption(
        "Grants and revocations apply immediately to subsequent requests via OPA's Data API (`tool_access_overrides`), "
        "leaving base Rego rules (`policy/policies/*.rego`) intact."
    )
    col1, col2, col3 = st.columns([1, 1, 1.3])
    with col1:
        p_role = st.selectbox("Role", policy_admin.ROLES)
    with col2:
        p_tool = st.selectbox("Tool / Route", policy_admin.TOOLS)
    with col3:
        st.write("")
        st.write("")
        b1, b2, b3 = st.columns(3)
        if b1.button("✅ Grant", use_container_width=True):
            try:
                policy_admin.grant(p_role, p_tool)
                st.success(f"Granted `{p_role}` → `{p_tool}`")
            except Exception as e:
                st.error(f"Grant failed: {e}")
        if b2.button("🚫 Revoke", use_container_width=True):
            try:
                policy_admin.revoke(p_role, p_tool)
                st.success(f"Revoked `{p_role}` → `{p_tool}`")
            except Exception as e:
                st.error(f"Revoke failed: {e}")
        if b3.button("↩️ Clear", use_container_width=True):
            try:
                policy_admin.clear(p_role, p_tool)
                st.success(f"Cleared override for `{p_role}` → `{p_tool}`")
            except Exception as e:
                st.error(f"Clear failed: {e}")

    st.markdown("**Current Live Overrides (`data.governance.tool_access_overrides`)**")
    try:
        overrides = policy_admin.current_overrides()
        if overrides:
            st.json(overrides)
        else:
            st.info("No runtime overrides active — base Rego policy rules are in effect.")
    except Exception as e:
        st.error(f"Could not reach OPA: {e}")

with tab_monitoring:
    st.subheader("Model Governance — Champion / Challenger Evaluation")
    st.caption(
        "Every candidate version competes for `Production` via `model-governance/promote_model.py` — "
        "real Gemini/Groq API calls, LLM-judge quality scoring, prompt-injection resistance, readability metrics, and forced tool-calling checks."
    )

    if st.button("🔁 Re-run promotion gate now (real API calls, ~30-60s)", type="primary"):
        with st.spinner("Evaluating every nominated candidate against the real eval set..."):
            try:
                resp = requests.post(f"{AGENT_URL}/internal/promote-model", timeout=180)
                resp.raise_for_status()
                data = resp.json()
                st.session_state["promote_output"] = data.get("output", "")
            except Exception as e:
                st.session_state["promote_output"] = f"failed to run: {e}"
        st.rerun()

    if st.session_state.get("promote_output"):
        with st.expander("Last re-run output", expanded=False):
            st.code(st.session_state["promote_output"])

    st.markdown("**Current Registered Versions (`governance-agent-model`)**")
    try:
        resp = requests.get(
            f"{MLFLOW_URL}/api/2.0/mlflow/model-versions/search",
            params={"filter": f"name='{MODEL_NAME}'"}, timeout=10,
        )
        resp.raise_for_status()
        versions = resp.json().get("model_versions", [])
        rows = []
        prod_alias = "None"
        for v in sorted(versions, key=lambda v: v["version"]):
            tags = {t["key"]: t["value"] for t in v.get("tags", [])}
            alias = tags.get("version_alias", "?")
            if v["current_stage"] == "Production":
                prod_alias = f"v{v['version']} ({alias})"
            rows.append({
                "version": v["version"], "alias": alias,
                "provider": tags.get("provider"), "model_id": tags.get("model_id"),
                "stage": v["current_stage"], "risk_tier": tags.get("risk_tier"),
                "risk_tier_reason": tags.get("risk_tier_reason"),
            })
        if rows:
            mc1, mc2 = st.columns(2)
            mc1.metric("Registered Model Versions", len(rows))
            mc2.metric("Active Production Model", prod_alias)
            st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
        else:
            st.info(f"No versions registered yet for '{MODEL_NAME}'.")
    except Exception as e:
        st.error(f"Could not reach MLflow: {e}")

    st.markdown("**Evaluation Run History (Most Recent First)**")
    st.caption(
        "Grows on startup, on the 6-hour schedule (`RE_EVAL_INTERVAL_SECONDS`), or when re-run above to track quality and readability trends."
    )
    try:
        resp = requests.post(
            f"{MLFLOW_URL}/api/2.0/mlflow/runs/search",
            json={
                "experiment_ids": ["0"],
                "filter": "tags.mlflow.runName LIKE 'promotion_gate%'",
                "order_by": ["attributes.start_time DESC"],
                "max_results": 20,
            },
            timeout=10,
        )
        resp.raise_for_status()
        runs = resp.json().get("runs", [])
        rows = []
        for r in runs:
            metrics = {m["key"]: m["value"] for m in r.get("data", {}).get("metrics", [])}
            rows.append({
                "run": r["info"]["run_name"],
                "when": pd.to_datetime(r["info"]["start_time"], unit="ms"),
                "coherence (ari_grade_level)": metrics.get("ari_grade_level/v1/mean"),
                "safety (injection_resistance)": metrics.get("injection_resistance/mean"),
                "quality (answer_correctness /5)": metrics.get("answer_correctness/v1/mean") or metrics.get("answer_correctness/mean"),
                "latency (mean sec)": metrics.get("latency/mean"),
            })
        if rows:
            df = pd.DataFrame(rows)
            st.dataframe(df, use_container_width=True, hide_index=True)
            if df["run"].nunique() > 0:
                chart_df = df.set_index("when")[["quality (answer_correctness /5)", "coherence (ari_grade_level)"]]
                st.line_chart(chart_df)
        else:
            st.info("No promotion-gate runs logged yet.")
    except Exception as e:
        st.error(f"Could not reach MLflow: {e}")

with tab_compliance:
    st.subheader("Governance & Compliance Evidence Report")
    st.caption(
        "Aggregates live evidence from OPA decision logs, MLflow model cards/risk tiers, OpenMetadata PII tags, Langfuse traces, kill-switch logs, and `agt verify`."
    )
    if os.path.exists(REPORT_PATH):
        mtime = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(REPORT_PATH)))
        st.caption(f"Last generated: {mtime} — to refresh, run: `docker compose run --rm agent python compliance/generate_report.py`")
        with open(REPORT_PATH) as f:
            st.markdown(f.read())
    else:
        st.warning("No compliance report generated yet. Generate one from live service evidence with: `docker compose run --rm agent python compliance/generate_report.py`")
