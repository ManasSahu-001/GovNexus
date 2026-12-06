```text
 ██████╗   ██████╗  ██╗   ██╗ ███╗   ██╗ ███████╗ ██╗  ██╗ ██╗   ██╗ ███████╗
██╔════╝  ██╔═══██╗ ██║   ██║ ████╗  ██║ ██╔════╝ ╚██╗██╔╝ ██║   ██║ ██╔════╝
██║  ███╗ ██║   ██║ ██║   ██║ ██╔██╗ ██║ █████╗    ╚███╔╝  ██║   ██║ ███████╗
██║   ██║ ██║   ██║ ╚██╗ ██╔╝ ██║╚██╗██║ ██╔══╝    ██╔██╗  ██║   ██║ ╚════██║
╚██████╔╝ ╚██████╔╝  ╚████╔╝  ██║ ╚████║ ███████╗ ██╔╝ ██╗ ╚██████╔╝ ███████║
 ╚═════╝   ╚═════╝    ╚═══╝   ╚═╝  ╚═══╝ ╚══════╝ ╚═╝  ╚═╝  ╚═════╝  ╚══════╝

                  [ AI GOVERNANCE & RISK CONTROL PLATFORM ]
            [ LANGGRAPH + OPA + KEYCLOAK + OPENMETADATA + MLFLOW ]
```

# GovNexus — AI Governance & Risk Control Platform

**Govern. Monitor. Trust.**

