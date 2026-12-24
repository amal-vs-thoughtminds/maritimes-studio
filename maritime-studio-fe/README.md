# Acqua Forge: Frontend

Next.js 15 and Tailwind 4 interface for building, testing and exporting maritime AI agents. The palette and type follow thoughtminds.ai.

## Name and logo

**Acqua Forge**, with "Maritime agent studio" below it, and the ThoughtMinds mark on a white tile (`src/components/brand.tsx`, traced from the brand file; tab icon `src/app/icon.svg`). Every time the studio is opened or reloaded it plays a short opening (`src/components/intro.tsx`, styles at the end of `globals.css`): a ship's anchor draws itself and turns into the mark (its arms close into the ring, its shank and eye fold into the star, the channel opens), the name comes in, and the logo flies to the sidebar. Moving between pages does not replay it, and a click skips it. Skipped when the system asks for reduced motion, unless the address has `?intro`.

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
