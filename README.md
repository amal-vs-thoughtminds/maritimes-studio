# Maritime Agent Studio

Build, govern and ship AI agents for ports, vessels and voyages, on any model (OpenAI, Gemini, Claude, Mistral, Azure, Bedrock, Groq, Ollama or any OpenAI-compatible endpoint). Every agent exports as a Docker app.

- `maritime-studio-be/`: FastAPI and PostgreSQL backend ([README](maritime-studio-be/README.md))
- `maritime-studio-fe/`: Next.js interface ([README](maritime-studio-fe/README.md))

## Run everything

```bash
cp maritime-studio-be/.env.example maritime-studio-be/.env   # optional: add provider keys
docker compose up --build
```

Open http://localhost:3000. PostgreSQL is exposed on 127.0.0.1:5433.
