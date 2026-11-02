// Responsiveness at 320, 375, 768 and 1280 px (openspec: add-native-responsive-layouts, 5.1).
const EDGE = process.env.EDGE || "http://127.0.0.1:18502";
const CDP = process.env.CDP || "http://127.0.0.1:9334";
const USER = "rs" + Math.random().toString(36).slice(2, 7);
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
const WIDTHS = [320, 375, 768, 1280];
const ADMIN = process.env.BROWSER_ADMIN_USER || "admin", ADMIN_PASS = process.env.BROWSER_ADMIN_PASS || "browser-admin-pass";

// Measured inside the page. Touch targets: visible controls of the page's own content (not inline text links).
const MEASURE = (selectors) => `(() => {
  const de = document.documentElement;
  const small = [];
  for (const el of document.querySelectorAll(${JSON.stringify(selectors)})) {
    const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    if (r.width === 0 || r.height === 0 || cs.visibility === 'hidden' || cs.display === 'none' || el.type === 'hidden' || el.type === 'checkbox' || el.type === 'radio' || el.type === 'color') continue;
    if (r.height < 43.5) small.push((el.getAttribute('data-testid') || el.className || el.tagName).toString().slice(0, 40) + ':' + Math.round(r.height));
  }
  return { overflow: de.scrollWidth - window.innerWidth, viewport: !!document.querySelector('meta[name=viewport][content*="width=device-width"]'), small: small.slice(0, 5) };
})()`;

async function setWidth(send, width) {
  await send("Emulation.setDeviceMetricsOverride", { width, height: 800, deviceScaleFactor: 1, mobile: width < 768 });
}

