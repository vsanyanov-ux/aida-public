# AIDA — AI Dynamic Administrator

> **Autonomous Multi-Tenant AI Platform for Customer Service, Scheduling & Sales**  
> Built with **FastAPI**, **SQLite (WAL)**, **Two-Tier LLM Routing**, **152-FZ PII Guard**, and **Recursive Self-Improvement (RSI) Eval Suite**.

---

## Architecture Overview

AIDA is a production-grade omnichannel AI administrator platform designed to handle customer inquiries 24/7 across **WhatsApp**, **Telegram**, and **MAX Messenger**, manage booking slots, process product orders, and run automated client reactivation loops.

```mermaid
flowchart LR
    U[WhatsApp / Telegram / MAX] --> API[FastAPI Webhooks & REST API]
    API --> PII[PIIGuard Masking - 152-FZ]
    PII --> DE[Dialog Engine & Tool Contracts]
    DE --> LLM[Two-Tier LLM Router + ADK Reflexion]
    DE --> DB[(Isolated Tenant SQLite WAL)]
    DE --> EXT[CRM / Slots / Vision / STT]
    EXT --> CB[Circuit Breaker]
    DE --> EVAL[Red Team & Golden Eval Gate]
```

---

## Key Engineering Highlights

### 1. Security & Compliance (`core/pii_guard.py`)
- **Reversible PII Masking:** Automatically masks personal data (names, phone numbers, addresses, sensitive terms) before sending prompts to external LLM APIs and restores them in responses.
- **No Cloud Trace Leaks:** Local-first observability (`PHOENIX_ALLOW_CLOUD=false` by default).

### 2. Resilience & Concurrency (`core/circuit_breaker.py`, `core/db/`, `core/doctor.py`)
- **SQLite WAL Concurrency:** Configured with `PRAGMA journal_mode=WAL` and `busy_timeout=30000`, keeping transactions strictly outside async network/LLM I/O.
- **Circuit Breakers:** Prevents cascading failures when external messaging bridges or LLM providers experience downtime.
- **System Doctor (`core/doctor.py`):** Pre-deploy and runtime integrity checker validating SQLite databases (`PRAGMA integrity_check`), WAL status, and external service health.

### 3. Multi-Tenant Isolation (`core/tenant.py`, `core/db/repositories/`)
- Strict tenant isolation (`BusinessTenant`) separating databases, knowledge bases, regulations, and channel sessions per organization.
- Collision-safe client resolution prioritizing `sender_phone` / `chat_id`.

### 4. LLM Routing, Reflexion & Quality Flywheel (`core/llm_router.py`, `core/adk_reflexion.py`, `evals/`)
- **Two-Tier LLM Router:** Primary fast model with automatic fallback routing.
- **Runtime Reflexion (`CognitiveCritic`):** Evaluates agent responses against safety-first and business constraints before delivery.
- **Adversarial Red Team (`evals/red_team_adversarial.py`):** Automated stress suite testing prompt injections, role-break attempts, date gaslighting, and 25-thread SQLite concurrency.

### 5. Automated Engineering & Code Review Workflow
- **Verification Loop (`scripts/verify.py`):** Runs `ruff` → `core.doctor` → `pytest` as a single quality gate.
- **AI Code Review (`.coderabbit.yaml` + `AGENTS.md`):** Automated PR reviews enforcing tenant isolation, async FastAPI safety, SQLite WAL discipline, and PII Guard rules.

---

## Repository Structure

```text
├── api/                 # FastAPI REST endpoints & channel webhooks (CRM, auth, WhatsApp, Telegram, MAX, RSI)
├── core/                # Platform core: PII Guard, LLM Router, Circuit Breaker, System Doctor, DB repositories
├── services/            # Business logic: Dialog Engine, Slots, Orders, Campaigns, Vision, STT
├── positions/           # Role definitions & agent instructions (receptionist, care_manager, secretary, protocolist)
├── evals/               # Quality flywheel, Golden datasets, Adversarial Red Team suite
├── tests/               # Unit & integration test suite (pytest + pytest-asyncio)
├── templates/ & static/ # Modular Jinja2 CRM UI & frontend scripts
├── scripts/             # Verification gate (verify.py), Zen architecture auditor, tenant & DB utilities
├── AGENTS.md            # Engineering rules & runbook for AI coding agents
└── .coderabbit.yaml     # CodeRabbit PR review configuration
```

---

## Quickstart

```bash
# 1. Create virtual environment & install dependencies
python -m venv .venv
source .venv/bin/activate  # On Windows: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. Configure environment
cp .env.example .env

# 3. Run verification gate (Ruff + System Doctor + Pytest)
python scripts/verify.py

# 4. Start local development server
uvicorn main:app --reload --port 8000
```