> **Security & Scope Notice:** This project is intended for controlled local demonstration, architecture evaluation, and portfolio review. It is **not** certified or hardened for public internet deployment or production workloads (see [Known Limitations](#known-limitations) and [Security Warning](#security-warning)).

---

## Project Overview

**GovNexus** is a governed multi-agent AI platform that wraps every LLM interaction and database tool call inside a deterministic, inspectable control plane. Instead of relying solely on system prompts to keep agents safe, GovNexus enforces identity, policy, data protection, model-stage gating, runtime guardrails, tool authorization, and immutable-style audit logging **before** side effects can occur.

### Why AI Agents Need Governance
Enterprise agents that query customer records, issue refunds, or delete user accounts face failure modes that prompt instructions alone cannot contain:
- **Privilege escalation & role spoofing** in API payloads.
- **Sensitive PII leakage** from SQL results into external LLM context windows.
- **Unvetted or high-risk model versions** reaching live user requests.
- **Prompt-injection attacks** attempting to override system behavior or extract data.
- **Missing or tamperable audit logs** after an unauthorized or harmful tool call.

### Ordinary Chatbots vs. Governed Multi-Agent Systems

| Dimension | Ordinary AI Chatbot | GovNexus Governed Platform |
|---|---|---|
| **Identity & RBAC** | Unauthenticated or trusts client-supplied `role` | Verifies Keycloak RS256 JWT signatures and derives `role` strictly from signed `realm_access.roles` claims |
| **Control Flow** | Implicit prompt/agent loop | Explicit **7-layer / 12-node LangGraph `StateGraph`** with deterministic `Command(goto=...)` short-circuiting |
| **Emergency Stop** | Requires redeploy or code edit | Real-time **OPA Kill Switch** blocks traffic at Layer 2 (`policy`) before any data lookup or LLM call |
| **Data Protection** | Raw SQL rows sent straight to LLM | Queries OpenMetadata `PII.Sensitive` tags + OPA to mask tagged columns before `final_answer` synthesis |
| **Model Safety** | Static model string in config | MLflow registry stage gate (`Production` only) + OPA `risk_tier` role clearance |
| **Tool Execution** | Direct Python function calls | Dual check: OPA RBAC (`route:<agent>` + `<tool>`) + Microsoft AGT `StatelessKernel` screening |
| **Accountability** | Ephemeral stdout logs | Every OPA decision streams into a SHA-256 hash-chained PostgreSQL `audit_log`, paired with Langfuse traces |

---

## Key Features

- **Seven-Layer AI Governance Pipeline:** Enforces `identity`, `policy`, `data`, `model`, `agent_guardrails`, `tool_call`, and `logged` checks sequentially on every `POST /chat` call (`agent/graph.py`).
- **Twelve-Node LangGraph `StateGraph`:** Expresses every check, routing hop, tool call, guardrail, and trace finalization as an inspectable graph node using LangGraph `Command(update=..., goto=...)`.
- **FastAPI Orchestration & Bounded LLM Resilience:** Validates JWTs, enforces schema validation (`422`), handles bounded retries with `Retry-After` / `HTTP 429` or `HTTP 503` mapping on rate limits, timeouts, and malformed LLM outputs (`agent/main.py`, `agent/llm_client.py`).
- **Keycloak RS256 Identity Verification:** Validates Bearer tokens dynamically against Keycloak's JWKS keys (`agent/keycloak_auth.py`).
- **OPA Policy-as-Code Authorization:** Four Rego policy packages (`kill_switch`, `data_access`, `model_access`, `tool_access`) with runtime overrides via OPA's Data API (`agent/policy_admin.py`).
- **OpenMetadata PII Classification & Masking:** Tags `customers.email` as `PII.Sensitive` (`data-governance/ingest_and_tag_pii.py`) and redacts values via `mask_record()` prior to LLM answer generation.
- **MLflow Model Promotion Governance:** Evaluates champion/challenger candidates (`model-governance/promote_model.py`) on ARI readability, prompt-injection resistance, forced function calling, and cross-provider LLM-judge scoring before gating traffic to `Production`.
- **Agent Guardrails & Injection Protection:** Runs local Guardrails AI validators (`DetectInjection` on inputs, `DetectPiiLeak` on outputs) backed by a non-blocking resilient OTLP exporter (`agent/telemetry_resilience.py`).
- **Tool-Level Authorization:** Requires both OPA clearance (handoff route + tool name) and Microsoft Agent Governance Toolkit (`agent_os.StatelessKernel`) screening before executing SQL tools (`order_agent`, `billing_agent`, `admin_agent`).
- **PostgreSQL SHA-256 Hash-Chained Audit Logging:** Stores batched OPA decision logs with `prev_hash` and `entry_hash` integrity verification (`verify_chain()` in `agent/audit_log.py`), paired with least-privilege DB roles (`agent_app` vs. read-only `dashboard_viewer`).
- **Langfuse Observability:** Records every allowed, blocked, and errored `/chat` run to self-hosted Langfuse (`http://localhost:3000`).
- **Emergency Kill Switch:** Instant revocation and restoration of the agent's SPIFFE identity in OPA (`operations/kill_switch.py` and UI controls).
- **Streamlit Governance Dashboard:** Dark-navy 6-tab control plane (`dashboard/app.py`) for real-time execution inspection, unmasked DB comparison, hash-chain verification, live policy overrides, MLflow monitoring, and compliance evidence viewing.

---

## Technology Stack

| Category | Technologies Used |
|---|---|
| **Backend and Orchestration** | Python 3.11, FastAPI, Uvicorn, Pydantic, LangGraph (`StateGraph`), Requests |
| **AI and LLM** | OpenAI Python SDK (`1.57.4` OpenAI-compatible client), Google Gemini (`gemini-3.5-flash-lite`), Groq (`openai/gpt-oss-20b` evaluation judge; legacy `llama-3.1-8b-instant` challenger), Guardrails AI (`DetectInjection`, `DetectPiiLeak`), `textstat` |
| **Identity and Access Control** | Keycloak (`25.0`, OIDC / RS256 JWT), PyJWT, SPIFFE / SPIRE (`1.9.0`, `spiffe` Workload API) |
| **Policy Governance** | Open Policy Agent (`0.68.0`, Rego, OPA Data API, Decision Logs), Microsoft Agent Governance Toolkit (`agent-os-kernel`, `agt`) |
| **Data Governance** | OpenMetadata (`1.5.11`), MySQL (`8.0.34`), Elasticsearch (`8.11.4`), SQLAlchemy pre-LLM `mask_record()` |
| **Model Governance** | MLflow (`2.16.0`), SQLite artifact/tracking store, `mlflow.evaluate` custom metrics |
| **Observability** | Langfuse (`v2`), OpenTelemetry SDK (`ResilientOTLPSpanExporter` wrapper) |
| **Database** | PostgreSQL (`16-alpine` for `app-db`, `15-alpine` for `langfuse-db`), `psycopg2`, SQLAlchemy |
| **Infrastructure and Deployment** | Docker, Docker Compose (15-service multi-container stack) |
| **Frontend / Dashboard** | Streamlit (`1.40.2`), Pandas, custom dark-navy theme (`.streamlit/config.toml`) |

---

## System Architecture

<!-- INSERT PROVIDED GOVNEXUS MERMAID ARCHITECTURE DIAGRAM HERE -->

### End-to-End Request Flow
1. **User Request Flow:** Clients or the Streamlit control plane (`:8501`) send `POST /chat` requests with a Keycloak Bearer token to FastAPI (`:8002` -> container `:8000`).
2. **Identity Verification:** FastAPI validates the RS256 JWT signature against Keycloak (`:8080`), extracts `role` exclusively from `realm_access.roles`, and attaches the agent's startup-fetched SPIFFE ID (`spiffe://governance.demo/agent/demo-agent`).
3. **Policy Evaluation:** LangGraph queries OPA (`:8182` -> `:8181`) for live emergency kill-switch status (`governance/kill_switch`).
4. **Data Classification & Masking:** The agent queries OpenMetadata (`:8585`) for `customers` column tags and consults OPA (`governance/data_access`) to determine `mask_columns`.
5. **Model Validation:** The model gate inspects MLflow (`:5000`) to require `Production` stage and verifies caller `risk_tier` clearance with OPA (`governance/model_access`).
6. **Agent Guardrails:** Guardrails AI runs local prompt-injection checks (`DetectInjection`) before routing and PII email leak checks (`DetectPiiLeak`) after response synthesis.
7. **Tool Authorization:** Orchestrator routing (`route:<agent>`) and tool calls are authorized by OPA (`governance/tool_access`), screened by Microsoft AGT (`StatelessKernel`), executed against `app-db` (`agent_app` role), and masked via `mask_record()`.
8. **Audit Logging & Observability:** Langfuse (`:3000`) receives request traces and orchestrator/tool-selection spans, while OPA asynchronously pushes gzipped decision logs to `/internal/audit-log` for SHA-256 hash-chaining in PostgreSQL (`:5434`).

---

## Seven-Layer Governance Pipeline

Every `POST /chat` execution traverses `ALL_LAYER_NAMES` (`agent/graph.py`) in strict order:

1. **Identity (`identity`)** — Verifies Keycloak RS256 JWT and attaches the startup SPIFFE workload ID. Unauthenticated or invalid tokens fail with HTTP `401`/`403` prior to graph execution.
2. **Policy (`policy`)** — Queries OPA `governance/kill_switch`. If revoked, immediately short-circuits (`Command(goto="logged")`), skipping Layers 3–6.
3. **Data (`data`)** — Queries OpenMetadata for `customers` tags and OPA `governance/data_access` to record `mask_columns` (e.g., `["email"]`) in `ChatState`.
4. **Model (`model`)** — Confirms the target MLflow model version is in `Production` and its `risk_tier` is permitted by OPA `governance/model_access`. Failures short-circuit to `logged`.
5. **Agent Guardrails (`agent_guardrails`)** — Runs `DetectInjection` before routing (short-circuits to `logged` on match) and `DetectPiiLeak` after tool response synthesis (`[response withheld: ...]`).
6. **Tool Call (`tool_call`)** — Authorizes specialist handoff (`route:<agent>`) and selected SQL tool in OPA, screens execution in `agent_os.StatelessKernel`, runs SQL (`order_agent`, `billing_agent`, `admin_agent`), and redacts masked columns before `final_answer`.
7. **Logged (`logged`)** — Finalizes the Langfuse trace (`trace.update` with `layer_results` and `blocked_at`) even when an earlier layer short-circuits, while OPA streams decision logs into `audit_log`.

---

## LangGraph Workflow

`build_graph()` in `agent/graph.py` compiles a **12-node `StateGraph`** using `Command(update=..., goto=...)`:

- **Registered Nodes (exact names):**
  `identity` -> `policy` -> `data` -> `model` -> `guardrails_input` -> `routing` -> `tool_select` -> `tool_authz` -> `agt_execute` -> `final_answer` -> `guardrails_output` -> `logged` -> `END`

- **Conditional Routing & Execution Outcomes:**
  - **Approved execution:** Traverses all 12 nodes (or exits from `tool_select` -> `logged` on direct non-tool answers), logs `orchestrator-routing` and `<agent>-tool-selection` spans in Langfuse, and finalizes `logged`. *(Note: `final_answer` does not currently emit its own Langfuse `generation` span.)*
  - **Policy denial (kill switch):** `policy` transitions directly via `Command(goto="logged")` with Layers 3–6 recorded as `pass: None` (`SKIPPED`).
  - **Model-stage / risk rejection:** `model` transitions directly via `Command(goto="logged")` with `agent_guardrails` and `tool_call` marked `SKIPPED`.
  - **Guardrail rejection:** `guardrails_input` transitions directly via `Command(goto="logged")` with `tool_call` marked `SKIPPED`.
  - **Tool authorization denial:** `routing` (on `route:<agent>`) or `tool_authz` (on `<tool>`) or `agt_execute` (on `StatelessKernel` policy deny) short-circuits directly to `logged` before any database execution occurs.
  - **Error handling:** Provider `RateLimitError`, timeouts, and invalid/malformed JSON/empty responses raise typed `LLMCallError` exceptions caught in `agent/main.py`, updating Langfuse error metadata (`governance_completed: False`) and returning controlled `HTTP 429` (with `Retry-After`) or `HTTP 503` instead of `HTTP 500`.

---

## Dashboard Screenshots

Genuine captures from the running 6-tab Streamlit dashboard (`http://localhost:8501`):

### Tab 1 — Governance Execution Monitor (Approved Request & 7-Layer Checklist)
![Governance Execution Monitor](docs/screenshots/tab1_execution_monitor_desktop.png)

### Tab 1 — Emergency Kill Switch Engaged (`BLOCKED AT LAYER: policy`)
![Kill Switch Blocked](docs/screenshots/tab1_killswitch_blocked.png)

### Tab 2 — Live Database (`dashboard_viewer`, Read-Only Unmasked Reference)
![Live Database](docs/screenshots/tab2_live_database.png)

### Tab 3 — Audit Log (SHA-256 Hash-Chain Verification)
![Audit Log](docs/screenshots/tab3_audit_log.png)

### Tab 4 — Policy Authoring (Live OPA Overrides)
![Policy Authoring](docs/screenshots/tab4_policy.png)

### Tab 5 — Model Monitoring (MLflow Champion/Challenger Gate)
![Model Monitoring](docs/screenshots/tab5_model_monitoring.png)

### Tab 6 — Compliance Report
![Compliance Report](docs/screenshots/tab6_compliance_report.png)

*Verified responsive views (`0px` horizontal overflow): [Tablet View](docs/screenshots/tab1_tablet.png) | [Mobile View](docs/screenshots/tab1_mobile.png).*

---

## Security and Governance

GovNexus implements tangible runtime controls alongside intentionally local demonstration tradeoffs:

- **Enforced JWT Identity & Role Integrity:** `/chat` enforces RS256 JWKS validation via Keycloak and ignores any client-supplied `role` field.
- **Layered Tool Control:** Both OPA Rego RBAC (`route:<agent>` + `<tool>`) and AGT `StatelessKernel` must approve before database functions execute.
- **Database Privilege Separation & Audit Integrity:** `agent_app` holds constrained SQL privileges (`SELECT` on `customers`/`products`/`orders`, `UPDATE(status)` on `orders`, `DELETE` on `customers`, `SELECT/INSERT` on `audit_log`), whereas `dashboard_viewer` holds `SELECT`-only access. Each `audit_log` row chains `prev_hash` into SHA-256 `entry_hash`.
- **Non-Blocking Telemetry & Sanitized LLM Failures:** API keys (`AIzaSy...`, `gsk_...`) and OTLP URL credentials/queries are scrubbed from logs and HTTP error responses; failed LLM requests never produce fake `APPROVED` governance verdicts.

*(See [Known Limitations](#known-limitations) and [Security Warning](#security-warning) for unhardened prototype boundaries.)*

---

## Project Structure

```text
.
├── agent/                          # FastAPI service, 12-node LangGraph, auth, audit & resilience
│   ├── agents/                     # Orchestrator + order_agent, billing_agent, admin_agent
│   ├── audit_log.py                # SHA-256 hash-chained PostgreSQL audit ledger + verify_chain()
│   ├── db.py                       # SQLAlchemy engine & helpers
│   ├── governance_middleware.py    # SPIFFE, OPA, OpenMetadata, MLflow, Guardrails, AGT hooks
│   ├── graph.py                    # 12-node LangGraph StateGraph
│   ├── keycloak_auth.py            # RS256 JWKS verification + demo token helper
│   ├── llm_client.py               # Unified OpenAI-SDK client + bounded retries / 429-503 mapping
│   ├── main.py                     # FastAPI endpoints (/chat, /health, /internal/*)
│   ├── om_client.py                # OpenMetadata REST client
│   ├── policy_admin.py             # Live OPA tool_access_overrides client
│   ├── startup_automation.py       # Boot-time model promotion & OpenMetadata ingestion
│   └── telemetry_resilience.py     # ResilientOTLPSpanExporter wrapper for Guardrails telemetry
├── compliance/                     # Checklist YAML, compliance generator & Jinja2 template
├── dashboard/                      # Dark-navy 6-tab Streamlit UI & theme config
├── data-governance/                # Postgres schema/roles init_db.sh & OpenMetadata ingestion
├── demos/                          # CLI verification scripts (Scenarios A–F)
├── docs/
│   ├── screenshots/                # Genuine captures from running Streamlit dashboard
│   └── CONTRIBUTIONS_AND_ATTRIBUTION.md
├── identity/                       # Keycloak realm export & SPIRE server/agent bootstrap configs
├── model-governance/               # Model card, eval dataset, MLflow register/evaluate/promote
├── operations/                     # Emergency OPA kill-switch script
├── policy/                         # OPA config & 4 Rego policies + 18 unit tests
├── docker-compose.yml              # 15-service Docker Compose stack
├── .env.example                    # Safe environment variable template
├── .gitignore                      # Excludes .env, logs, backups, caches, local MLflow/SPIRE data
├── DOCUMENTATION_CONSOLIDATION_REPORT.md
├── README.md
└── SETUP_AND_DEMO.md
```

---

## Testing and Validation

Verified against the running 15-container Docker Compose stack:

- **OPA Policy Unit Tests:** `18/18` passing (`data_access_test.rego`: 3, `kill_switch_test.rego`: 4, `model_access_test.rego`: 5, `tool_access_test.rego`: 6).
- **PostgreSQL Audit Hash Chain:** `verify_chain()` verified intact across live runs (`430` chained entries in latest audit inspection), alongside `agent_app` vs. `dashboard_viewer` role privilege separation.
- **Governance Scenarios & Resilience:** Verified live Scenarios A–E, Custom (`Order 12`), Admin (`order 1`), Prompt Injection, Role Spoofing prevention, Kill Switch Revoke/Restore, bounded Gemini `429`/`503` error handling (`13/13` mocked + container resilience checks), and non-blocking OTLP failure cooldown (`~0.013s`).
- **Docker & UI Validation:** Confirmed all `15/15` Compose services (`13` running + `2` init `Exited (0)`), `9/9` host TCP ports (`8501`, `8002`, `8080`, `8182`, `5434`, `8585`, `5000`, `3000`, `8081`), `7/7` web interfaces in headless Edge CDP with `0` console errors, and `0` `stException` errors across all 6 dashboard tabs.

*Note: Automated unit/scenario validation verifies demo governance functionality—not formal third-party security certification or penetration-testing sign-off.*

---

## Known Limitations

1. **Unauthenticated Internal Endpoints:** `POST /internal/audit-log` and `POST /internal/promote-model` in `agent/main.py` do not require JWT or HMAC authentication.
2. **Streamlit Authentication Limitations:** `dashboard/app.py` provides an open `Access Profile` demo switcher (using accounts in `identity/keycloak/realm-export.json`) without a UI login barrier in front of Kill Switch or Policy Override controls.
3. **JWT Audience Verification Disabled:** `agent/keycloak_auth.py` sets `verify_aud=False`.
4. **OpenMetadata Fail-Open Behavior:** `get_columns_to_mask()` returns `[]` (no masking) if `openmetadata-server` is unreachable.
5. **Hardcoded Masking Requester Identity & Table:** `get_mask_columns()` hardcodes `requester_role="demo-agent"` and `table_name="customers"`, and `data_access.rego` has no `admin` exemption rule—so `email` masks for both Employee and Admin roles in chat responses (unmasked values remain visible in the read-only **Live Database** tab).
6. **OPA and AGT `search_orders` Policy Mismatch:** Base Rego (`tool_access.rego`) allows `search_orders` for `demo-agent`, whereas `_AGT_POLICIES` in `agent/governance_middleware.py` blocks `search_orders` for `demo-agent`.
7. **Direct-Answer Output Validation Issue:** In `agent/graph.py` (`tool_select_node`), if a specialist responds without calling a tool and `validate_output()` fails, `agent_guardrails` is marked failed without overwriting `answer`.
8. **SPIRE Long-Sleep SVID Renewal & Boot Caching:** `spire-agent` uses a single-use `join_token` and in-memory `KeyManager` (`1h` TTL), so prolonged host sleep (`>1h`) expires its SVID (`Exited (1)`) until `spire-setup` and `spire-agent` are rerun. Additionally, `agent` caches the `spiffe_id` string once at boot with no inter-service mTLS.
9. **Deprecated Groq Staging Model:** `v1_llama_staging` (`groq/llama-3.1-8b-instant`) fails evaluation with `404 model_not_found` and remains in `Staging` (empty evaluation metrics), while `v2_gemini_flash_production` serves `Production`.
10. **External OTLP DNS Limitation:** Third-party `guardrails-ai` hardcodes an unresolvable AWS API Gateway URL (`hty0gc1ok3.execute-api.us-east-1.amazonaws.com`). `agent/telemetry_resilience.py` keeps exports non-blocking via fast DNS preflight and exponential backoff (`5s -> 300s`), but external Hub span delivery cannot succeed without configuring an active `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`.
11. **Missing Final-Answer Span, Request Correlation & Override Tests:** `final_answer_node` emits no Langfuse `generation` span; `request_id` is generated after graph completion and is not shared with OPA `audit_log`; `tool_access_overrides` has `0` unit tests in `tool_access_test.rego`; `agt verify` reports `5/10` (`50%`) due to placeholder `agentmesh` on PyPI; `keycloak` and `om-elasticsearch` use ephemeral container storage.

---

## Security Warning

> **Important:** This project is currently intended for **controlled local demonstration and development only**. Do not expose the application to the public internet or use it for production workloads without addressing the documented security limitations (adding UI authentication, securing `/internal/*` endpoints, enabling JWT `verify_aud`, failing closed on PII metadata errors, adding TLS/mTLS, and rotating all default demo credentials).

---

## Attribution and Credits

GovNexus builds upon the upstream **AI Governance Teaching Platform** baseline (`DATA GURU`, initial commits `6cd5471`, `49d61d9`, `87a08af`) and relies on open-source projects including FastAPI, LangGraph, OpenAI Python SDK, Streamlit, PostgreSQL, SQLAlchemy, Open Policy Agent, Keycloak, SPIFFE/SPIRE, OpenMetadata, MySQL, Elasticsearch, MLflow, Guardrails AI, Microsoft Agent Governance Toolkit (`agent-os-kernel`, `agt`), and Langfuse.

For exact attribution between upstream baseline components and GovNexus enhancements (`ManasSahu-001`), see [CONTRIBUTIONS_AND_ATTRIBUTION.md](docs/CONTRIBUTIONS_AND_ATTRIBUTION.md).

---

## Next Step — Installation & Hands-On Demo

Ready to clone and run GovNexus locally? Follow the step-by-step instructions and 11 interactive governance scenarios:

➡️ **[Setup, Installation & Demo Guide](SETUP_AND_DEMO.md)**
