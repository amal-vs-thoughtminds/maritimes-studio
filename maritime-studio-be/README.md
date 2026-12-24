# Acqua Forge: Backend

FastAPI service behind the studio. It stores agents, versions, evaluations, runs and knowledge in PostgreSQL, calls **any model provider** through LiteLLM, and exports each agent as a self-contained Docker app.

## What it does

| Area | Highlights |
|---|---|
| **Model registry** | Providers (OpenAI, Google Gemini, Anthropic Claude, Azure OpenAI, Vertex AI, AWS Bedrock, Mistral, Groq, DeepSeek, xAI, OpenRouter, Ollama, any OpenAI-compatible endpoint) with encrypted credentials. Models auto-detect context window, limits, tool support and price. Any model id is accepted. |
| **Tool registry** | 15 built-in maritime tools, knowledge search, and custom HTTP tools (placeholders, auth, cURL import, live test). |
| **Guardrails** | Instruction policies, blocked terms, regex, and personal-data detection (email, phone, Luhn-checked cards, IBAN, IP). Block, mask or flag, on input and/or output. |
| **Agents** | Versions with publish and restore, a streaming playground, evaluations, run history with full traces, dashboard analytics. |
| **Export** | `GET /api/agents/{id}/export` returns a zip: FastAPI app, chat page, Dockerfile, compose file and the agent runtime. No keys inside. |
| **Operational register** | Ports, berths, 90 vessels, voyages, bookings, inspections, certificates, tariffs and bunker prices, stored in the same database. |
| **AcquaMinds agents** | Nova, Helm, Echo, Compass, Beacon, Tide and Gateway for the Port of Barcelona: 29 `acq_*` tools, their guardrails, five knowledge bases, test cases, versions and run history (`app/runtime/acquaminds.py`, `app/services/seed/acquaminds*.py`). |

## Run it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env          # optional
uvicorn app.main:app --reload
```

PostgreSQL only. Run `docker compose up -d db` in the parent folder, or set `DATABASE_URL=postgresql+psycopg://user:pass@host:5432/db`. Interactive API docs are at `/docs`.

Connect a model in the UI (Models page) or set any of `OPENAI_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `MISTRAL_API_KEY`, `GROQ_API_KEY`, `DEEPSEEK_API_KEY`, `XAI_API_KEY`, `OPENROUTER_API_KEY` (in the environment or in `.env`) and a provider is registered at startup, with the catalog models the key can use, and its connection is tested.

## Configuration

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | SQLAlchemy URL. PostgreSQL recommended. |
| `APP_SECRET` / `SECRET_FILE` | Key that encrypts provider keys and tool secrets at rest. Generated into `SECRET_FILE` when unset; mount a volume there to keep it. |
| `CORS_ORIGINS` | Comma-separated browser origins. |
| `SEED_REFERENCE_DATA` / `SEED_WORKSPACE` | Create the operational register and the starter agents on first start. Set to `false` for an empty workspace. |
| `ALLOW_PRIVATE_TOOL_HOSTS` | Let custom HTTP tools reach private addresses. Off by default. Cloud metadata addresses are always blocked. |

## Security notes

- Provider keys and tool secrets are encrypted with Fernet and never returned in full (only `••••` plus the last four characters). Exports contain no keys.
- Custom HTTP tools allow only `http(s)`, block loopback, link-local and metadata addresses, block private ranges unless enabled, refuse redirects and cap response size.
- Regex guardrails reject patterns with nested quantifiers.
- There is no user authentication in the studio itself. Put it behind your own gateway or VPN before exposing it.

## Data

The operational register is generated, not live: ports, vessels, voyages and berth bookings are produced from a fixed seed and rolled forward hourly so the picture always looks current. Connect real feeds (AIS, port community systems, weather) by replacing the data sources or adding HTTP tools. All model calls need a real provider key.

## Tests

```bash
pytest        # uses the studio_test database on the compose Postgres, or set TEST_DATABASE_URL
```

The API tests run a local OpenAI-compatible server, so streaming and tool calling are covered without any external key.

## Layout

```
app/
  routers/        registry, agents, knowledge, operations
  services/       providers, toolbox, runs, versions, evals, exporter, analytics, seed/
  runtime/        self-contained agent runtime, copied verbatim into every export
  export_template/  files for the exported agent app
  models/         SQLAlchemy tables
```
