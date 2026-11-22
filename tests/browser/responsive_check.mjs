// Responsiveness at 320..1920 px and in phone landscape (openspec: add-native-responsive-layouts 5.1, audit-responsive-gaps).
// Writes docs/responsive-audit.md. RESPONSIVE_FULL=0 keeps only the four original portrait widths.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
const HERE = path.dirname(fileURLToPath(import.meta.url));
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
const FULL = process.env.RESPONSIVE_FULL !== "0";
// Each viewport: [label, width, height, mobile]. 640 stands for a 1280 px desktop at 200% zoom.
const VIEWPORTS = (FULL ? [320, 375, 414, 600, 768, 1024, 1280, 1920] : [320, 375, 768, 1280]).map((w) => [String(w), w, 800, w < 768]);
if (FULL) { VIEWPORTS.push(["640 (zoom 200%)", 640, 800, false], ["paisagem 667x375", 667, 375, true], ["paisagem 844x390", 844, 390, true]); }
const EXCEPTIONS = JSON.parse(fs.readFileSync(path.join(HERE, "responsive_exceptions.json"), "utf8"));
const excepted = (kind, what) => (EXCEPTIONS[kind] || []).some((e) => what.includes(e.match));
const ADMIN = process.env.BROWSER_ADMIN_USER || "admin", ADMIN_PASS = process.env.BROWSER_ADMIN_PASS || "browser-admin-pass";

// Measured inside the page. Touch targets: visible controls of the page's own content (not inline text links).
const MEASURE = (selectors) => `(() => {
  const de = document.documentElement;
  const small = [], smallText = [], covered = [], badImg = [];
  const visible = (el) => { const r = el.getBoundingClientRect(), cs = getComputedStyle(el); return !(r.width === 0 || r.height === 0 || cs.visibility === 'hidden' || cs.display === 'none'); };
  const name = (el) => (el.getAttribute('data-testid') || el.id || el.className || el.tagName).toString().slice(0, 40);
  for (const el of document.querySelectorAll(${JSON.stringify(selectors)})) {
    const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    if (r.width === 0 || r.height === 0 || cs.visibility === 'hidden' || cs.display === 'none' || el.type === 'hidden' || el.type === 'checkbox' || el.type === 'radio' || el.type === 'color') continue;
    if (r.height < 43.5) small.push(name(el) + ':' + Math.round(r.height));
  }
  // Body text under 14 px: text nodes of visible elements.
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const seen = new Set();
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const el = n.parentElement;
    if (!el || seen.has(el) || !n.textContent.trim() || ['SCRIPT', 'STYLE', 'NOSCRIPT'].includes(el.tagName) || !visible(el)) continue;
    seen.add(el);
    const fs = parseFloat(getComputedStyle(el).fontSize);
    if (fs < 14) smallText.push(name(el) + ':' + fs + 'px:' + n.textContent.trim().slice(0, 20));
  }
  // Fixed elements covering a control, and fixed elements overlapping each other.
  const fixed = [...document.querySelectorAll('body *')].filter((el) => { const p = getComputedStyle(el).position; return (p === 'fixed' || p === 'sticky') && visible(el); });
  const controls = [...document.querySelectorAll('main a, main button, main input:not([type=hidden]), main select, main textarea, form button')].filter(visible);
  for (const c of controls) {
    c.scrollIntoView({ block: 'center' });
    const r = c.getBoundingClientRect();
    if (r.bottom < 0 || r.top > window.innerHeight) continue;
    const top = document.elementFromPoint(Math.min(Math.max(r.left + r.width / 2, 0), window.innerWidth - 1), Math.min(Math.max(r.top + r.height / 2, 0), window.innerHeight - 1));
    if (top && top !== c && !c.contains(top) && !top.contains(c) && fixed.some((f) => f === top || f.contains(top))) covered.push(name(c) + ' by ' + name(top));
  }
  for (let i = 0; i < fixed.length; i++) for (let j = i + 1; j < fixed.length; j++) {
    if (fixed[i].contains(fixed[j]) || fixed[j].contains(fixed[i])) continue;
    const a = fixed[i].getBoundingClientRect(), b = fixed[j].getBoundingClientRect();
    if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1) covered.push(name(fixed[i]) + ' overlaps ' + name(fixed[j]));
  }
  for (const img of document.images) {
    if (!visible(img) || !img.naturalWidth || getComputedStyle(img).objectFit !== 'fill') continue;
    const nat = img.naturalWidth / img.naturalHeight, shown = img.clientWidth / img.clientHeight;
    if (Math.abs(nat - shown) / nat > 0.02) badImg.push(name(img) + ':' + nat.toFixed(2) + '->' + shown.toFixed(2));
  }
  return { overflow: de.scrollWidth - window.innerWidth, viewport: !!document.querySelector('meta[name=viewport][content*="width=device-width"]'),
    small: small.slice(0, 5), smallText: smallText.slice(0, 5), covered: covered.slice(0, 5), badImg: badImg.slice(0, 5) };
})()`;

