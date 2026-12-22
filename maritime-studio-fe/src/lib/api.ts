export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

// ----------------------------------------------------------------------------- types
export type Field = { key: string; label: string; secret: boolean; required: boolean; placeholder: string; help: string; default: string; multiline: boolean };
export type CatalogEntry = {
  type: string; label: string; tagline: string; docs_url: string; fields: Field[]; test_model: string;
  models: { id: string; name: string }[]; model_hint: string; from_env: boolean;
};
export type Provider = {
  id: string; name: string; type: string; label: string; credentials: Record<string, string>; status: string;
  last_error: string | null; last_tested_at: string | null; created_at: string; model_count: number;
};
export type Model = {
  id: string; provider_id: string; provider_name: string; provider_type: string; provider_label: string; provider_status: string;
  model_id: string; litellm_model: string; name: string; description: string; context_window: number | null; max_output_tokens: number | null;
  supports_tools: boolean; cost_in: number | null; cost_out: number | null; enabled: boolean; is_default: boolean; agents_using: number;
};
export type ModelDetect = { found: boolean; litellm_model: string; context_window?: number | null; max_output_tokens?: number | null; supports_tools?: boolean; cost_in?: number | null; cost_out?: number | null };
export type TestResult = { ok: boolean; message: string; code: string; detail: string; latency_ms: number | null };

export type Param = { type: string; description?: string; enum?: string[] };
export type Schema = { type: "object"; properties: Record<string, Param>; required: string[] };
export type HttpConfig = {
  method: string; url: string; query?: Record<string, unknown>; headers?: Record<string, unknown>; body_mode?: string; body?: unknown;
  auth?: { type: string; token?: string; token_env?: string; header?: string; username?: string; password?: string };
  timeout_s?: number; response_path?: string; max_chars?: number;
};
export type Tool = {
  id: string; key: string; name: string; kind: "builtin" | "http" | "knowledge"; category: string; description: string;
  parameters: Schema; config: Record<string, unknown>; enabled: boolean; agents_using: number; created_at: string;
};
export type GuardrailBody = { key: string; name: string; description: string; type: string; stages: string[]; action: string; config: Record<string, unknown>; enabled: boolean };
export type Guardrail = GuardrailBody & { id: string; builtin: boolean; agents_using: number };
export type GuardrailTry = { kind: string; applied?: boolean; policy?: string; message?: string; stage?: string; blocked?: boolean; triggered?: boolean; matches?: number; output?: string; events?: { name?: string; matches: number }[] };

