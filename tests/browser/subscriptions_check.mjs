// Subscription screens (openspec: add-stripe-subscriptions, 5.3). Payments are off here, so the screens are checked against
// state set through the admin API; the Stripe flows themselves are covered by tests/test_stripe.py.
const EDGE = process.env.EDGE || "http://127.0.0.1:18502";
const CDP = process.env.CDP || "http://127.0.0.1:9334";
const USER = "sb" + Math.random().toString(36).slice(2, 7);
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
const hasText = (t) => `document.body.innerText.includes(${JSON.stringify(t)})`;
const ADMIN = process.env.BROWSER_ADMIN_USER || "admin", ADMIN_PASS = process.env.BROWSER_ADMIN_PASS || "browser-admin-pass";

async function signIn(send, evaluate, token, hash) {
  await send("Page.addScriptToEvaluateOnNewDocument", {
    source: `try { if (location.origin === ${JSON.stringify(EDGE)}) localStorage.setItem('token', ${JSON.stringify(token)}); } catch (e) {}`,
  });
  await send("Page.navigate", { url: EDGE + "/admin/index.html?signed-in=" + Math.random().toString(36).slice(2, 6) + hash });
  await waitFor(evaluate, `document.readyState === 'complete'`);
  await sleep(600);
}

async function main() {
  await api("/api/register", { username: USER, password: PASS, email: USER + "@example.test", consent: true, privacy_accepted: true });
  const login = await loginRetry(USER, PASS);
  const admin = await loginRetry(ADMIN, ADMIN_PASS);
  const me = await api("/api/me", null, login.data.token, "GET");
  const account = me.data.user.id;
  await api("/api/admin/plans", { code: "pro", name: "Pro" }, admin.data.token);
  await api("/api/admin/plans/pro/versions", { price_cents: 4900, currency: "BRL", period_days: 30, limits: { sites: 5 }, features: {} }, admin.data.token);
  await api(`/api/admin/accounts/${account}/subscription`, { plan: "pro" }, admin.data.token);
  await api(`/api/admin/accounts/${account}/subscription/state`, { to: "past_due" }, admin.data.token);

  // The user's screen.
  const user = await openPage();
  await signIn(user.send, user.evaluate, login.data.token, "#/subscription");
  const shown = await waitFor(user.evaluate, `!!document.querySelector('[data-testid=subscription-screen]') && ${hasText("Pro")}`);
  check("minha assinatura: a tela abre pelo menu e mostra o plano", shown && (await user.evaluate(`document.querySelector('[data-testid=current-plan]').innerText.trim()`)) === "Pro");
  check("minha assinatura: mostra o estado", (await user.evaluate(`document.querySelector('[data-testid=current-status]').innerText`)).includes("em atraso"));
  check("minha assinatura: aviso de pagamento com atraso", !!(await user.evaluate(`document.querySelector('[data-testid=payment-warning]')`)));
  check("minha assinatura: mostra o uso do ciclo", await user.evaluate(hasText("Uso do ciclo")));
  check("minha assinatura: avisa que o pagamento online está desligado", await user.evaluate(hasText("não está habilitado")));
  check("minha assinatura: sem fatura mostra mensagem", await user.evaluate(hasText("Nenhuma fatura ainda")));
  check("minha assinatura: usuário comum não vê o item de administração", !(await user.evaluate(`!!document.querySelector('a[href="#/admin-subscriptions"]')`)));
  await user.evaluate("location.hash = '#/admin-subscriptions'");
  await sleep(1200);
  check("assinaturas (admin): usuário comum não abre a tela", !(await user.evaluate(`!!document.querySelector('[data-testid=admin-subscriptions-screen]')`)));

  // Referral screen (openspec: add-referral-program, 3.1).
  await user.evaluate("location.hash = '#/referrals'");
  const refShown = await waitFor(user.evaluate, `!!document.querySelector('[data-testid=referral-link]')`);
  check("indique e ganhe: mostra o link com o código", refShown && (await user.evaluate(`document.querySelector('[data-testid=referral-link]').value`)).includes("?ref="));
  check("indique e ganhe: mostra o saldo e que ninguém usou o link", (await user.evaluate(hasText("Ninguém usou o seu link ainda"))) && !!(await user.evaluate(`document.querySelector('[data-testid=referral-balance]')`)));
  const code = (await user.evaluate(`document.querySelector('[data-testid=referral-link]').value`)).split("?ref=")[1];
  const invitee = "iv" + Math.random().toString(36).slice(2, 7);
  const reg = await api("/api/register", { username: invitee, password: PASS, email: invitee + "@" + invitee + ".test", consent: true, privacy_accepted: true, ref: code });
  await user.evaluate("location.hash = '#/sites'"); await sleep(400);
  await user.evaluate("location.hash = '#/referrals'");
  check("indique e ganhe: convite aparece como aguardando pagamento", await waitFor(user.evaluate, hasText("aguardando o primeiro pagamento")) && reg.status === 201);

  // Gallery opt-in on the site screen (openspec: add-segment-seo-pages, 2.1).
  const created = await api("/api/sites", { name: "Galeria " + invitee, template: "salon" }, login.data.token);
  await user.evaluate(`location.hash = '#/site/${created.data.site.domain}'`);
  const boxShown = await waitFor(user.evaluate, `!!document.querySelector('[data-testid=gallery-optin] input')`);
  check("galeria: a caixa de autorização aparece desmarcada", boxShown && (await user.evaluate(`document.querySelector('[data-testid=gallery-optin] input').checked`)) === false);
  await user.evaluate(`document.querySelector('[data-testid=gallery-optin] input').click()`);
  await sleep(1200);
  const gal = await api(`/api/sites/${created.data.site.domain}/gallery`, null, login.data.token, "GET");
  check("galeria: marcar a caixa grava o opt-in no servidor", gal.data.optin === true);

  // Affiliate flow (openspec: add-affiliate-program, 3): apply as a user, approve as the administrator.
  await user.evaluate("location.hash = '#/affiliate'");
  const applyShown = await waitFor(user.evaluate, `!!document.querySelector('[data-testid=affiliate-apply]')`);
  check("afiliados: usuário vê o botão para se candidatar", applyShown);
  await user.evaluate(`document.querySelector('[data-testid=affiliate-apply]').click()`);
  check("afiliados: depois de candidatar-se, fica em análise", await waitFor(user.evaluate, `!!document.querySelector('[data-testid=affiliate-pending]')`));

  // Monthly report switch on the site screen (openspec: add-monthly-site-report, 2.4).
  await user.evaluate(`location.hash = '#/site/${created.data.site.domain}'`);
  const repShown = await waitFor(user.evaluate, `!!document.querySelector('[data-testid=report-optin] input')`);
  check("relatório mensal: a opção aparece marcada por padrão", repShown && (await user.evaluate(`document.querySelector('[data-testid=report-optin] input').checked`)) === true);
  await user.evaluate(`document.querySelector('[data-testid=report-optin] input').click()`);
  await sleep(1200);
  const rep = await api(`/api/sites/${created.data.site.domain}/report`, null, login.data.token, "GET");
  check("relatório mensal: desmarcar grava a preferência no servidor", rep.data.enabled === false);

  // WhatsApp share on the site screen (openspec: add-whatsapp-share, 3.2).
  await user.evaluate(`location.hash = '#/site/${created.data.site.domain}'`);
  const shareShown = await waitFor(user.evaluate, `!!document.querySelector('[data-testid=share-open]')`);
  const hrefOf = () => user.evaluate(`document.querySelector('[data-testid=share-open]').getAttribute('href')`);
  const firstHref = (await hrefOf()) || "";
  check("whatsapp: o botão abre wa.me com a mensagem e o endereço do site", shareShown && firstHref.startsWith("https://wa.me/?text=") && decodeURIComponent(firstHref.split("text=")[1]).includes("https://" + created.data.site.domain));
  await user.evaluate(`(() => { const t = document.querySelector('[data-testid=share-message]'); t.value = 'Olá & até já #1'; t.dispatchEvent(new Event('input', { bubbles: true })); return true; })()`);
  await sleep(300);
  const editedHref = await hrefOf();
  check("whatsapp: mensagem editada é codificada sem quebrar o link", decodeURIComponent(editedHref.split("text=")[1]).startsWith("Olá & até já #1") && !editedHref.split("text=")[1].includes("&") && !editedHref.includes("#"));
  check("whatsapp: com indicação ligada, a opção de incluir o link aparece", !!(await user.evaluate(`document.querySelector('[data-testid=share-include-ref]')`)));
  await user.evaluate(`document.querySelector('[data-testid=share-include-ref]').click()`);
  await sleep(300);
  check("whatsapp: ao marcar, a mensagem inclui o link de indicação", decodeURIComponent((await hrefOf()).split("text=")[1]).includes("?ref="));
  await user.evaluate(`document.querySelector('[data-testid=share-on-site]').click()`);
  await sleep(2500);
  const onSite = await api(`/api/sites/${created.data.site.domain}/share`, null, login.data.token, "GET");
  check("whatsapp: ligar o botão no site grava a opção", onSite.data.whatsapp === true);

  // Tracking and per-page SEO on the site screen (openspec: add-tracking-integrations-and-seo, 4).
  await user.evaluate(`location.hash = '#/site/${created.data.site.domain}'`);
  const trackShown = await waitFor(user.evaluate, `!!document.querySelector('[data-testid=tracking] [data-field=gtm]')`);
  const typeInto = (sel, value) => user.evaluate(`(() => { const i = document.querySelector(${JSON.stringify(sel)}); i.value = ${JSON.stringify(value)}; i.dispatchEvent(new Event('input', { bubbles: true })); return true; })()`);
  check("rastreamento: os campos de GTM e Pixel aparecem", trackShown && !!(await user.evaluate(`document.querySelector('[data-testid=tracking] [data-field=pixel]')`)));
  await typeInto("[data-testid=tracking] [data-field=gtm]", "UA-1");
  await user.evaluate(`document.querySelector('[data-testid=tracking-save]').click()`);
  await sleep(1500);
  check("rastreamento: ID inválido é recusado e nada é salvo", (await api(`/api/sites/${created.data.site.domain}/tracking`, null, login.data.token, "GET")).data.tracking.gtm === "");
  await typeInto("[data-testid=tracking] [data-field=gtm]", "gtm-abc1234");
  await user.evaluate(`document.querySelector('[data-testid=tracking-save]').click()`);
  await sleep(2500);
  check("rastreamento: ID válido é salvo em maiúsculas", (await api(`/api/sites/${created.data.site.domain}/tracking`, null, login.data.token, "GET")).data.tracking.gtm === "GTM-ABC1234");
  const seoShown = await waitFor(user.evaluate, `!!document.querySelector('[data-seo-page="index.html"]')`);
  check("SEO: cada página tem campos próprios", seoShown && !!(await user.evaluate(`document.querySelector('[data-seo-page="index.html"] [data-field=title]')`)));
  await typeInto('[data-seo-page="index.html"] [data-field=title]', "Meu salão — Centro");
  check("SEO: o contador e a pré-visualização acompanham o que é digitado", (await user.evaluate(`document.querySelector('[data-seo-page="index.html"] [data-counter=title]').innerText`)).includes("18/70") && (await user.evaluate(`document.querySelector('[data-seo-page="index.html"] [data-preview=google]').innerText`)).includes("Meu salão — Centro"));
  await user.evaluate(`document.querySelector('[data-seo-page="index.html"] [data-field=noindex]').click()`);
  await user.evaluate(`document.querySelector('[data-testid=seo-save]').click()`);
  await sleep(3000);
  const seoSaved = await api(`/api/sites/${created.data.site.domain}/seo/pages`, null, login.data.token, "GET");
  const home = seoSaved.data.pages.find((p) => p.path === "index.html");
  check("SEO: salvar grava título e noindex no servidor", home.override.title === "Meu salão — Centro" && home.noindex === true);

  // The administrator's screen.
  const adm = await openPage();
  await signIn(adm.send, adm.evaluate, admin.data.token, "#/admin-subscriptions");
  const listed = await waitFor(adm.evaluate, `!!document.querySelector('[data-account="${account}"]')`);
  check("assinaturas (admin): lista o usuário com plano e estado", listed && (await adm.evaluate(`document.querySelector('[data-account="${account}"]').innerText`)).includes("em atraso"));
  check("assinaturas (admin): o item aparece no menu", !!(await adm.evaluate(`!!document.querySelector('a[href="#/admin-subscriptions"]')`)));
  await adm.evaluate(`(() => { const s = document.querySelector('select[aria-label=Estado]'); s.value = 'active'; s.dispatchEvent(new Event('change', { bubbles: true })); return true; })()`);
  await sleep(1000);
  check("assinaturas (admin): filtro por estado esconde quem não combina", !(await adm.evaluate(`!!document.querySelector('[data-account="${account}"]')`)));
  await adm.evaluate(`(() => { const s = document.querySelector('select[aria-label=Estado]'); s.value = 'past_due'; s.dispatchEvent(new Event('change', { bubbles: true })); return true; })()`);
  await waitFor(adm.evaluate, `!!document.querySelector('[data-account="${account}"]')`);
  await adm.evaluate(`document.querySelector('[data-account="${account}"] button').click()`);
  const detail = await waitFor(adm.evaluate, `!!document.querySelector('[data-testid=admin-subscription-detail]')`);
  check("assinaturas (admin): detalhe mostra faturas e eventos", detail && (await adm.evaluate(hasText("Eventos recentes"))));
  await adm.evaluate("location.hash = '#/admin-affiliates'");
  const row = await waitFor(adm.evaluate, `!!document.querySelector('[data-affiliate="${account}"] [data-action=approve]')`);
  check("gestão de afiliados: administrador vê a candidatura pendente", row);
  await adm.evaluate(`document.querySelector('[data-affiliate="${account}"] [data-action=approve]').click()`);
  await sleep(1200);
  const approved = (await api("/api/affiliate", null, login.data.token, "GET")).data;
  check("gestão de afiliados: aprovar gera o link do afiliado", approved.status === "approved" && /aff=/.test(approved.link || ""));
  await adm.evaluate("location.hash = '#/admin-subscriptions'");
  await waitFor(adm.evaluate, `!!document.querySelector('[data-account="${account}"]')`);
  await adm.evaluate(`document.querySelector('[data-account="${account}"] button').click()`);
  await waitFor(adm.evaluate, `!!document.querySelector('[data-testid=admin-subscription-detail]')`);
  let dialog = "";
  adm.ws.addEventListener("message", () => {});
  await adm.send("Page.enable");
  await adm.evaluate(`window.confirm = () => true; true`);
  await adm.evaluate(`document.querySelector('[data-testid=admin-cancel]').click()`);
  await sleep(1500);
  const cancelled = (await api("/api/billing/subscription", null, login.data.token, "GET")).data;
  check("assinaturas (admin): cancelar a assinatura reflete no usuário", cancelled.provider === "none" && cancelled.plan !== "pro", JSON.stringify([cancelled.provider, cancelled.plan]));

  const failed = results.filter((r) => !r.ok);
  for (const r of results) console.log((r.ok ? "PASS " : "FAIL ") + r.name + (r.ok ? "" : "  " + r.detail));
  console.log(`${results.length - failed.length}/${results.length} subscription checks passed`);
  process.exit(failed.length ? 1 : 0);
}
main().catch((e) => { console.error(e); process.exit(1); });
