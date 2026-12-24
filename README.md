# Acqua Forge

**Maritime agent studio** by ThoughtMinds. Build, govern and ship AI agents for ports, vessels and voyages, on any model (OpenAI, Gemini, Claude, Mistral, Azure, Bedrock, Groq, Ollama or any OpenAI-compatible endpoint). Every agent exports as a Docker app.

- `maritime-studio-be/`: FastAPI and PostgreSQL backend ([README](maritime-studio-be/README.md))
- `maritime-studio-fe/`: Next.js interface ([README](maritime-studio-fe/README.md))

## Run everything

```bash
cp maritime-studio-be/.env.example maritime-studio-be/.env   # optional: add provider keys
docker compose up --build
```

Open http://localhost:3000. PostgreSQL is exposed on 127.0.0.1:5433.

## The AcquaMinds agents

The workspace has the seven AcquaMinds agents of the Port of Barcelona: Nova (berth planner), Helm (crew dispatcher), Echo (ship communications), Compass (traffic control), Beacon (safety officer), Tide (services desk) and Gateway (gate and trucks). Each has its instructions, `acq_*` tools, guardrails, knowledge, test cases and versions, and is also a template. Their tools read the studio's model of the port (`maritime-studio-be/app/runtime/acquaminds.py`).

## Run without Docker

- Database: `docker compose up -d db`.
- Backend: in `maritime-studio-be`, create `.venv`, install `requirements-dev.txt`, then `uvicorn app.main:app --port 8100` (any free port; 8000 is often taken). Provider keys in `.env` are read at startup.
- Frontend: in `maritime-studio-fe`, `.env.local` with `NEXT_PUBLIC_API_URL=http://localhost:8100`, then `npm install` and `npm run dev`.