export type Agent = {
  id: string; name: string; description: string; category: string; icon: string; instructions: string; model_id: string | null; model_name: string | null;
  uses_default_model: boolean; provider_label: string | null; temperature: number; max_tokens: number | null; tools: string[]; guardrails: string[];
  knowledge_ids: string[]; starters: string[]; status: "draft" | "published"; published_version: number | null; has_unpublished_changes: boolean;
  created_at: string; updated_at: string;
};
export type AgentInput = Partial<Pick<Agent, "name" | "description" | "category" | "icon" | "instructions" | "model_id" | "temperature" | "max_tokens" | "tools" | "guardrails" | "knowledge_ids" | "starters">> & { clear_model?: boolean };
export type Template = { id: string; name: string; category: string; icon: string; description: string; tools: string[]; guardrails: string[]; knowledge: string[]; starters: string[]; evals: number };
export type Version = { id: string; version: number; note: string; created_at: string; live: boolean; changed: string[]; snapshot: Record<string, unknown> };
export type KB = { id: string; name: string; description: string; documents: number; passages: number; agents_using: number; created_at: string };
export type KDoc = { id: string; title: string; chars?: number; passages?: number; created_at: string; [k: string]: unknown };
export type EvalCase = { id: string; agent_id: string; name: string; prompt: string; expect: Record<string, unknown>; created_at: string };
export type EvalRun = { id: string; agent_id: string; status: string; model_label: string; total: number; passed: number; duration_ms: number; results: { name: string; passed: boolean; checks?: { label: string; passed: boolean; detail?: string }[]; output?: string; error?: string }[] };
export type TraceStep = { type: string; id?: string; name?: string; args?: Record<string, unknown>; result?: unknown; round?: number; ok?: boolean; [k: string]: unknown };
export type Run = {
  id: string; agent_id: string; agent_name: string; source: string; status: string; model_label: string; provider_type: string; input: string; output: string;
  latency_ms: number; input_tokens: number; output_tokens: number; cost_usd: number; tool_count: number; guardrail_count: number; error: { code: string; message: string } | null; created_at: string;
};
export type RunDetail = Run & { trace: TraceStep[]; session_id: string | null };
export type ExportPreview = {
  filename: string; folder: string; agent: string; version: number | null; model: string; provider: string; size_bytes: number;
  files: { path: string; bytes: number; kind: string }[]; env: { name: string; purpose: string; required: boolean }[];
  includes: { maritime_data: boolean; knowledge_passages: number; http_tools: number; guardrails: number }; notes: string[]; run: string[];
};
export type Dashboard = {
  totals: Record<"agents" | "published" | "tools" | "models" | "providers" | "guardrails" | "knowledge_bases", number>; window_days: number;
  runs: { total: number; success_rate: number; avg_latency_ms: number; p95_latency_ms: number; tokens: number; cost_usd: number; tool_calls: number; guardrail_interventions: number; last_24h: number };
  per_day: { date: string; runs: number; errors: number; cost_usd: number }[]; top_tools: { name: string; calls: number }[]; top_guardrails: { name: string; hits: number }[];
  agents: { agent_id: string; name: string; runs: number; error_rate: number; cost_usd: number; avg_latency_ms: number }[];
  models: { model: string; runs: number; tokens: number; cost_usd: number }[];
  setup: { key: string; label: string; done: boolean; href: string; hint: string }[]; default_model: string | null;
};
export type System = {
  database: { engine: string; version: string; database: string; host: string; tables: number; connected: boolean };
  operations_data: Record<string, number>; security: { secrets_encrypted: boolean; private_tool_hosts: boolean; cors_origins: string[] };
  limits: { max_tool_rounds: number; llm_timeout_s: number }; providers_supported: number;
};
export type Vessel = {
  imo: string; name: string; type: string; flag: string; loa_m: number; draft_m: number; dwt: number; origin: string; origin_unlocode: string; destination: string;
  destination_unlocode: string; eta: string; departed: string; cargo: string; voyage_id: number; status: string; lat: number; lon: number; heading: number;
  speed_kn: number; progress_pct: number; remaining_nm: number; total_nm: number;
};
export type PortPin = { unlocode: string; name: string; country: string; lat: number; lon: number; berths: number; occupied: number; at_anchor: number; arrivals_24h: number };
export type Fleet = { as_of: string; vessels: Vessel[]; ports: PortPin[] };
export type DataTable = { name: string; rows: number; columns: string[] };
export type DataPage = { table: string; columns: string[]; total: number; rows: Record<string, unknown>[] };

export type ChatEvent =
  | { type: "start"; run_id?: string; session_id?: string; agent?: string }
  | { type: "token"; text: string }
  | { type: "replace"; text: string }
  | { type: "tool_call"; id: string; name: string; args: Record<string, unknown> }
  | { type: "tool_result"; id: string; name: string; result: unknown; ok?: boolean }
  | { type: "guardrail"; name: string; stage: string; action: string; matches?: number; message?: string }
  | { type: "usage"; round?: number; prompt_tokens: number; completion_tokens: number; cost_usd?: number | null }
  | { type: "final"; text: string; blocked?: boolean; model?: string; latency_ms?: number; usage?: { prompt_tokens: number; completion_tokens: number; total_tokens: number; cost_usd: number | null } }
  | { type: "error"; code: string; message: string };

