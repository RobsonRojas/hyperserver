// Drives the admin panel in headless Chrome over the DevTools protocol and checks
// the "Criar site" flow. Assumes an edge host on EDGE and Chrome on CDP.
const EDGE = process.env.EDGE || "http://127.0.0.1:18400";
const CDP = process.env.CDP || "http://127.0.0.1:9333";
const USER = "tester" + Math.random().toString(36).slice(2, 7);
const PASS = "senha12345";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function api(path, body) {
  const res = await fetch(EDGE + path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return res.json();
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
  const send = (method, params = {}) =>
    new Promise((resolve) => {
      const i = ++id;
      pending.set(i, resolve);
      ws.send(JSON.stringify({ id: i, method, params }));
    });
  const evaluate = async (expr) => {
    const r = await send("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true });
    return r.result && r.result.result ? r.result.result.value : undefined;
  };
  await send("Page.enable");
  await send("Runtime.enable");
  return { ws, send, evaluate };
}

async function waitFor(evaluate, expr, ms = 15000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    if (await evaluate(expr)) return true;
    await sleep(200);
  }
  return false;
}

const results = [];
const check = (name, ok, detail = "") => results.push({ name, ok, detail });
const hasText = (t) => `document.body.innerText.includes(${JSON.stringify(t)})`;
const clickLink = (href) =>
  `(() => { const a = document.querySelector('a[href="${href}"]'); if (!a) return false; a.click(); return true; })()`;

async function main() {
  const reg = await api("/api/register", { username: USER, password: PASS, email: USER + "@example.test", consent: true, privacy_accepted: true });
  const login = await api("/api/login", { username: USER, password: PASS });

  const { ws, send, evaluate } = await openPage();
  // Store the token before any panel script runs, so the app starts authenticated.
  await send("Page.addScriptToEvaluateOnNewDocument", {
    source: `try { if (location.origin === ${JSON.stringify(EDGE)}) localStorage.setItem('token', ${JSON.stringify(login.token)}); } catch (e) {}`,
  });
  await send("Page.navigate", { url: EDGE + "/admin/index.html#/sites" });

  await sleep(1500);
  for (const ep of ["/api/me", "/api/sites"]) {
  }
  // Sites list: the header button must be rendered before we click it.
  const listReady = await waitFor(evaluate, `${hasText("Meus sites")} && !!document.querySelector('a[href="#/sites/create"]')`);
  const emptyText = await evaluate(hasText("Você ainda não criou nenhum site"));
  check("lista 'Meus sites' com estado vazio", listReady && emptyText,
        listReady ? "" : "screen=" + JSON.stringify((await evaluate("document.body.innerText")).slice(0, 200)));

  // 1) The "Criar site" button must open the template form.
  await evaluate(clickLink("#/sites/create"));
  const formOpened = await waitFor(evaluate, hasText("Selecione um template ou envie seus arquivos"), 8000);
  const stillList = await evaluate(hasText("Você ainda não criou nenhum site"));
  check("botão 'Criar site' abre o formulário", formOpened && !stillList,
        `hash=${await evaluate("location.hash")}`);

  const uploadOptionVisible = await evaluate("!!document.querySelector('[data-testid=\"create-upload-option\"]') && !!document.querySelector('[data-testid=\"upload-site-section\"] input[accept=\".html\"]')");
  await evaluate("document.querySelector('[data-testid=\"create-upload-option\"]')?.click()");
  const uploadSectionVisible = await waitFor(evaluate, "(() => { const r = document.querySelector('[data-testid=\"upload-site-section\"]')?.getBoundingClientRect(); return !!r && r.top >= 0 && r.top < innerHeight; })()");
  check("opção de upload aparece no formulário e leva aos campos de arquivo", uploadOptionVisible && uploadSectionVisible,
        `option=${uploadOptionVisible} section=${uploadSectionVisible} top=${await evaluate("document.querySelector('[data-testid=\"upload-site-section\"]')?.getBoundingClientRect().top")} hash=${await evaluate("location.hash")}`);
  await evaluate("window.scrollTo(0, 0)");

  // 2) Direct address #/sites/create, reached from another view.
  await evaluate("location.hash = '#/dashboard'");
  await sleep(1000);
  await evaluate("location.hash = '#/sites/create'");
  check("endereço #/sites/create abre o formulário",
        await waitFor(evaluate, hasText("Selecione um template ou envie seus arquivos"), 8000));

  // 3) Legacy address #/create still works.
  await evaluate("location.hash = '#/dashboard'");
  await sleep(1000);
  await evaluate("location.hash = '#/create'");
  check("endereço #/create continua funcionando",
        await waitFor(evaluate, hasText("Selecione um template ou envie seus arquivos"), 8000));

  // 4) Regression: #/sites still shows the list, not the form.
  await evaluate("location.hash = '#/sites'");
  check("regressão: #/sites mostra a lista",
        await waitFor(evaluate, `${hasText("Meus sites")} && !${hasText("Selecione um template ou envie seus arquivos")} && !!document.querySelector('a[href="#/sites/create"]')`, 8000));

  // 5) Create a site through the form and find it in the list (task 2.4).
  await evaluate("location.hash = '#/sites/create'");
  await waitFor(evaluate, hasText("Selecione um template ou envie seus arquivos"), 8000);
  const siteName = "Teste UI " + Math.random().toString(36).slice(2, 6);
  await evaluate(`(() => {
    const tpl = document.querySelector('[data-testid="template-choice"]');
    tpl.click();
    const input = document.querySelector('form input[type=text]');
    input.value = ${JSON.stringify(siteName)};
    input.dispatchEvent(new Event('input', { bubbles: true }));
    return true;
  })()`);
  await sleep(300);
  await evaluate("document.querySelector('form button[type=submit]').click()");
  const created = await waitFor(evaluate, hasText("Site criado"), 15000);
  const afterCreate = await evaluate("location.hash");
  // 6) The site view opens from the list (#/site/<dominio>).
  await evaluate("location.hash = '#/sites'");
  await waitFor(evaluate, `!!document.querySelector('a[href^="#/site/"]')`, 8000);
  await evaluate(`[...document.querySelectorAll('a[href^="#/site/"]')].find(e => e.innerText.includes(${JSON.stringify(siteName)}))?.click()`);
  const siteView = await waitFor(evaluate, "location.hash.startsWith('#/site/')", 8000);
  check("regressão: #/site/<dominio> abre a tela do site", siteView, `hash=${await evaluate("location.hash")} afterCreate=${afterCreate}`);

  await sleep(1200);
  const domainInputCount = await evaluate(`[...document.querySelectorAll('input')].filter(i => i.placeholder && i.placeholder.includes('exemplo.com')).length`);
  const customDomain = `ui-${Math.random().toString(36).slice(2, 8)}.example.com`;
  await evaluate(`(() => {
    const input = [...document.querySelectorAll('input')].find(i => i.placeholder && i.placeholder.includes('exemplo.com'));
    if (!input) return false;
    input.value = ${JSON.stringify(customDomain)};
    input.dispatchEvent(new Event('input', { bubbles: true }));
    return true;
  })()`);
  await sleep(300);
  await evaluate(`(() => {
    const input = [...document.querySelectorAll('input')].find(i => i.placeholder && i.placeholder.includes('exemplo.com'));
    input?.closest('form')?.querySelector('button[type=submit]').click();
  })()`);
  const domainAdded = await waitFor(evaluate, `!!document.querySelector('[data-domain="${customDomain}"]')`, 10000);
  const domainSectionText = await evaluate(`[...document.querySelectorAll('h3')].find(h => h.textContent.includes('Domínio próprio'))?.parentElement?.innerText || ''`);
  check("domínio próprio: registra o domínio e renderiza o cartão", domainAdded,
        `inputCount=${domainInputCount} section=${domainSectionText.slice(0, 300)}`);
  if (domainAdded) {
    const txtVisible = await evaluate(`!!document.querySelector('[data-domain="${customDomain}"] [data-testid="domain-txt-record"]')`);
    const accessVisible = await evaluate(`!!document.querySelector('[data-domain="${customDomain}"] [data-testid="domain-access-record"]')`);
    check("domínio próprio: exibe registros TXT e de acesso", txtVisible && accessVisible, `TXT=${txtVisible} acesso=${accessVisible}`);

    await evaluate(`document.querySelector('[data-testid="verify-domain-${customDomain}"]')?.click()`);
    await sleep(3000);
    const verifyFeedback = await evaluate(`document.querySelector('[data-domain="${customDomain}"] [role="status"]')?.innerText || ''`);
    check("domínio próprio: botão verifica e mostra resultado", !!verifyFeedback && verifyFeedback.length > 0, verifyFeedback);
  }

  await evaluate("location.hash = '#/sites'");
  await waitFor(evaluate, `!!document.querySelector('a[href^="#/site/"]')`, 8000);
  const inList = await waitFor(evaluate, hasText(siteName), 8000);
  check("criar site pelo formulário e ver na lista", created && inList,
        `created=${created} inList=${inList}`);

  ws.close();
  for (const r of results) console.log(`${r.ok ? "PASS" : "FAIL"}  ${r.name}${r.detail ? "  (" + r.detail + ")" : ""}`);
  const failed = results.filter((r) => !r.ok).length;
  console.log(`\n${results.length - failed}/${results.length} checks passed`);
  process.exit(failed ? 1 : 0);
}

main().catch((e) => { console.error("ERROR", e); process.exit(2); });
