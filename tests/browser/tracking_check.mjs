// Consent before GTM / Meta Pixel (openspec: add-tracking-integrations-and-seo, 5.2).
const EDGE = process.env.EDGE || "http://127.0.0.1:18502";
const CDP = process.env.CDP || "http://127.0.0.1:9334";
const USER = "tk" + Math.random().toString(36).slice(2, 7);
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
  const created = await api("/api/sites", { name: "Rastreio " + USER, template: "salon" }, token);
  const domain = created.data.site.domain;
  await api(`/api/sites/${domain}/tracking`, { gtm: "GTM-ABC1234", pixel: "1234567890" }, token);
  const formSettings = { enabled: true, fields: ["name", "email", "message"], required: ["name", "email", "message"],
    consent_text: "Concordo em ser contatado.", notify_email: USER + "@example.test", retention_days: 365 };
  const form = await api(`/api/sites/${domain}/form`, formSettings, token, "PUT");

  const second = await api("/api/sites", { name: "Outro " + USER, template: "salon" }, token);
  const domain2 = second.data.site.domain;
  await api(`/api/sites/${domain2}/tracking`, { gtm: "GTM-ABC1234", pixel: "1234567890" }, token);
  const { ws, send, evaluate } = await openPage();
  const providerRequests = [];
  ws.addEventListener("message", (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.method === "Network.requestWillBeSent") {
      const url = msg.params.request.url;
      if (/googletagmanager\.com|facebook\.(net|com)/.test(url)) providerRequests.push(url);
    }
  });
  await send("Network.enable");
  // Observe the requests but never let them leave the machine: the identifiers here are fake.
  await send("Network.setBlockedURLs", { urls: ["*googletagmanager.com*", "*facebook.net*", "*facebook.com*"] });
  const url = EDGE + `/site/${domain}/index.html`;
  const open = async () => { await send("Page.navigate", { url }); await waitFor(evaluate, `document.readyState === 'complete'`); await sleep(500); };

  // First visit: the notice is there and nothing was requested from the providers.
  await send("Page.navigate", { url: EDGE + "/healthz" });
  await evaluate(`try { localStorage.clear() } catch (e) {} true`);
  await open();
  const noticeVisible = await evaluate(`(() => { const n = ${q("[data-site-consent]")}; return !!n && !n.hidden && getComputedStyle(n).display !== 'none'; })()`);
  check("primeira visita: o aviso de cookies aparece", noticeVisible === true);
  check("primeira visita: nenhum pedido ao GTM nem ao Pixel", providerRequests.length === 0, providerRequests.join(","));
  check("o aviso tem botões Aceitar e Recusar acessíveis", (await evaluate(`${q("[data-choice=accept]")}.tagName + ${q("[data-choice=decline]")}.tagName`)) === "BUTTONBUTTON" && (await evaluate(`${q("[data-site-consent]")}.getAttribute('role')`)) === "dialog");

  // Accept: the integrations load now and the notice goes away.
  await evaluate(`${q("[data-choice=accept]")}.click()`);
  await sleep(1500);
  check("aceitar: o GTM é carregado", providerRequests.some((u) => /googletagmanager\.com\/gtm\.js\?id=GTM-ABC1234/.test(u)), providerRequests.join(","));
  check("aceitar: o Pixel é carregado", providerRequests.some((u) => /connect\.facebook\.net/.test(u)), providerRequests.join(","));
  check("aceitar: o aviso some e a escolha fica salva", (await evaluate(`${q("[data-site-consent]")}.hidden`)) === true && (await evaluate(`localStorage.getItem('ss_consent:${domain}')`)) === "granted");

  // Consent belongs to the site: a second site on the same origin asks again and loads nothing.
  providerRequests.length = 0;
  await send("Page.navigate", { url: EDGE + `/site/${domain2}/index.html` });
  await waitFor(evaluate, `document.readyState === 'complete'`);
  await sleep(1200);
  check("outro site na mesma origem: o aviso aparece de novo", (await evaluate(`(() => { const n = ${q("[data-site-consent]")}; return !!n && !n.hidden; })()`)) === true);
  check("outro site na mesma origem: nada é carregado sem aceite", providerRequests.length === 0, providerRequests.join(","));
  await evaluate(`${q("[data-choice=decline]")}.click()`);
  await sleep(300);
  await open();
  await sleep(800);
  check("recusar em um site não silencia o outro", (await evaluate(`localStorage.getItem('ss_consent:${domain}')`)) === "granted" && (await evaluate(`localStorage.getItem('ss_consent:${domain2}')`)) === "denied");

  // The contact form: the lead event fires only after the platform accepted the message.
  if (form.status === 200) {
    await evaluate(`window.__calls = []; window.fbq = function () { window.__calls.push(Array.prototype.slice.call(arguments)); }; true`);
    await sleep(2500);  // the form refuses submissions younger than its minimum age
    await evaluate(`(() => { const f = ${q(".lead-form form")}; f.querySelector('[name=name]').value = 'Ana'; f.querySelector('[name=email]').value = 'ana@example.test'; f.querySelector('[name=message]').value = 'Olá, gostaria de um orçamento.'; f.querySelector('[name=consent]').checked = true; f.requestSubmit(); return true; })()`);
    const sent = await waitFor(evaluate, `document.body.innerText.includes('Mensagem enviada')`, 8000);
    check("formulário: a mensagem é enviada sem sair da página", sent);
    check("formulário: o evento Lead vai ao Pixel e generate_lead ao dataLayer",
      (await evaluate(`window.__calls.some((c) => c[0] === 'track' && c[1] === 'Lead')`)) === true &&
      (await evaluate(`(window.dataLayer || []).some((e) => e && e.event === 'generate_lead')`)) === true);
  }

  // Next visit: already accepted, loads without asking again.
  providerRequests.length = 0;
  await open();
  await sleep(1000);
  check("próxima visita: não pergunta de novo e carrega", (await evaluate(`${q("[data-site-consent]")}.hidden`)) === true && providerRequests.length > 0);

  // Decline on a clean profile: nothing ever loads and the notice stays away.
  await evaluate(`localStorage.clear(); true`);
  providerRequests.length = 0;
  await open();
  await evaluate(`${q("[data-choice=decline]")}.click()`);
  await sleep(1200);
  await open();
  await sleep(1000);
  check("recusar: nada é carregado, nem depois de recarregar", providerRequests.length === 0, providerRequests.join(","));
  check("recusar: o aviso não volta", (await evaluate(`${q("[data-site-consent]")}.hidden`)) === true && (await evaluate(`localStorage.getItem('ss_consent:${domain}')`)) === "denied");

  const failed = results.filter((r) => !r.ok);
  for (const r of results) console.log((r.ok ? "PASS " : "FAIL ") + r.name + (r.ok ? "" : "  " + r.detail));
  console.log(`${results.length - failed.length}/${results.length} tracking checks passed`);
  process.exit(failed.length ? 1 : 0);
}
main().catch((e) => { console.error(e); process.exit(1); });