// ----------------------------------------------------------------------------- transport
export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function fail(res: Response): Promise<never> {
  const body = await res.json().catch(() => null);
  const d = body?.detail;
  throw new ApiError(res.status, typeof d === "string" ? d : Array.isArray(d) ? d.map((x: { msg: string }) => x.msg).join("; ") : res.statusText);
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API}${path}`, { ...init, headers: { "Content-Type": "application/json", ...init?.headers } });
  } catch {
    throw new ApiError(0, `Cannot reach the studio API at ${API}. Check that the backend is running.`);
  }
  if (!res.ok) return fail(res);
  return res.status === 204 ? (undefined as T) : res.json();
}
const j = (b: unknown) => JSON.stringify(b);
const post = <T>(p: string, b?: unknown) => req<T>(p, { method: "POST", body: b === undefined ? undefined : j(b) });
const put = <T>(p: string, b: unknown) => req<T>(p, { method: "PUT", body: j(b) });
const del = (p: string) => req<void>(p, { method: "DELETE" });

/** Stream a chat turn (server-sent events). Calls `onEvent` for every event; resolves when the stream ends. */
export async function streamChat(agentId: string, message: string, sessionId: string | undefined, onEvent: (e: ChatEvent) => void, signal?: AbortSignal) {
  let res: Response;
  try {
    res = await fetch(`${API}/api/agents/${agentId}/chat`, { method: "POST", headers: { "Content-Type": "application/json" }, body: j({ message, session_id: sessionId }), signal });
  } catch (e) {
    if ((e as Error).name === "AbortError") return;
    throw new ApiError(0, `Cannot reach the studio API at ${API}.`);
  }
  if (!res.ok || !res.body) return fail(res);
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i: number;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const frame = buf.slice(0, i);
        buf = buf.slice(i + 2);
        const line = frame.split("\n").find((l) => l.startsWith("data: "));
        if (line) { try { onEvent(JSON.parse(line.slice(6))); } catch { /* ignore a malformed frame */ } }
      }
    }
  } catch (e) {
    if ((e as Error).name !== "AbortError") throw e;
  }
}

const qs = (o: Record<string, string | number | undefined | null>) => {
  const p = new URLSearchParams();
  Object.entries(o).forEach(([k, v]) => v != null && v !== "" && p.set(k, String(v)));
  const s = p.toString();
  return s ? `?${s}` : "";
};

export const api = {
  // workspace
  dashboard: () => req<Dashboard>("/api/dashboard"),
  system: () => req<System>("/api/system"),
  fleet: () => req<Fleet>("/api/fleet"),
  dataTables: () => req<DataTable[]>("/api/data/tables"),
  dataRows: (t: string, o: { limit?: number; offset?: number; q?: string }) => req<DataPage>(`/api/data/${t}${qs(o)}`),
  // providers & models
  catalog: () => req<CatalogEntry[]>("/api/providers/catalog"),
  providers: () => req<Provider[]>("/api/providers"),
  createProvider: (b: { name: string; type: string; credentials: Record<string, string>; models: string[] }) => post<Provider>("/api/providers", b),
  updateProvider: (id: string, b: { name?: string; credentials?: Record<string, string> }) => put<Provider>(`/api/providers/${id}`, b),
  deleteProvider: (id: string) => del(`/api/providers/${id}`),
  testProvider: (id: string) => post<TestResult>(`/api/providers/${id}/test`),
  models: () => req<Model[]>("/api/models"),
  detectModel: (provider_id: string, model_id: string) => post<ModelDetect>("/api/models/detect", { provider_id, model_id }),
  createModel: (b: Partial<Model> & { provider_id: string; model_id: string }) => post<Model>("/api/models", b),
  updateModel: (id: string, b: Partial<Model>) => put<Model>(`/api/models/${id}`, b),
  setDefaultModel: (id: string) => post<Model>(`/api/models/${id}/default`),
  deleteModel: (id: string) => del(`/api/models/${id}`),
  testModel: (id: string) => post<TestResult>(`/api/models/${id}/test`, {}),
  // tools
  tools: () => req<Tool[]>("/api/tools"),
  createTool: (b: { key: string; name: string; category?: string; description: string; parameters: Schema; config: Record<string, unknown> }) => post<Tool>("/api/tools", b),
  updateTool: (id: string, b: Partial<Pick<Tool, "name" | "category" | "description" | "parameters" | "config" | "enabled">>) => put<Tool>(`/api/tools/${id}`, b),
  deleteTool: (id: string) => del(`/api/tools/${id}`),
  testTool: (id: string, args: Record<string, unknown>) => post<{ ok: boolean; result: unknown; latency_ms: number }>(`/api/tools/${id}/test`, { args }),
  testDraftTool: (args: Record<string, unknown>, config: Record<string, unknown>, parameters: Schema) =>
    post<{ ok: boolean; result: unknown; latency_ms: number }>("/api/tools/test-draft", { args, config, parameters }),
  importCurl: (command: string) => post<{ config: HttpConfig; placeholders: string[] }>("/api/tools/import-curl", { command }),
  // guardrails
  guardrails: () => req<Guardrail[]>("/api/guardrails"),
  createGuardrail: (b: GuardrailBody) => post<Guardrail>("/api/guardrails", b),
  updateGuardrail: (id: string, b: Partial<GuardrailBody>) => put<Guardrail>(`/api/guardrails/${id}`, b),
  deleteGuardrail: (id: string) => del(`/api/guardrails/${id}`),
  tryGuardrail: (text: string, stage: string, guardrail: GuardrailBody) => post<GuardrailTry>("/api/guardrails/try", { text, stage, guardrail }),
  tryGuardrailSaved: (id: string, text: string, stage: string) => post<GuardrailTry>(`/api/guardrails/${id}/try`, { text, stage }),
  // agents
  templates: () => req<Template[]>("/api/templates"),
  fromTemplate: (template_id: string, name?: string) => post<Agent>("/api/agents/from-template", { template_id, name }),
  agents: () => req<Agent[]>("/api/agents"),
  agent: (id: string) => req<Agent>(`/api/agents/${id}`),
  createAgent: (b: AgentInput & { name: string }) => post<Agent>("/api/agents", b),
  updateAgent: (id: string, b: AgentInput) => put<Agent>(`/api/agents/${id}`, b),
  deleteAgent: (id: string) => del(`/api/agents/${id}`),
  duplicateAgent: (id: string) => post<Agent>(`/api/agents/${id}/duplicate`),
  versions: (id: string) => req<Version[]>(`/api/agents/${id}/versions`),
  publish: (id: string, note: string) => post<Version>(`/api/agents/${id}/publish`, { note }),
  restore: (id: string, v: number) => post<Agent>(`/api/agents/${id}/versions/${v}/restore`),
  evalCases: (id: string) => req<EvalCase[]>(`/api/agents/${id}/evals/cases`),
  addEvalCase: (id: string, b: { name: string; prompt: string; expect: Record<string, unknown> }) => post<EvalCase>(`/api/agents/${id}/evals/cases`, b),
  deleteEvalCase: (cid: string) => del(`/api/evals/cases/${cid}`),
  runEvals: (id: string) => post<EvalRun>(`/api/agents/${id}/evals/run`),
  evalRuns: (id: string) => req<EvalRun[]>(`/api/agents/${id}/evals/runs`),
  evalRun: (rid: string) => req<EvalRun>(`/api/evals/runs/${rid}`),
  exportPreview: (id: string) => req<ExportPreview>(`/api/agents/${id}/export/preview`),
  exportUrl: (id: string) => `${API}/api/agents/${id}/export`,
  // runs
  runs: (o: { agent_id?: string; status?: string; q?: string; limit?: number; offset?: number }) => req<{ total: number; items: Run[] }>(`/api/runs${qs(o)}`),
  run: (id: string) => req<RunDetail>(`/api/runs/${id}`),
  // knowledge
  kbs: () => req<KB[]>("/api/knowledge"),
  createKb: (b: { name: string; description: string }) => post<KB>("/api/knowledge", b),
  deleteKb: (id: string) => del(`/api/knowledge/${id}`),
  kbDocs: (id: string) => req<KDoc[]>(`/api/knowledge/${id}/documents`),
  addDoc: (id: string, b: { title: string; content: string }) => post<KDoc>(`/api/knowledge/${id}/documents`, b),
  uploadDoc: async (id: string, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    const res = await fetch(`${API}/api/knowledge/${id}/upload`, { method: "POST", body: fd });
    if (!res.ok) return fail(res);
    return (await res.json()) as KDoc;
  },
  deleteDoc: (doc: string) => del(`/api/knowledge/documents/${doc}`),
  searchKb: (id: string, query: string) => post<{ query: string; passages: Record<string, unknown>[] }>(`/api/knowledge/${id}/search`, { query }),
};
