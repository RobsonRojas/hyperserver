// The AI agent box shows the real reason when an instruction is not applied (openspec: fix-agent-apply-error, 3.2).
const EDGE = process.env.EDGE || "http://127.0.0.1:18502";
const CDP = process.env.CDP || "http://127.0.0.1:9334";
const USER = "ag" + Math.random().toString(36).slice(2, 7);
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
  const token = (await loginRetry(USER, PASS)).data.token;
  const domain = (await api("/api/sites", { name: "Agent " + USER, template: "salon" }, token)).data.site.domain;

  const page = await openPage();
  const errors = [];
  await page.send("Network.enable");
  await page.send("Page.addScriptToEvaluateOnNewDocument", { source: `try { if (location.origin === ${JSON.stringify(EDGE)}) localStorage.setItem('token', ${JSON.stringify(token)}); } catch (e) {}` });
  await page.send("Page.navigate", { url: EDGE + "/admin/index.html?g=" + Math.random().toString(36).slice(2, 6) + `#/site/${domain}` });
  await waitFor(page.evaluate, `document.readyState === 'complete'`);
  await waitFor(page.evaluate, `!!document.querySelector('textarea[placeholder^="Sua instrução"]')`, 10000);
  await sleep(500);
  const send = async (text) => {
    await page.evaluate(`(() => { const t = document.querySelector('textarea[placeholder^="Sua instrução"]'); t.value = ${JSON.stringify(text)}; t.dispatchEvent(new Event('input', { bubbles: true })); })()`);
    await page.evaluate(`document.querySelector('textarea[placeholder^="Sua instrução"]').form.querySelector('button[type=submit]').click()`);
    await sleep(2500);
    return page.evaluate(`(() => { const p = document.querySelector('p.rounded.p-3'); return p ? p.innerText : ''; })()`);
  };
  const bad = await send("xyzzy plugh ninguém entende");
  check("agente: instrução não entendida mostra o motivo real", bad.includes("instruction not understood"), bad);
  check("agente: a mensagem não é a genérica", !bad.includes("Ocorreu um erro"), bad);
  check("agente: a mensagem traz exemplos de instruções", bad.includes("Exemplos"), bad);
  const good = await send("mude a cor do cabeçalho para #0a7");
  check("agente: uma instrução válida é aplicada", good.includes("Alteração aplicada"), good);

  // Layout (openspec: fix-site-agent-availability-and-layout): wide screen = agent in the first row, right of the preview; narrow = above it.
  const boxes = `(() => { const r = (el) => { const b = el.getBoundingClientRect(); return { top: Math.round(b.top), left: Math.round(b.left), right: Math.round(b.right), bottom: Math.round(b.bottom) }; };
    const agent = document.querySelector('[data-testid="site-agent"]'); const frame = document.querySelector('iframe[title^="Pré-visualização"]');
    return agent && frame ? { agent: r(agent), frame: r(frame) } : null; })()`;
  await page.send("Emulation.setDeviceMetricsOverride", { width: 1400, height: 900, deviceScaleFactor: 1, mobile: false });
  await sleep(500);
  const wide = await page.evaluate(boxes);
  check("layout largo: o agente está ao lado da visualização, na mesma linha", !!wide && wide.agent.left >= wide.frame.right - 1 && Math.abs(wide.agent.top - wide.frame.top) <= 2, JSON.stringify(wide));
  check("layout largo: o agente aparece sem rolar a página", !!wide && wide.agent.top < 900 && wide.agent.bottom > 0, JSON.stringify(wide));
  await page.send("Emulation.setDeviceMetricsOverride", { width: 600, height: 900, deviceScaleFactor: 1, mobile: true });
  await sleep(500);
  const narrow = await page.evaluate(boxes);
  check("layout estreito: o agente fica acima da visualização", !!narrow && narrow.agent.bottom <= narrow.frame.top + 1, JSON.stringify(narrow));
  await page.send("Emulation.clearDeviceMetricsOverride");

  // The message for a configured-but-failing AI (credentials refused, provider down) must not claim the AI is off.
  // The edge answers with the fixed `reason`; stub that response in the page so the panel's wording is what is checked.
  await page.evaluate(`(() => {
    window.__realFetch = window.fetch;
    window.fetch = (url, opts) => String(url).includes('/api/agent')
      ? Promise.resolve(new Response(JSON.stringify({ error: 'instruction not understood', code: 'llm_unavailable', reason: 'auth' }), { status: 422, headers: { 'Content-Type': 'application/json' } }))
      : window.__realFetch(url, opts);
    const t = document.querySelector('textarea[placeholder^="Sua instrução"]'); t.value = 'qualquer coisa'; t.dispatchEvent(new Event('input', { bubbles: true }));
    t.form.querySelector('button[type=submit]').click();
    return true;
  })()`);
  await waitFor(page.evaluate, `(() => { const p = document.querySelector('p.rounded.p-3'); return !!p && p.innerText.includes('instruction not understood'); })()`, 8000);
  const authMessage = (await page.evaluate(`(() => { window.fetch = window.__realFetch; const p = document.querySelector('p.rounded.p-3'); return p ? p.innerText : ''; })()`)) || "";
  check("agente: IA recusada pelo provedor diz 'indisponível no momento'", authMessage.includes("indisponível no momento"), authMessage);
  check("agente: IA recusada não diz que o modo de IA está desligado", !authMessage.includes("desligado"), authMessage);

  // Question, preview, confirm, undo and discard (openspec: ai-agent-loop). The edge is stubbed in the page: what is checked is
  // what the panel shows, what it sends back, and that text from the AI or the site is never rendered as HTML.
  await page.evaluate(`(() => {
    window.__realFetch = window.__realFetch || window.fetch;
    window.__agentCalls = [];
    const reply = (body, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }));
    window.fetch = (url, opts) => {
      const u = String(url);
      if (!u.includes('/api/agent')) return window.__realFetch(url, opts);
      const body = opts && opts.body ? JSON.parse(opts.body) : {};
      window.__agentCalls.push({ path: u.slice(u.indexOf('/api/agent') + 10) || '/', body });
      if (u.endsWith('/api/agent')) return reply({ result: { status: 'question', session: 's1', question: 'Qual campo guarda o nome?', options: ['#nome', '#razao'] } });
      if (u.endsWith('/answer')) return reply({ result: { status: 'preview', session: 's2', summary: 'ligado <b>forte</b>', changes: [{ file: 'index.html', kind: 'changed', before: '<button id="sign">', after: '<button id="sign" data-esign-trigger>' }] } });
      if (u.endsWith('/apply')) return reply({ result: { status: 'applied', summary: '1 alteração aplicada', files: ['index.html'], undo: true } });
      if (u.endsWith('/undo')) return reply({ result: { status: 'undone', summary: 'alteração desfeita' } });
      if (u.endsWith('/discard')) return reply({ result: { status: 'discarded' } });
      return window.__realFetch(url, opts);
    };
    return true; })()`);
  const ask = async (text) => {
    await page.evaluate(`(() => { const t = document.querySelector('textarea[placeholder^="Sua instrução"]'); t.value = ${JSON.stringify(text)}; t.dispatchEvent(new Event('input', { bubbles: true })); t.form.querySelector('button[type=submit]').click(); })()`);
  };
  const click = (testid) => page.evaluate(`document.querySelector('[data-testid="${testid}"]').click()`);
  await ask("preencha o nome da assinatura");
  const sawQuestion = await waitFor(page.evaluate, `!!document.querySelector('[data-testid="agent-question"]')`, 8000);
  check("agente: a pergunta da IA aparece com um botão por opção", sawQuestion && (await page.evaluate(`document.querySelectorAll('[data-testid="agent-option"]').length`)) === 2);
  await click("agent-option");
  const sawPreview = await waitFor(page.evaluate, `!!document.querySelector('[data-testid="agent-preview-summary"]')`, 8000);
  check("agente: a resposta leva à prévia", sawPreview);
  check("agente: a resposta enviada leva a sessão e a opção escolhida", JSON.stringify((await page.evaluate(`window.__agentCalls[1]`))) === JSON.stringify({ path: "/answer", body: { domain, session: "s1", answer: "#nome" } }));
  check("agente: a prévia mostra o antes e o depois", (await page.evaluate(`document.querySelector('[data-testid="agent-before"]').innerText`)) === '<button id="sign">' && (await page.evaluate(`document.querySelector('[data-testid="agent-after"]').innerText`)).includes("data-esign-trigger"));
  check("agente: texto da IA nunca é interpretado como HTML", !(await page.evaluate(`!!document.querySelector('[data-testid="agent-pending"] b')`)) && (await page.evaluate(`document.querySelector('[data-testid="agent-preview-summary"]').innerText`)).includes("<b>forte</b>"));
  await click("agent-confirm");
  const sawUndo = await waitFor(page.evaluate, `!!document.querySelector('[data-testid="agent-undo"]')`, 8000);
  check("agente: aplicar a prévia mostra o botão Desfazer", sawUndo);
  check("agente: aplicar envia a sessão da prévia", JSON.stringify(await page.evaluate(`window.__agentCalls[2]`)) === JSON.stringify({ path: "/apply", body: { domain, session: "s2" } }));
  check("agente: a prévia some depois de aplicada", !(await page.evaluate(`!!document.querySelector('[data-testid="agent-pending"]')`)));
  await click("agent-undo");
  const gone = await waitFor(page.evaluate, `!document.querySelector('[data-testid="agent-undo"]')`, 8000);
  check("agente: desfazer chama a rota e o botão some", gone && (await page.evaluate(`window.__agentCalls[3].path`)) === "/undo");
  await ask("preencha de novo");
  await waitFor(page.evaluate, `!!document.querySelector('[data-testid="agent-option"]')`, 8000);
  await click("agent-option");
  await waitFor(page.evaluate, `!!document.querySelector('[data-testid="agent-discard"]')`, 8000);
  await click("agent-discard");
  const discarded = await waitFor(page.evaluate, `!document.querySelector('[data-testid="agent-pending"]')`, 8000);
  await sleep(300);
  check("agente: descartar apaga a prévia e avisa o servidor", discarded && (await page.evaluate(`window.__agentCalls[window.__agentCalls.length - 1]`)).path === "/discard");
  await page.evaluate(`(() => { window.fetch = window.__realFetch; return true; })()`);

  const uploaded = await api("/api/sites/upload", {
    name: "Agent Upload " + USER,
    files: [{ path: "index.html", content: "<html><body><h1>Browser old title</h1></body></html>" }]
  }, token);
  check("agente: site estático pode ser criado por upload", uploaded.status === 201, JSON.stringify(uploaded));

  if (uploaded.status === 201) {
    const uploadedDomain = uploaded.data.site.domain;
    const uploadedPage = await openPage();
    await uploadedPage.send("Network.enable");
    await uploadedPage.send("Page.addScriptToEvaluateOnNewDocument", { source: `try { if (location.origin === ${JSON.stringify(EDGE)}) localStorage.setItem('token', ${JSON.stringify(token)}); } catch (e) {}` });
    await uploadedPage.send("Page.navigate", { url: EDGE + "/admin/index.html?g=" + Math.random().toString(36).slice(2, 6) + `#/site/${uploadedDomain}` });
    await waitFor(uploadedPage.evaluate, `document.readyState === 'complete'`);
    const chatVisible = await waitFor(uploadedPage.evaluate, `!!document.querySelector('textarea[placeholder^="Sua instrução"]')`, 10000);
    check("agente: chat aparece em site estático enviado", chatVisible);

    if (chatVisible) {
      await uploadedPage.evaluate(`(() => { const t = document.querySelector('textarea[placeholder^="Sua instrução"]'); t.value = 'substitua "Browser old title" por "Browser new title"'; t.dispatchEvent(new Event('input', { bubbles: true })); })()`);
      await uploadedPage.evaluate(`document.querySelector('textarea[placeholder^="Sua instrução"]').form.querySelector('button[type=submit]').click()`);
      await sleep(2500);
      const uploadedResult = await uploadedPage.evaluate(`(() => { const p = document.querySelector('p.rounded.p-3'); return p ? p.innerText : ''; })()`);
      check("agente: instrução atualiza preview de site estático", uploadedResult.includes("Alteração aplicada"), uploadedResult);
    }
  }

  const failed = results.filter((r) => !r.ok);
  for (const r of results) console.log((r.ok ? "PASS " : "FAIL ") + r.name + (r.ok ? "" : "  " + r.detail));
  console.log(`${results.length - failed.length}/${results.length} agent checks passed`);
  process.exit(failed.length ? 1 : 0);
}
main().catch((e) => { console.error(e); process.exit(1); });
