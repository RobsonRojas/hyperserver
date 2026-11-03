// CRM screens and the visitor form in a real browser (openspec: add-crm-module, 7.7).
const EDGE = process.env.EDGE || "http://127.0.0.1:18502";
const CDP = process.env.CDP || "http://127.0.0.1:9334";
const USER = "cr" + Math.random().toString(36).slice(2, 7);
const PASS = "senha12345";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function api(path, body, token, method = "POST") {
  const headers = { "Content-Type": "application/json" };
  if (token) headers.Authorization = "Bearer " + token;
  // The edge closes idle keep-alive connections, and node may reuse one that just closed (ECONNRESET): retry once.
  let res;
  try { res = await fetch(EDGE + path, { method, headers, body: body ? JSON.stringify(body) : undefined }); }
  catch (e) { res = await fetch(EDGE + path, { method, headers, body: body ? JSON.stringify(body) : undefined }); }
  const text = await res.text();
  let data = null;
  try { data = JSON.parse(text); } catch (e) { data = text; }
  return { status: res.status, data };
}

// The edge rate-limits per worker, so a login right after a burst of requests can be refused: retry briefly.
async function loginRetry(username, password, tries = 12) {
  let last;
  for (let i = 0; i < tries; i++) {
    last = await api("/api/login", { username, password });
    if (last.status === 200 && last.data && last.data.token) return last;
    await sleep(1500);
  }
  return last;
}

