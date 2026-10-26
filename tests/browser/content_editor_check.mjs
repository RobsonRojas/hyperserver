// Drives the content editor in headless Chrome (add-site-content-editor, tasks 3.x / 4.3).
const EDGE = process.env.EDGE || "http://127.0.0.1:18502";
const CDP = process.env.CDP || "http://127.0.0.1:9334";
const USER = "ed" + Math.random().toString(36).slice(2, 7);
const PASS = "senha12345";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function api(path, body, token, method = "POST") {
  const headers = { "Content-Type": "application/json" };
  if (token) headers.Authorization = "Bearer " + token;
  const res = await fetch(EDGE + path, { method, headers, body: body ? JSON.stringify(body) : undefined });
  const text = await res.text();
  let data = null;
  try { data = JSON.parse(text); } catch (e) { data = text; }
  return { status: res.status, data };
}

async function openPage() {
  const list = await (await fetch(CDP + "/json/list")).json();
  const page = list.find((t) => t.type === "page");
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
  let id = 0;
  const pending = new Map();
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id && pending.has(msg.id)) { pending.get(msg.id)(msg); pending.delete(msg.id); }
  };
  const send = (method, params = {}) => new Promise((resolve) => {
    const i = ++id; pending.set(i, resolve); ws.send(JSON.stringify({ id: i, method, params }));
  });
  const evaluate = async (expr) => {
    const r = await send("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true });
    return r.result && r.result.result ? r.result.result.value : undefined;
  };
  await send("Page.enable"); await send("Runtime.enable");
  return { ws, send, evaluate };
}

async function waitFor(evaluate, expr, ms = 15000) {
  const end = Date.now() + ms;
  while (Date.now() < end) { if (await evaluate(expr)) return true; await sleep(200); }
  return false;
}

const results = [];
const check = (name, ok, detail = "") => results.push({ name, ok, detail });
const hasText = (t) => `document.body.innerText.includes(${JSON.stringify(t)})`;
// The editor labels sit right before their input.
const setByLabel = (label, value) => `(() => {
  const l = [...document.querySelectorAll('label')].find(x => x.innerText.trim() === ${JSON.stringify(label)});
  if (!l) return false;
  const input = l.nextElementSibling;
  input.value = ${JSON.stringify(value)};
  input.dispatchEvent(new Event('input', { bubbles: true }));
  return true;
})()`;
const clickButton = (text) => `(() => { const b = [...document.querySelectorAll('button')].find(x => x.innerText.trim() === ${JSON.stringify(text)}); if (!b) return false; b.click(); return true; })()`;

async function main() {
  await api("/api/register", { username: USER, password: PASS, email: USER + "@example.test", consent: true, privacy_accepted: true });
  const login = await api("/api/login", { username: USER, password: PASS });
  const token = login.data.token;
  const created = await api("/api/sites", { name: "Editor UI", template: "salon" }, token);
  const domain = created.data.site.domain;
  const originalPage = await (await fetch(EDGE + "/site/" + domain + "/index.html")).text();

  const { ws, send, evaluate } = await openPage();
  await send("Page.addScriptToEvaluateOnNewDocument", {
    source: `try { if (location.origin === ${JSON.stringify(EDGE)}) localStorage.setItem('token', ${JSON.stringify(token)}); } catch (e) {}`,
  });
  await send("Page.navigate", { url: EDGE + "/admin/index.html" });
  await waitFor(evaluate, hasText("Meus sites"));

  // Open the editor from the site list / view link, like a user would.
  await evaluate("location.hash = '#/sites'");
  await waitFor(evaluate, `!!document.querySelector('a[href="#/editor/${domain}"]')`);
  await evaluate(`document.querySelector('a[href="#/editor/${domain}"]').click()`);
  const opened = await waitFor(evaluate, hasText("Editar conteúdo") && hasText("Cor do cabeçalho"));
  check("editor abre a partir da lista de sites", opened, `hash=${await evaluate("location.hash")}`);

  // Change the header colour and preview: the public page must not change.
  await evaluate(setByLabel("Cor do cabeçalho (ex.: #7c3aed)", "#123456"));
  await evaluate(clickButton("Pré-visualizar"));
  const previewed = await waitFor(evaluate, `!!document.querySelector('iframe[src*="/site-preview/"]')`, 15000);
  check("pré-visualização aparece em iframe", previewed);
  const publicAfterPreview = await (await fetch(EDGE + "/site/" + domain + "/index.html")).text();
  check("pré-visualização não altera a página pública", publicAfterPreview === originalPage);

  // Save: version 1 -> 2.
  await evaluate(clickButton("Salvar"));
  const saved = await waitFor(evaluate, hasText("Conteúdo salvo (versão 2)"), 15000);
  check("salvar grava a nova versão", saved);
  const publicAfterSave = await (await fetch(EDGE + "/site/" + domain + "/index.html")).text();
  check("página pública mostra a cor salva", publicAfterSave.includes("#123456"));

  // Validation: markup in a menu label is reported on that field and nothing is saved.
  await evaluate(`(() => { const l = [...document.querySelectorAll('label')].find(x => x.innerText.trim() === 'Rótulo'); const input = l.nextElementSibling; input.value = '<b>x</b>'; input.dispatchEvent(new Event('input', { bubbles: true })); return true; })()`);
  await evaluate(clickButton("Salvar"));
  const fieldError = await waitFor(evaluate, hasText("não pode conter '<' ou '>'"), 10000);
  check("erro por campo aparece no rótulo do menu", fieldError);
  const stillOld = (await (await fetch(EDGE + "/site/" + domain + "/index.html")).text()).includes("#123456");
  check("erro de validação não altera a página pública", stillOld);

  // Conflict: another session saves first (version 2 -> 3); this editor still holds version 2.
  await evaluate(`(() => { const l = [...document.querySelectorAll('label')].find(x => x.innerText.trim() === 'Rótulo'); const input = l.nextElementSibling; input.value = 'Início 2'; input.dispatchEvent(new Event('input', { bubbles: true })); return true; })()`);
  const other = await api("/api/sites/" + domain + "/content", { version: 2, content: { site: { header: { color: "#654321" } } } }, token, "PUT");
  check("outra sessão salva a versão 3 (pré-condição)", other.status === 200, JSON.stringify(other.data).slice(0, 120));
  await evaluate(clickButton("Salvar"));
  const conflict = await waitFor(evaluate, hasText("alterado em outra sessão"), 10000);
  check("conflito 409 mostra aviso de recarregar", conflict);

  ws.close();
  for (const r of results) console.log(`${r.ok ? "PASS" : "FAIL"}  ${r.name}${r.detail ? "  (" + r.detail + ")" : ""}`);
  const failed = results.filter((r) => !r.ok).length;
  console.log(`\n${results.length - failed}/${results.length} checks passed`);
  console.log("domain:", domain);
  process.exit(failed ? 1 : 0);
}

main().catch((e) => { console.error("ERROR", e); process.exit(2); });
