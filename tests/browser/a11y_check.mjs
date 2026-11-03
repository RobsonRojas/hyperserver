// Automated accessibility audit with axe-core (openspec: add-automated-accessibility-checks).
const EDGE = process.env.EDGE || "http://127.0.0.1:18502";
const CDP = process.env.CDP || "http://127.0.0.1:9334";
const USER = "ax" + Math.random().toString(36).slice(2, 7);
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

import { readFileSync } from "node:fs";
const AXE = readFileSync(new URL("./vendor/axe.min.js", import.meta.url), "utf8");
const EXCEPTIONS = JSON.parse(readFileSync(new URL("./a11y_exceptions.json", import.meta.url), "utf8"));
const ADMIN = process.env.BROWSER_ADMIN_USER || "admin", ADMIN_PASS = process.env.BROWSER_ADMIN_PASS || "browser-admin-pass";
const results = [];
const check = (name, ok, detail = "") => { results.push({ name, ok, detail }); if (process.env.BROWSER_TEST_VERBOSE) console.error((ok ? "ok   " : "FAIL ") + name + (detail ? "  (" + detail + ")" : "")); };
const accepted = (rule, label) => EXCEPTIONS.some((e) => e.rule === rule && (!e.page || label.startsWith(e.page)) && e.reason);

async function audit(evaluate, label) {
  await evaluate(`window.__axeDone = false; true`);
  await evaluate(AXE);
  const found = await evaluate(`(async () => {
    const r = await axe.run(document, { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] } });
    return r.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical')
      .map((v) => ({ rule: v.id, impact: v.impact, nodes: v.nodes.slice(0, 2).map((n) => n.target.join(' ')) }));
  })()`);
  for (const v of found || []) {
    check(`${label}: ${v.rule}`, accepted(v.rule, label), `${v.impact} ${v.nodes.join(" | ")}`);
  }
  if (!found || found.length === 0) check(`${label}: sem violações graves`, true);
}

async function main() {
  await api("/api/register", { username: USER, password: PASS, email: USER + "@example.test", consent: true, privacy_accepted: true });
  const login = await loginRetry(USER, PASS);
  const token = login.data.token;
  const admin = await loginRetry(ADMIN, ADMIN_PASS);
  const me = await api("/api/me", null, token, "GET");
  await api("/api/admin/plans", { code: "basico", name: "Basico" }, admin.data.token);
  await api("/api/admin/plans/basico/versions", { price_cents: 1000, currency: "BRL", period_days: 30, limits: {}, features: {} }, admin.data.token);
  await api(`/api/admin/accounts/${me.data.user.id}/subscription`, { plan: "basico" }, admin.data.token);
  const sites = {};
  for (const tpl of ["landing-page", "real-estate", "salon"]) {
    const s = await api("/api/sites", { name: "A11y " + tpl + " " + USER, template: tpl }, token);
    sites[tpl] = s.data.site.domain;
    await api(`/api/sites/${sites[tpl]}/tracking`, { gtm: "GTM-ABC1234", pixel: "1234567890" }, token);
    await api(`/api/sites/${sites[tpl]}/share`, { whatsapp: true }, token);
    await api(`/api/sites/${sites[tpl]}/form`, { enabled: true, fields: ["name", "email", "message"], required: ["name", "email", "message"],
      consent_text: "Concordo em ser contatado.", notify_email: USER + "@example.test", retention_days: 365 }, token, "PUT");
  }
  await sleep(6000);

  const { send, evaluate } = await openPage();
  await send("Network.enable");
  await send("Network.setBlockedURLs", { urls: ["*googletagmanager.com*", "*facebook.net*", "*facebook.com*"] });
  const pages = [
    ["site landing-page", `/site/${sites["landing-page"]}/index.html`], ["site real-estate", `/site/${sites["real-estate"]}/index.html`],
    ["site real-estate imóvel", `/site/${sites["real-estate"]}/imovel/ap-001`], ["site salon", `/site/${sites["salon"]}/index.html`],
    ["plataforma segmentos", `/segmentos/`], ["plataforma segmento", `/segmentos/real-estate/`], ["plataforma guia", `/guias/whatsapp-business/`],
    ["plataforma galeria", `/galeria/`], ["plataforma privacidade", `/privacy`], ["plataforma denúncia", `/abuse/report`],
  ];
  for (const width of [375, 1280]) {
    await send("Emulation.setDeviceMetricsOverride", { width, height: 800, deviceScaleFactor: 1, mobile: width < 768 });
    for (const [label, path] of pages) {
      await send("Page.navigate", { url: EDGE + "/healthz" });
      await evaluate(`try { localStorage.clear() } catch (e) {} true`);
      await send("Page.navigate", { url: EDGE + path });
      await waitFor(evaluate, `document.readyState === 'complete'`);
      await sleep(700);
      await audit(evaluate, `${label} @${width}`);
    }
    // The menu open on a narrow screen, and the panel screens.
    if (width < 768) {
      await send("Page.navigate", { url: EDGE + `/site/${sites["real-estate"]}/index.html` });
      await waitFor(evaluate, `document.readyState === 'complete'`);
      await evaluate(`document.querySelector('nav.site-menu .menu-check').click()`);
      await sleep(300);
      await audit(evaluate, `site real-estate menu aberto @${width}`);
    }
    const panel = await openPage();
    await panel.send("Emulation.setDeviceMetricsOverride", { width, height: 800, deviceScaleFactor: 1, mobile: width < 768 });
    await panel.send("Page.addScriptToEvaluateOnNewDocument", { source: `try { if (location.origin === ${JSON.stringify(EDGE)}) localStorage.setItem('token', ${JSON.stringify(admin.data.token)}); } catch (e) {}` });
    for (const [label, hash] of [["painel dashboard", "#/dashboard"], ["painel meus sites", "#/sites"], ["painel assinatura", "#/subscription"],
                                 ["painel site", `#/site/${sites["real-estate"]}`], ["painel editor", `#/editor/${sites["real-estate"]}`],
                                 ["painel crm", "#/crm"], ["painel assinaturas admin", "#/admin-subscriptions"], ["painel afiliados admin", "#/admin-affiliates"], ["painel revisões", "#/admin-review"]]) {
      await panel.send("Page.navigate", { url: EDGE + "/admin/index.html?a=" + width + Math.random().toString(36).slice(2, 5) + hash });
      await waitFor(panel.evaluate, `document.readyState === 'complete'`);
      await waitFor(panel.evaluate, `!document.body.innerText.includes('Carregando')`, 10000);
      await sleep(1200);
      await audit(panel.evaluate, `${label} @${width}`);
    }
  }
  const failed = results.filter((r) => !r.ok);
  for (const r of failed) console.log("FAIL " + r.name + "  " + r.detail);
  console.log(`${results.length - failed.length}/${results.length} accessibility checks passed`);
  process.exit(failed.length ? 1 : 0);
}
main().catch((e) => { console.error(e); process.exit(1); });