async function setWidth(send, width, height = 800, mobile = width < 768) {
  await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile });
}

// The extra measurements, applied the same way to every page and width.
function extra(label, tag, m) {
  const keep = (kind, list) => (list || []).filter((x) => !excepted(kind, label + " " + x));
  const t = m ? keep("text", m.smallText) : [], c = m ? keep("covered", m.covered) : [];
  check(`${label} @${tag}: texto de 14px ou mais`, !!m && t.length === 0, t.join(","));
  check(`${label} @${tag}: nada coberto por elemento fixo`, !!m && c.length === 0, c.join(","));
  check(`${label} @${tag}: imagens mantêm a proporção`, !!m && m.badImg.length === 0, m && m.badImg.join(","));
}


// docs/responsive-audit.md: what was checked and every failure, so fixes are decided from data.
function writeReport(failed) {
  const out = path.join(HERE, "../../docs/responsive-audit.md");
  const pagesChecked = new Set(results.map((r) => r.name.split(" @")[0]));
  const widths = VIEWPORTS.map((v) => v[0]).join(", ");
  const rows = failed.map((r) => { const [what, rest] = [r.name.split(" @")[0], r.name.split(" @")[1] || ""]; const [w, ...c] = rest.split(": "); return `| ${what} | ${w} | ${c.join(": ")} | ${String(r.detail || "").replace(/\|/g, "/")} |`; });
  const text = `# Auditoria de responsividade

Gerado por \`tests/browser/responsive_check.mjs\` (change \`audit-responsive-gaps\`). Não edite à mão.

- Larguras e orientações: ${widths}
- Telas e páginas distintas: ${pagesChecked.size}
- Verificações: ${results.length}, falhas: ${failed.length}
- Limite: Chrome headless único; não substitui um aparelho real.

## Falhas

${failed.length ? "| Página | Largura | Verificação | Medida |\n|---|---|---|---|\n" + rows.join("\n") : "Nenhuma."}

## Como manter

- Rodar: \`ONLY=responsive_check bash tests/browser/run.sh\` (o conjunto completo roda sem \`ONLY\`). \`RESPONSIVE_FULL=0\` mede só 320, 375, 768 e 1280 px.
- **Nova tela do painel:** acrescente \`[nome, "#/rota"]\` ao perfil certo em \`ROLES\` dentro de \`tests/browser/responsive_check.mjs\`. O teste falha para qualquer rota do roteador que não esteja ali.
- **Novo template ou página:** acrescente a página à lista \`pages\` do mesmo arquivo.
- **Exceções:** só em \`tests/browser/responsive_exceptions.json\`, cada uma com \`match\` (trecho do elemento) e o motivo. Prefira corrigir na origem.
- Páginas de marketing (\`/galeria\`, \`/segmentos\`) são geradas pelo edge em \`ai-landing-engine/output/.marketing\`; depois de mudar \`segment_pages.py\`, elas só mudam quando o edge as reconstrói.
`;
  try { fs.writeFileSync(out, text); } catch (e) { console.error("report not written: " + e.message); }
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
  // A site with the CRM form published, so the form is part of what is measured.
  const crmSite = await api("/api/sites", { name: "Resp crm " + USER, template: "salon" }, token);
  sites["crm"] = crmSite.data.site.domain;
  await api(`/api/sites/${sites["crm"]}/crm`, { enabled: true }, token, "PUT");
  await api(`/api/sites/${sites["crm"]}/crm/forms`, { template: "quote", published: true }, token);
  await api(`/api/sites/${sites["crm"]}/share`, { whatsapp: true }, token);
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
    ["site com formulário do CRM", `/site/${sites["crm"]}/index.html`],
    ["plataforma: segmentos", `/segmentos/`], ["plataforma: segmento", `/segmentos/real-estate/`],
    ["plataforma: guia", `/guias/whatsapp-business/`], ["plataforma: galeria", `/galeria/`],
    ["plataforma: privacidade", `/privacy`], ["plataforma: denúncia", `/abuse/report`],
    ["plataforma: moderação", `/admin/moderation.html`], ["plataforma: configurações do site", `/admin/site-settings.html`],
  ];
  for (const [tag, width, height, mobile] of VIEWPORTS) {
    await setWidth(send, width, height, mobile);
    for (const [label, path] of pages) {
      await send("Page.navigate", { url: EDGE + "/healthz" });
      await evaluate(`try { localStorage.clear() } catch (e) {} true`);
      await go(EDGE + path);
      const m = await evaluate(MEASURE(label.startsWith("plataforma") ? ".cta, main button, form button" : SITE_TARGETS));
      check(`${label} @${tag}: sem rolagem horizontal`, m && m.overflow <= 0, m && `excesso ${m.overflow}px`);
      check(`${label} @${tag}: viewport declarado`, m && m.viewport === true);
      check(`${label} @${tag}: alvos de toque de 44px`, m && m.small.length === 0, m && m.small.join(","));
      extra(label, tag, m);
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
  await sleep(400); // the notice recomputes its reserved space on resize
  check("aviso de cookies: o conteúdo continua alcançável (espaço reservado)", await evaluate(`(() => { const n = document.querySelector('[data-site-consent]'); return !n.hidden && parseFloat(document.body.style.paddingBottom || '0') >= n.offsetHeight - 1; })()`));
  check("selo e botão do WhatsApp estão presentes", (await evaluate(`!!document.querySelector('.ss-badge') && !!document.querySelector('.ss-share')`)) === true);
  const cols = async (w) => { await setWidth(send, w); await sleep(200); return evaluate(`getComputedStyle(document.querySelector('.grid')).gridTemplateColumns.split(' ').length`); };
  const c320 = await cols(320), c1280 = await cols(1280);
  check("grade de imóveis: 1 coluna em 320 px e mais colunas em 1280 px", c320 === 1 && c1280 > 1, `${c320} -> ${c1280}`);

  // ---- Panel: every screen, for the owner, the administrator and a visitor without a session ----
  const panelTargets = "header button, nav#main-nav a, main button, main select, main input:not([type=hidden])";
  const d = sites["real-estate"], crmDomain = sites["crm"];
  const ROLES = {
    owner: { token, screens: [["dashboard", "#/dashboard"], ["meus sites", "#/sites"], ["criar site", "#/sites/create"], ["minha assinatura", "#/subscription"],
      ["site", `#/site/${d}`], ["editor", `#/editor/${d}`], ["crm", "#/crm"], ["crm do site", `#/crm/${crmDomain}`], ["indicações", "#/referrals"],
      ["afiliado", "#/affiliate"], ["lgpd", "#/lgpd"], ["perfil", "#/profile"], ["senha", "#/password"]] },
    admin: { token: admin.data.token, screens: [["assinaturas", "#/admin-subscriptions"], ["afiliados", "#/admin-affiliates"], ["revisão", "#/admin-review"], ["crm", "#/crm"]] },
    anon: { token: null, screens: [["login", "#/login"], ["cadastro", "#/register"], ["recuperar senha", "#/forgot"]] },
  };
  // A route added to the router without a screen in this list fails the check, unless it is excepted with a reason.
  const html = fs.readFileSync(path.join(HERE, "../../admin-panel/index.html"), "utf8");
  const routerHeads = new Set([...html.matchAll(/head === '([a-z-]+)'/g)].map((x) => x[1]));
  routerHeads.add("create");
  const covered = new Set(Object.values(ROLES).flatMap((r) => r.screens.flatMap(([, h]) => { const parts = h.replace(/^#\//, "").split("/"); return [parts[0], parts[parts.length - 1]]; })));
  for (const h of routerHeads) check(`painel: a rota "${h}" está na lista verificada`, covered.has(h) || (EXCEPTIONS.routes || []).some((e) => e.match === h), "adicione a tela a ROLES ou a responsive_exceptions.json");

  const navState = (user) => user.evaluate(`getComputedStyle(document.getElementById('main-nav')).display`);
  for (const [role, cfg] of Object.entries(ROLES)) {
    const user = await openPage();
    if (!cfg.token) { await user.send("Page.navigate", { url: EDGE + "/healthz" }); await user.evaluate(`try { localStorage.clear() } catch (e) {} true`); }
    if (cfg.token) await user.send("Page.addScriptToEvaluateOnNewDocument", { source: `try { if (location.origin === ${JSON.stringify(EDGE)}) localStorage.setItem('token', ${JSON.stringify(cfg.token)}); } catch (e) {}` });
    for (const [tag, width, height, mobile] of VIEWPORTS) {
      await user.send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile });
      for (const [name, hash] of cfg.screens) {
        const label = `painel ${role}: ${name}`;
        await user.send("Page.navigate", { url: EDGE + "/admin/index.html?w=" + width + Math.random().toString(36).slice(2, 6) + hash });
        await waitFor(user.evaluate, `document.readyState === 'complete'`);
        await waitFor(user.evaluate, `!document.body.innerText.includes('Carregando')`, 10000);
        await sleep(700);
        const m = await user.evaluate(MEASURE(panelTargets));
        check(`${label} @${tag}: sem rolagem horizontal`, m && m.overflow <= 0, m && `excesso ${m.overflow}px`);
        check(`${label} @${tag}: viewport declarado`, m && m.viewport === true);
        if (width <= 768) check(`${label} @${tag}: alvos de toque de 44px`, m && m.small.length === 0, m && m.small.join(","));
        extra(label, tag, m);
      }
      if (cfg.token) {
        await user.send("Page.navigate", { url: EDGE + "/admin/index.html?n=" + width + Math.random().toString(36).slice(2, 6) + "#/dashboard" });
        await waitFor(user.evaluate, `!!document.getElementById('main-nav')`);
        await sleep(600);
        if (width < 768) {
          check(`painel ${role} @${tag}: navegação recolhida até tocar em Menu`, (await navState(user)) === "none");
          await user.evaluate(`document.querySelector('[data-testid=nav-toggle]').click()`);
          await sleep(300);
          check(`painel ${role} @${tag}: o menu abre`, (await navState(user)) === "flex" && (await user.evaluate(`document.querySelector('[data-testid=nav-toggle]').getAttribute('aria-expanded')`)) === "true");
        } else {
          check(`painel ${role} @${tag}: navegação visível sem botão`, (await navState(user)) === "flex");
        }
      }
    }
    // Wide tables scroll in their own container, not in the page.
    if (role === "admin") {
      await user.send("Emulation.setDeviceMetricsOverride", { width: 320, height: 800, deviceScaleFactor: 1, mobile: true });
      for (const hash of ["#/admin-subscriptions", "#/admin-affiliates"]) {
        await user.send("Page.navigate", { url: EDGE + "/admin/index.html?a=" + Math.random().toString(36).slice(2, 6) + hash });
        await waitFor(user.evaluate, `document.readyState === 'complete'`);
        await sleep(1500);
        const m = await user.evaluate(MEASURE("main button"));
        check(`painel admin ${hash} @320: a tabela rola no contêiner, não na página`, m && m.overflow <= 0 && (await user.evaluate(`!!document.querySelector('main .overflow-x-auto table')`)), m && `excesso ${m.overflow}px`);
      }
    }
  }


  const failed = results.filter((r) => !r.ok);
  for (const r of results) if (!r.ok) console.log("FAIL " + r.name + "  " + r.detail);
  writeReport(failed);
  console.log(`${results.length - failed.length}/${results.length} responsive checks passed`);
  process.exit(failed.length ? 1 : 0);
}
main().catch((e) => { console.error(e); process.exit(1); });
