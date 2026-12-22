<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Maritime agent</title>
<style>
  :root { --ink:#030b2b; --navy:#081757; --blue:#0b57d0; --sky:#4c8df6; --soft:#9cc0fb; --lime:#e3ff67; --mist:#f2f6fd; --text:#1a1d2e; --muted:#4b494b; }
  * { box-sizing: border-box; }
  body { margin: 0; height: 100vh; display: flex; flex-direction: column; font: 15px/1.55 Inter, system-ui, -apple-system, "Segoe UI", sans-serif; background: var(--mist); color: var(--text); }
  header { background: linear-gradient(135deg, var(--ink), var(--navy)); color: #fff; padding: 14px 24px; display: flex; align-items: center; gap: 14px; }
  header .mark { width: 38px; height: 38px; border-radius: 10px; background: var(--lime); color: var(--ink); display: grid; place-items: center; font-weight: 800; }
  header h1 { margin: 0; font-size: 17px; letter-spacing: .1px; }
  header p { margin: 0; font-size: 12.5px; color: #a9b6dc; }
  header .model { margin-left: auto; font-size: 12px; border: 1px solid rgba(255,255,255,.22); border-radius: 999px; padding: 4px 12px; color: #d6defa; white-space: nowrap; }
  main { flex: 1; overflow-y: auto; padding: 24px 16px; }
  .wrap { max-width: 820px; margin: 0 auto; display: flex; flex-direction: column; gap: 14px; }
  .bubble { padding: 12px 16px; border-radius: 16px; max-width: 88%; white-space: pre-wrap; word-wrap: break-word; box-shadow: 0 1px 2px rgba(3,11,43,.06); }
  .user { align-self: flex-end; background: var(--blue); color: #fff; border-bottom-right-radius: 4px; }
  .bot { align-self: flex-start; background: #fff; border: 1px solid #dbe5f8; border-bottom-left-radius: 4px; }
  .chips { display: flex; flex-wrap: wrap; gap: 6px; margin: 0 0 8px; }
  .chip { font-size: 12px; background: var(--mist); border: 1px solid #cfdcf6; color: var(--navy); border-radius: 999px; padding: 2px 10px; cursor: pointer; }
  .chip.warn { background: #fff7d6; border-color: #ecd77a; }
  .chip.bad { background: #ffe9e9; border-color: #f0b4b4; }
  pre.detail { margin: 6px 0 0; padding: 10px; background: var(--ink); color: #cfe0ff; border-radius: 10px; font-size: 12px; overflow: auto; max-height: 260px; display: none; }
  .starters { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 10px; }
  .starters button { text-align: left; background: #fff; border: 1px solid #dbe5f8; border-radius: 14px; padding: 12px 14px; font: inherit; color: var(--text); cursor: pointer; }
  .starters button:hover { border-color: var(--sky); box-shadow: 0 4px 16px rgba(11,87,208,.12); }
  .hello h2 { margin: 0 0 4px; font-size: 22px; color: var(--navy); }
  .hello p { margin: 0 0 16px; color: var(--muted); }
  .err { background: #ffe9e9; border: 1px solid #f0b4b4; color: #7a1d1d; }
  footer { background: #fff; border-top: 1px solid #dbe5f8; padding: 12px 16px; }
  form { max-width: 820px; margin: 0 auto; display: flex; gap: 10px; }
  textarea { flex: 1; resize: none; border: 1px solid #c6d4f1; border-radius: 12px; padding: 11px 14px; font: inherit; min-height: 46px; max-height: 140px; outline: none; }
  textarea:focus { border-color: var(--sky); box-shadow: 0 0 0 3px rgba(76,141,246,.18); }
  button.send { background: var(--blue); color: #fff; border: 0; border-radius: 12px; padding: 0 22px; font-weight: 600; cursor: pointer; }
  button.send:disabled { opacity: .5; cursor: default; }
  .token { display: none; max-width: 820px; margin: 0 auto 8px; gap: 8px; }
  .token input { flex: 1; border: 1px solid #c6d4f1; border-radius: 10px; padding: 8px 12px; font: inherit; }
</style>
</head>
<body>
<header>
  <div class="mark">⚓</div>
  <div><h1 id="name">Maritime agent</h1><p id="desc"></p></div>
  <div class="model" id="model"></div>
</header>
<main id="scroll"><div class="wrap" id="log"></div></main>
<footer>
  <div class="token" id="tokenBar"><input id="token" type="password" placeholder="Access token"><button class="send" id="saveToken" type="button">Use token</button></div>
  <form id="form"><textarea id="input" rows="1" placeholder="Ask the agent…" autofocus></textarea><button class="send" id="send" type="submit">Send</button></form>
</footer>
<script>
const $ = (id) => document.getElementById(id);
const log = $("log"), input = $("input"), sendBtn = $("send");
const history = [];
let busy = false;

const headers = () => {
  const h = { "Content-Type": "application/json" };
  const t = sessionStorage.getItem("agent_token");
  if (t) h["Authorization"] = "Bearer " + t;
  return h;
};
const scrollDown = () => { $("scroll").scrollTop = $("scroll").scrollHeight; };
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };

function chip(parent, label, cls) {
  const c = el("span", "chip " + (cls || ""), label);
  parent.appendChild(c);
  return c;
}

async function loadAgent() {
  const r = await fetch("/agent", { headers: headers() });
  if (r.status === 401) { $("tokenBar").style.display = "flex"; return null; }
  $("tokenBar").style.display = "none";
  const a = await r.json();
  document.title = a.name;
  $("name").textContent = a.name;
  $("desc").textContent = a.description || "";
  $("model").textContent = a.model;
  log.innerHTML = "";
  const hello = el("div", "hello");
  hello.append(el("h2", "", "How can I help?"), el("p", "", (a.tools || []).length ? "I can use " + a.tools.map((t) => t.label).join(", ") + "." : "Ask me anything within my brief."));
  if ((a.starters || []).length) {
    const box = el("div", "starters");
    a.starters.forEach((s) => { const b = el("button", "", s); b.type = "button"; b.onclick = () => send(s); box.appendChild(b); });
    hello.appendChild(box);
  }
  log.appendChild(hello);
  return a;
}

async function send(text) {
  text = (text || "").trim();
  if (!text || busy) return;
  busy = true; sendBtn.disabled = true; input.value = "";
  const hello = log.querySelector(".hello"); if (hello) hello.remove();
  log.appendChild(el("div", "bubble user", text));
  const bot = el("div", "bubble bot");
  const chips = el("div", "chips"); bot.appendChild(chips);
  const body = el("span"); bot.appendChild(body);
  log.appendChild(bot); scrollDown();
  const calls = {};
  let answer = "";
  try {
    const res = await fetch("/chat", { method: "POST", headers: headers(), body: JSON.stringify({ message: text, history: history.slice(-20), stream: true }) });
    if (!res.ok) {
      const j = await res.json().catch(() => ({}));
      if (res.status === 401) $("tokenBar").style.display = "flex";
      throw new Error(j.detail || "The request failed (" + res.status + ").");
    }
    const reader = res.body.getReader(), dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const line = buf.slice(0, i).trim(); buf = buf.slice(i + 2);
        if (!line.startsWith("data:")) continue;
        const ev = JSON.parse(line.slice(5));
        if (ev.type === "token") { answer += ev.text; body.textContent = answer; }
        else if (ev.type === "replace") { answer = ev.text; body.textContent = answer; }
        else if (ev.type === "tool_call") {
          const c = chip(chips, "⚙ " + ev.name + "…");
          const d = el("pre", "detail"); d.textContent = JSON.stringify(ev.args, null, 2);
          c.onclick = () => { d.style.display = d.style.display === "block" ? "none" : "block"; };
          chips.after(d); calls[ev.id] = { c, d, name: ev.name, args: ev.args };
        } else if (ev.type === "tool_result" && calls[ev.id]) {
          const k = calls[ev.id];
          k.c.textContent = "⚙ " + k.name + " · " + ev.ms + " ms"; if (!ev.ok) k.c.classList.add("bad");
          k.d.textContent = JSON.stringify({ arguments: k.args, result: ev.result }, null, 2);
        } else if (ev.type === "guardrail") { chip(chips, "🛡 " + (ev.name || ev.guardrail) + " · " + ev.action, ev.action === "block" ? "bad" : "warn"); }
        else if (ev.type === "final") { answer = ev.text; body.textContent = answer; }
        else if (ev.type === "error") { bot.classList.add("err"); body.textContent = ev.message; }
        scrollDown();
      }
    }
    if (answer) { history.push({ role: "user", content: text }, { role: "assistant", content: answer }); }
  } catch (e) {
    bot.classList.add("err"); body.textContent = e.message;
  }
  busy = false; sendBtn.disabled = false; input.focus(); scrollDown();
}

$("form").addEventListener("submit", (e) => { e.preventDefault(); send(input.value); });
input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(input.value); } });
input.addEventListener("input", () => { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 140) + "px"; });
$("saveToken").onclick = async () => { sessionStorage.setItem("agent_token", $("token").value.trim()); await loadAgent(); };
loadAgent();
</script>
</body>
</html>