async function openPage() {
  // A fresh tab: the previous checks may leave the shared Chrome on an editor with unsaved changes, and
  // leaving it would raise a "leave site?" dialog that blocks the protocol.
  const page = await (await fetch(CDP + "/json/new?about:blank", { method: "PUT" })).json();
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
const check = (name, ok, detail = "") => { results.push({ name, ok, detail }); if (process.env.BROWSER_TEST_VERBOSE) console.error((ok ? "ok   " : "FAIL ") + name + (detail ? "  (" + detail + ")" : "")); };
const q = (sel) => `document.querySelector(${JSON.stringify(sel)})`;


async function main() {
  await api("/api/register", { username: USER, password: PASS, email: USER + "@example.test", consent: true, privacy_accepted: true });
  const login = await loginRetry(USER, PASS);
  const token = login.data.token;
  const adminLogin = await loginRetry("admin", "browser-admin-pass");
  const created = await api("/api/sites", { name: "Crm " + USER, template: "salon" }, token);
  const domain = created.data.site.domain;

  const owner = await openPage();
  await owner.send("Page.addScriptToEvaluateOnNewDocument", { source: `try { if (location.origin === ${JSON.stringify(EDGE)}) localStorage.setItem('token', ${JSON.stringify(token)}); } catch (e) {}` });
  const go = async (page, hash) => {
    await page.send("Page.navigate", { url: EDGE + "/admin/index.html?c=" + Math.random().toString(36).slice(2, 7) + hash });
    await waitFor(page.evaluate, `document.readyState === 'complete'`);
    await waitFor(page.evaluate, `!document.body.innerText.includes('Carregando')`, 10000);
    await sleep(900);
  };

  // The site screen: the switch enables the CRM.
  await go(owner, `#/site/${domain}`);
  check("tela do site: o interruptor do CRM aparece desligado", (await owner.evaluate(`${q("[data-testid=site-crm-toggle]")} && !${q("[data-testid=site-crm-toggle]")}.checked`)) === true);
  await owner.evaluate(`${q("[data-testid=site-crm-toggle]")}.click()`);
  await sleep(1500);
  const state = await api(`/api/sites/${domain}/crm`, null, token, "GET");
  check("tela do site: ligar o CRM chega ao servidor", state.status === 200 && state.data.enabled === true, JSON.stringify(state.data));
  check("tela do site: aparece o link para abrir o CRM", (await owner.evaluate(`!!${q("[data-testid=site-crm-open]")}`)) === true);

  // The forms tab: create from a template, publish.
  await go(owner, `#/crm/${domain}`);
  await owner.evaluate(`${q("[data-tab=forms]")}.click()`);
  await sleep(1000);
  await owner.evaluate(`${q("[data-action=create-form]")}.click()`);
  const hasForm = await waitFor(owner.evaluate, `!!${q("[data-form]")}`, 8000);
  check("formulários: criar a partir do modelo mostra o formulário e os campos", hasForm && (await owner.evaluate(`document.querySelectorAll('[data-form] tbody tr').length`)) >= 4);
  await owner.evaluate(`(() => { const box = ${q("[data-form] input[type=checkbox]")}; box.click(); return true; })()`);
  await owner.evaluate(`${q("[data-action=save-form]")}.click()`);
  await sleep(2500);
  const page = await (await fetch(EDGE + `/site/${domain}/index.html`)).text();
  check("formulários: publicar coloca o formulário no site", /data-crm-form="[0-9a-f]{16}"/.test(page));

  // The visitor fills the form in the page and sends it without any script.
  await sleep(2600);
  const visitor = await openPage();
  await visitor.send("Page.navigate", { url: EDGE + `/site/${domain}/index.html` });
  await waitFor(visitor.evaluate, `document.readyState === 'complete'`);
  await sleep(500);
  const marker = "navegador" + Math.random().toString(36).slice(2, 6);
  const filled = await visitor.evaluate(`(() => { const f = ${q(".crm-form form")}; if (!f) return false;
    f.querySelector('[name=name]').value = ${JSON.stringify("Ana " + marker)}; f.querySelector('[name=email]').value = ${JSON.stringify(marker + "@example.test")};
    f.querySelector('[name=message]').value = 'Quero saber mais sobre o servico.'; f.querySelector('[name=consent]').checked = true; f.requestSubmit(); return true; })()`);
  check("visitante: o formulário do CRM está na página", filled === true);
  const thanks = await waitFor(visitor.evaluate, `document.body.innerText.includes('Obrigado')`, 8000);
  check("visitante: o envio sem script termina numa página de agradecimento", thanks);

  // The records tab: the owner finds, opens, edits and exports it.
  await go(owner, `#/crm/${domain}`);
  await owner.evaluate(`(() => { const f = ${q("[data-testid=crm-records] input[aria-label='E-mail exato']")}; f.value = ${JSON.stringify(marker + "@example.test")}; f.dispatchEvent(new Event('input')); return true; })()`);
  await owner.evaluate(`${q("[data-action=search]")}.click()`);
  const listed = await waitFor(owner.evaluate, `document.querySelectorAll('[data-record]').length === 1`, 8000);
  check("registros: a busca por e-mail exato acha o contato", listed);
  await owner.evaluate(`${q("[data-record] [data-action=open]")}.click()`);
  const detail = await waitFor(owner.evaluate, `!!${q("[data-testid=crm-detail]")}`, 8000);
  check("registros: o detalhe mostra os valores decifrados", detail && (await owner.evaluate(`${q("[data-testid=crm-detail]")}.innerText.includes(${JSON.stringify("Ana " + marker)})`)) === true);
  await owner.evaluate(`(() => { const sel = ${q("[data-testid=crm-detail] select")}; sel.value = 'contacted'; sel.dispatchEvent(new Event('change')); return true; })()`);
  await owner.evaluate(`${q("[data-action=save]")}.click()`);
  await sleep(1500);
  const list = await api(`/api/sites/${domain}/crm/records?email=${marker}@example.test`, null, token, "GET");
  check("registros: salvar o estado chega ao servidor", list.data.records && list.data.records[0] && list.data.records[0].status === "contacted");
  check("registros: o painel do dono não mostra controles de administração", (await owner.evaluate(`!document.body.innerText.includes('Correção de valores') && !${q("[data-action=rotate-master]")}`)) === true);

  // The audit tab shows the actions, without values.
  await owner.evaluate(`${q("[data-tab=audit]")}.click()`);
  await sleep(1200);
  const auditText = await owner.evaluate(`${q("[data-testid=crm-audit]")}.innerText`);
  check("auditoria: lista envio, leitura e edição sem dados pessoais", /crm_submit/.test(auditText) && /crm_view/.test(auditText) && /crm_edit/.test(auditText) && !auditText.includes(marker));

  // The administrator sees the site of the owner and has the extra controls.
  const admin = await openPage();
  await admin.send("Page.addScriptToEvaluateOnNewDocument", { source: `try { if (location.origin === ${JSON.stringify(EDGE)}) localStorage.setItem('token', ${JSON.stringify(adminLogin.data.token)}); } catch (e) {}` });
  await go(admin, "#/crm");
  check("administração: a lista traz o site do dono", (await admin.evaluate(`!!${q(`[data-crm-site='${domain}']`)}`)) === true);
  await admin.evaluate(`${q("[data-tab=audit]")}.click()`);
  await sleep(800);
  check("administração: há verificação da cadeia e reembrulho de chaves", (await admin.evaluate(`!!${q("[data-action=verify-chain]")} && !!${q("[data-action=rotate-master]")}`)) === true);
  await admin.evaluate(`${q("[data-action=verify-chain]")}.click()`);
  await sleep(800);
  check("administração: a cadeia de auditoria verifica", (await admin.evaluate(`${q("[data-testid=crm-chain]")} && ${q("[data-testid=crm-chain]")}.innerText.includes('íntegra')`)) === true);

  const failed = results.filter((r) => !r.ok);
  for (const r of failed) console.log("FAIL " + r.name + "  " + r.detail);
  console.log(`${results.length - failed.length}/${results.length} crm checks passed`);
  process.exit(failed.length ? 1 : 0);
}
main().catch((e) => { console.error(e); process.exit(1); });
