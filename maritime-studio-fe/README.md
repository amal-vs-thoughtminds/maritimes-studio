# Maritime Agent Studio: Frontend

Next.js 15 and Tailwind 4 interface for building, testing and exporting maritime AI agents. The palette and type follow thoughtminds.ai.

## Pages

| Page | What you do there |
|---|---|
| Dashboard | Setup checklist, usage and cost, activity, top tools, live fleet map |
| Fleet & ports | Zoomable world map, vessel and port detail, busiest ports |
| Agents | Create, duplicate, delete; builder with Configure, Capabilities, Versions, Evaluations and Export tabs, and a streaming Playground |
| Templates | Start from a ready-made maritime agent |
| Knowledge | Upload documents, search them, attach them to agents |
| **Models** | Add providers and models for **any** vendor: Gemini, Claude, OpenAI, Mistral, Azure, Bedrock, Groq, Ollama or any OpenAI-compatible endpoint. Test, set a default |
| **Tools** | Add a tool: parameter builder, request builder, cURL import, live test |
| **Guardrails** | Add a guardrail: instruction policy, blocked terms, pattern, personal data. Try it before saving |
| Runs | Every conversation turn with tool calls, guardrail actions, tokens, cost and latency |
| Data explorer | Browse the operational tables |
| Settings | Database connection, security and limits |

## Run it

```bash
npm install
cp .env.example .env.local   # point NEXT_PUBLIC_API_URL at the backend
npm run dev                  # http://localhost:3000
```

`npm run lint` type-checks, `npm run build` produces the standalone server used by the Dockerfile.

The whole stack, including PostgreSQL, starts with `docker compose up --build` from the parent folder.

## Notes

- All data comes from the backend API; nothing is stored in the browser.
- API keys typed into the Models page are sent once to the backend and are never displayed again.
- `src/lib/world-path.ts` is generated from Natural Earth 110m land data (public domain).