async function main() {
  await api("/api/register", { username: USER, password: PASS, email: USER + "@example.test", consent: true, privacy_accepted: true });
  const login = await loginRetry(USER, PASS);
  const token = login.data.token;
  const admin = await loginRetry(ADMIN, ADMIN_PASS);
  const me = await api("/api/me", null, token, "GET");
  // A plan without badge removal, so the badge is part of the pages measured.
  await api("/api/admin/plans", { code: "basico", name: "Basico" }, admin.data.token);
  await api("/api/admin/plans/basico/versions", { price_cents: 1000, currency: "BRL", period_days: 30, limits: {}, features: {} }, admin.data.token);
  await api(`/api/admin/accounts/${me.data.user.id}/subscription`, { plan: "basico" }, admin.data.token);

  const sites = {};
  for (const tpl of ["landing-page", "real-estate", "salon"]) {
    const s = await api("/api/sites", { name: "Resp " + tpl + " " + USER, template: tpl }, token);
    sites[tpl] = s.data.site.domain;
    await api(`/api/sites/${sites[tpl]}/tracking`, { gtm: "GTM-ABC1234", pixel: "1234567890" }, token);
    await api(`/api/sites/${sites[tpl]}/share`, { whatsapp: true }, token);
    await api(`/api/sites/${sites[tpl]}/form`, { enabled: true, fields: ["name", "email", "message"], required: ["name", "email", "message"],
      consent_text: "Concordo em ser contatado.", notify_email: USER + "@example.test", retention_days: 365 }, token, "PUT");
  }
  // The badge is queued by the plan change and applied by a runner; give it a moment.
  await sleep(6000);

  const { ws, send, evaluate } = await openPage();
  await send("Network.enable");
  await send("Network.setBlockedURLs", { urls: ["*googletagmanager.com*", "*facebook.net*", "*facebook.com*"] });
  const go = async (url, ready) => { await send("Page.navigate", { url }); await waitFor(evaluate, `document.readyState === 'complete'`); if (ready) await waitFor(evaluate, ready, 10000); await sleep(500); };
  const SITE_TARGETS = "nav.site-menu .menu-button, nav.site-menu a, main button, main input:not([type=hidden]), main select, main textarea, .ss-share a, .ss-badge a, .ss-consent button";

  // ---- Generated sites and public pages: no script needed, so fresh storage on every visit ----
  const pages = [
    ["site landing-page: início", `/site/${sites["landing-page"]}/index.html`],
    ["site real-estate: início", `/site/${sites["real-estate"]}/index.html`],
    ["site real-estate: imóvel", `/site/${sites["real-estate"]}/imovel/ap-001`],
    ["site salon: início", `/site/${sites["salon"]}/index.html`],
    ["plataforma: segmentos", `/segmentos/`], ["plataforma: segmento", `/segmentos/real-estate/`],
    ["plataforma: guia", `/guias/whatsapp-business/`], ["plataforma: galeria", `/galeria/`],
    ["plataforma: privacidade", `/privacy`], ["plataforma: denúncia", `/abuse/report`],
    ["plataforma: moderação", `/admin/moderation.html`], ["plataforma: configurações do site", `/admin/site-settings.html`],
  ];
  for (const width of WIDTHS) {
    await setWidth(send, width);
    for (const [label, path] of pages) {
      await send("Page.navigate", { url: EDGE + "/healthz" });
      await evaluate(`try { localStorage.clear() } catch (e) {} true`);
      await go(EDGE + path);
      const m = await evaluate(MEASURE(label.startsWith("plataforma") ? ".cta, main button, form button" : SITE_TARGETS));
      check(`${label} @${width}: sem rolagem horizontal`, m && m.overflow <= 0, m && `excesso ${m.overflow}px`);
      check(`${label} @${width}: viewport declarado`, m && m.viewport === true);
      check(`${label} @${width}: alvos de toque de 44px`, m && m.small.length === 0, m && m.small.join(","));
    }
  }

  // Site details: the menu, the notice and the badge on the narrowest screen.
  await setWidth(send, 320);
  await send("Page.navigate", { url: EDGE + "/healthz" });
  await evaluate(`try { localStorage.clear() } catch (e) {} true`);
  await go(EDGE + `/site/${sites["real-estate"]}/index.html`);
  const menuClosed = await evaluate(`(() => { const ul = document.querySelector('nav.site-menu > ul'); return getComputedStyle(ul).display === 'none'; })()`);
  check("menu: recolhido em 320 px", menuClosed === true);
  await evaluate(`document.querySelector('nav.site-menu .menu-check').click()`);
  check("menu: abre com o controle, sem script", (await evaluate(`getComputedStyle(document.querySelector('nav.site-menu > ul')).display`)) === "flex");
  await evaluate(`document.querySelector('nav.site-menu .menu-check').click()`);
  await setWidth(send, 1280);
  check("menu: aberto como lista em 1280 px, sem botão", (await evaluate(`getComputedStyle(document.querySelector('nav.site-menu > ul')).display`)) === "flex" && (await evaluate(`getComputedStyle(document.querySelector('nav.site-menu .menu-button')).display`)) === "none");
  await setWidth(send, 320);
  check("aviso de cookies: o conteúdo continua alcançável (espaço reservado)", await evaluate(`(() => { const n = document.querySelector('[data-site-consent]'); return !n.hidden && parseFloat(document.body.style.paddingBottom || '0') >= n.offsetHeight - 1; })()`));
  check("selo e botão do WhatsApp estão presentes", (await evaluate(`!!document.querySelector('.ss-badge') && !!document.querySelector('.ss-share')`)) === true);
  const cols = async (w) => { await setWidth(send, w); await sleep(200); return evaluate(`getComputedStyle(document.querySelector('.grid')).gridTemplateColumns.split(' ').length`); };
  const c320 = await cols(320), c1280 = await cols(1280);
  check("grade de imóveis: 1 coluna em 320 px e mais colunas em 1280 px", c320 === 1 && c1280 > 1, `${c320} -> ${c1280}`);

  // ---- Panel ----
  const panelTargets = "header button, nav#main-nav a, main button, main select, main input:not([type=hidden])";
  const panel = [["painel: dashboard", "#/dashboard"], ["painel: meus sites", "#/sites"], ["painel: minha assinatura", "#/subscription"],
                 ["painel: site", `#/site/${sites["real-estate"]}`], ["painel: editor", `#/editor/${sites["real-estate"]}`]];
  for (const width of WIDTHS) {
    await setWidth(send, width);
    const user = await openPage();
    await user.send("Emulation.setDeviceMetricsOverride", { width, height: 800, deviceScaleFactor: 1, mobile: width < 768 });
    await user.send("Page.addScriptToEvaluateOnNewDocument", { source: `try { if (location.origin === ${JSON.stringify(EDGE)}) localStorage.setItem('token', ${JSON.stringify(token)}); } catch (e) {}` });
    for (const [label, hash] of panel) {
      await user.send("Page.navigate", { url: EDGE + "/admin/index.html?w=" + width + Math.random().toString(36).slice(2, 5) + hash });
      await waitFor(user.evaluate, `document.readyState === 'complete'`);
      await waitFor(user.evaluate, `!document.body.innerText.includes('Carregando')`, 10000);
      await sleep(900);
      const m = await user.evaluate(MEASURE(panelTargets + ", nav#main-nav a"));
      check(`${label} @${width}: sem rolagem horizontal`, m && m.overflow <= 0, m && `excesso ${m.overflow}px`);
      if (width <= 768) check(`${label} @${width}: alvos de toque de 44px`, m && m.small.length === 0, m && m.small.join(","));
    }
    if (width < 768) {
      await user.send("Page.navigate", { url: EDGE + "/admin/index.html?n=" + width + "#/dashboard" });
      await waitFor(user.evaluate, `!!document.querySelector('[data-testid=nav-toggle]')`);
      await sleep(500);
      check(`painel @${width}: navegação recolhida até tocar em Menu`, (await user.evaluate(`getComputedStyle(document.getElementById('main-nav')).display`)) === "none");
      await user.evaluate(`document.querySelector('[data-testid=nav-toggle]').click()`);
      await sleep(300);
      check(`painel @${width}: o menu abre`, (await user.evaluate(`getComputedStyle(document.getElementById('main-nav')).display`)) === "flex" && (await user.evaluate(`document.querySelector('[data-testid=nav-toggle]').getAttribute('aria-expanded')`)) === "true");
    } else {
      await user.send("Page.navigate", { url: EDGE + "/admin/index.html?n=" + width + "#/dashboard" });
      await sleep(1200);
      check(`painel @${width}: navegação visível sem botão`, (await user.evaluate(`getComputedStyle(document.getElementById('main-nav')).display`)) === "flex");
    }
    // Wide tables scroll in their own container.
    if (width <= 375) {
      await user.send("Page.navigate", { url: EDGE + "/admin/index.html?t=" + width + "#/admin-subscriptions" });
      await sleep(1500);
    }
  }

  // The admin table screens, once, at 320 px.
  await setWidth(send, 320);
  const adm = await openPage();
  await adm.send("Emulation.setDeviceMetricsOverride", { width: 320, height: 800, deviceScaleFactor: 1, mobile: true });
  await adm.send("Page.addScriptToEvaluateOnNewDocument", { source: `try { if (location.origin === ${JSON.stringify(EDGE)}) localStorage.setItem('token', ${JSON.stringify(admin.data.token)}); } catch (e) {} ` });
  for (const hash of ["#/admin-subscriptions", "#/admin-affiliates"]) {
    await adm.send("Page.navigate", { url: EDGE + "/admin/index.html?a=" + Math.random().toString(36).slice(2, 5) + hash });
    await waitFor(adm.evaluate, `document.readyState === 'complete'`);
    await sleep(2000);
    const m = await adm.evaluate(MEASURE("main button"));
    check(`painel admin ${hash} @320: a tabela rola no contêiner, não na página`, m && m.overflow <= 0 && (await adm.evaluate(`!!document.querySelector('main .overflow-x-auto table')`)), m && `excesso ${m.overflow}px`);
  }

  const failed = results.filter((r) => !r.ok);
  for (const r of results) if (!r.ok) console.log("FAIL " + r.name + "  " + r.detail);
  console.log(`${results.length - failed.length}/${results.length} responsive checks passed`);
  process.exit(failed.length ? 1 : 0);
}
main().catch((e) => { console.error(e); process.exit(1); });
