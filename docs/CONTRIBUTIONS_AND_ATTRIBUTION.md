# GovNexus — Contributions & Attribution

## 1. Project Purpose

**GovNexus — AI Governance & Risk Control Platform** demonstrates end-to-end runtime and lifecycle governance for tool-calling AI agents using open-source infrastructure (Keycloak, OPA, OpenMetadata, MLflow, Guardrails AI, Microsoft Agent Governance Toolkit, SPIFFE/SPIRE, PostgreSQL, and Langfuse).

---

## 2. Upstream Foundation & Attribution

This repository builds upon the **AI Governance Teaching Platform** baseline committed in this repository's Git history (`DATA GURU`, commits `6cd5471`, `49d61d9`, `87a08af`, and `INSTRUCTIONS.md`), which established the core 7-layer governance pipeline, 12-node LangGraph `StateGraph`, OPA Rego policies (`18` tests), Keycloak/SPIRE configurations, OpenMetadata ingestion script, MLflow model registry setup, PostgreSQL least-privilege initialization (`init_db.sh`), SHA-256 `audit_log` chaining, compliance reporter, and initial Streamlit dashboard.

---

## 3. GovNexus Refinements (`ManasSahu-001`)

Building on that foundation, the following engineering, infrastructure, UI, and documentation refinements were implemented and verified:

1. **Multi-Provider LLM & Gemini Integration (`agent/llm_client.py`, `model-governance/model_card.yaml`, `model-governance/promote_model.py`):**
   - Added Gemini OpenAI-compatible provider support (`gemini-3.5-flash-lite`) alongside Groq and OpenAI.
   - Replaced MLflow's OpenAI-only GenAI judge URI with a configurable cross-provider batched LLM-judge (`answer_correctness_metric`) and added per-candidate failure isolation + `RateLimitError` retry backoff (`timeout=30.0`).
2. **Docker Host Port Isolation & Container Connectivity (`docker-compose.yml`, `agent/main.py`, `dashboard/app.py`):**
   - Resolved host port collisions with coexisting services by mapping `app-db` to `5434:5432`, `agent` to `8002:8000`, and `opa` to `8182:8181`.
   - Added `GET /` and `POST /internal/promote-model` in `agent/main.py` and rewired the dashboard's promotion-gate trigger to call `agent:8000` over internal Docker DNS instead of spawning `promote_model.py` inside the minimal `dashboard` container.
   - Added Compose healthchecks for `app-db` and `agent` and explicit `MLFLOW_TRACKING_URI` for `dashboard`.
3. **Enterprise Rebranding & Dark-Navy Streamlit UI Refinement (`dashboard/app.py`, `dashboard/.streamlit/config.toml`):**
   - Rebranded visible UI text to **GovNexus — AI Governance & Risk Control Platform** (`Govern. Monitor. Trust.`), replaced teaching-oriented display labels with `Employee Demo Access` / `Admin Demo Access` while preserving underlying Keycloak auth flows.
   - Implemented dark navy/charcoal theme with teal/cyan accents, equal-height responsive 7-layer cards (`0px` overflow at desktop/tablet/mobile), live OPA kill-switch status badge, and `Evaluated Prompt` / `Request ID` + stale-prompt guard to eliminate Order ID result mismatches.
4. **Repository Audits & Technical Documentation Suite:**
   - Conducted read-only technical and localhost audits (`DOCKER_LOCALHOST_AUDIT.md`, `AI_GOVERNANCE_COMPLETE_TECHNICAL_AUDIT.md`, `PHASE_1_AUDIT_REPORT.md`, `PHASE_2_REBRANDING_REPORT.md`, `PHASE_3_UI_REPORT.md`).
   - Authored full documentation (`README.md`, `ARCHITECTURE.md`, `INSTRUCTIONS.md`, `DOCKER_GUIDE.md`, `DEMO.md`, `TROUBLESHOOTING.md`, `.env.example`, and `docs/screenshots/`).

---

## 4. Open-Source Dependencies & Infrastructure

GovNexus relies on open-source software and libraries including FastAPI, LangGraph, OpenAI Python SDK, Streamlit, SQLAlchemy, PostgreSQL, Open Policy Agent, Keycloak, SPIFFE/SPIRE, OpenMetadata, MySQL, Elasticsearch, MLflow, Guardrails AI, Microsoft Agent Governance Toolkit (`agent-governance-toolkit`, `agent-os-kernel`), and Langfuse. Refer to each upstream project's repository for its respective license terms.
