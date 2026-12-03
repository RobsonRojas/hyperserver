// Drives the content editor in headless Chrome (add-site-content-editor, tasks 3.x / 4.3).
const EDGE = process.env.EDGE || "http://127.0.0.1:18502";
const CDP = process.env.CDP || "http://127.0.0.1:9334";
const USER = "ed" + Math.random().toString(36).slice(2, 7);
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
const check = (name, ok, detail = "") => { results.push({ name, ok, detail }); if (process.env.BROWSER_TEST_VERBOSE) console.error((ok ? "ok   " : "FAIL ") + name + (detail ? "  (" + detail + ")" : "")); };
const hasText = (t) => `document.body.innerText.includes(${JSON.stringify(t)})`;
// The editor labels sit right before their input.
const setByLabel = (label, value) => `(() => {
  const l = [...document.querySelectorAll('label')].find(x => x.innerText.trim() === ${JSON.stringify(label)});
  if (!l) return false;
  const input = l.nextElementSibling;
  input.focus();
  input.value = ${JSON.stringify(value)};
  input.dispatchEvent(new Event('input', { bubbles: true }));
  return true;
})()`;
const setColorByLabel = (label, value) => `(() => {
  const l = [...document.querySelectorAll('label')].find(x => x.innerText.trim() === ${JSON.stringify(label)});
  if (!l) return false;
  const input = document.getElementById(l.getAttribute('for'));
  if (!input || input.type !== 'color') return false;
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

  // Runs first, while no editor holds unsaved changes (leaving a dirty editor asks for confirmation).
  // A site whose stored colour is the short form #abc: the picker shows #aabbcc and the form stays clean.
  const shortSite = await api("/api/sites", { name: "Editor Cor Curta", template: "salon" }, token);
  const shortDomain = shortSite.data.site.domain;
  const shortSaved = await api("/api/sites/" + shortDomain + "/content", { version: 1, content: { site: { header: { color: "#abc" } } } }, token, "PUT");
  check("cor curta #abc salva (pré-condição)", shortSaved.status === 200, JSON.stringify(shortSaved.data).slice(0, 100));
  await evaluate(`location.hash = '#/editor/${shortDomain}'`);
  const shortShown = await waitFor(evaluate, `(() => { const i = document.querySelector('input[type=color]'); return !!i && i.value === '#aabbcc'; })()`, 10000);
  check("cor curta aparece expandida no seletor", shortShown);
  check("cor curta não marca alterações ao abrir", !(await evaluate(hasText("Há alterações não salvas"))));

  // A site created by uploading files has no structured content (openspec: fix-content-editor-on-uploaded-sites): the list offers the
  // AI instead of the field editor, and the editor route explains itself instead of showing a "content is not available" banner.
  const uploadedSite = await api("/api/sites/upload", { name: "Editor Upload", files: [{ path: "index.html", content: "<!doctype html><html lang=\"pt-BR\"><head><meta charset=\"utf-8\"><title>Up</title></head><body><main><h1>Enviado</h1></main></body></html>" }] }, token);
  const uploadedDomain = uploadedSite.data.site.domain;
  check("site de upload criado (pré-condição)", uploadedSite.status === 201, JSON.stringify(uploadedSite.data).slice(0, 100));
  await evaluate("location.hash = '#/sites'");
  await waitFor(evaluate, `!!document.querySelector('a[href="#/site/${uploadedDomain}"]')`, 10000);
  const rowLinks = await evaluate(`(() => { const li = [...document.querySelectorAll('li')].find(x => x.innerText.includes(${JSON.stringify(uploadedDomain)})); return li ? [...li.querySelectorAll('a')].map(a => a.innerText.trim()) : null; })()`);
  check("lista: site de upload mostra \"Editar com IA\" e não \"Editar conteúdo\"", Array.isArray(rowLinks) && rowLinks.includes("Editar com IA") && !rowLinks.includes("Editar conteúdo"), JSON.stringify(rowLinks));
  const templateRowLinks = await evaluate(`(() => { const li = [...document.querySelectorAll('li')].find(x => x.innerText.includes(${JSON.stringify(shortDomain)})); return li ? [...li.querySelectorAll('a')].map(a => a.innerText.trim()) : null; })()`);
  check("lista: site de template continua com \"Editar conteúdo\"", Array.isArray(templateRowLinks) && templateRowLinks.includes("Editar conteúdo") && !templateRowLinks.includes("Editar com IA"), JSON.stringify(templateRowLinks));
  await evaluate(`location.hash = '#/editor/${uploadedDomain}'`);
  const explained = await waitFor(evaluate, `!!document.querySelector('[data-testid="editor-unavailable"]')`, 10000);
  check("rota do editor de um site de upload explica e oferece a IA", explained);
  check("rota do editor de um site de upload não mostra faixa de erro", !(await evaluate(hasText("content is not available"))) && !(await evaluate(hasText("no structured content"))));
  check("o link da explicação leva à tela do site", (await evaluate(`document.querySelector('[data-testid="editor-unavailable-ai"]')?.getAttribute('href')`)) === "#/site/" + uploadedDomain);

  // A published real-estate site viewed under /site/<domain>/ (the panel's path prefix) must load its stylesheet and images
  // (openspec: fix-site-asset-urls-under-path-prefix). Done before any editor is dirty, then back to the panel.
  const estate = await api("/api/sites", { name: "Imob UI", template: "real-estate" }, token);
  const estateDomain = estate.data.site.domain;
  await send("Page.navigate", { url: EDGE + "/site/" + estateDomain + "/index.html" });
  await waitFor(evaluate, `document.readyState === 'complete' && document.images.length > 0`, 15000);
  await waitFor(evaluate, `[...document.images].every(i => i.complete)`, 10000);
  const sheetsLoaded = await evaluate(`[...document.styleSheets].some(s => { try { return !!s.href && s.cssRules.length > 0; } catch (e) { return false; } })`);
  check("site publicado sob /site/<dominio>/ aplica o estilo", sheetsLoaded === true);
  const imagesLoaded = await evaluate(`[...document.images].length > 0 && [...document.images].every(i => i.naturalWidth > 0)`);
  check("site publicado mostra as imagens de exemplo", imagesLoaded === true);
  await send("Page.navigate", { url: EDGE + "/site/" + estateDomain + "/imovel/ap-001" });
  await waitFor(evaluate, `document.readyState === 'complete'`, 15000);
  const itemStyled = await evaluate(`document.contentType === 'text/html' && [...document.styleSheets].some(s => { try { return !!s.href && s.cssRules.length > 0; } catch (e) { return false; } })`);
  check("página de imóvel abre como HTML e com estilo", itemStyled === true);
  await send("Page.navigate", { url: EDGE + "/admin/index.html" });
  await waitFor(evaluate, hasText("Meus sites"));

  // Open the editor from the site list / view link, like a user would.
  await evaluate("location.hash = '#/sites'");
  await waitFor(evaluate, `!!document.querySelector('a[href="#/editor/${domain}"]')`);
  await evaluate(`document.querySelector('a[href="#/editor/${domain}"]').click()`);
  const opened = await waitFor(evaluate, hasText("Editar conteúdo") && hasText("Cor do cabeçalho"));
  check("editor abre a partir da lista de sites", opened, `hash=${await evaluate("location.hash")}`);

  // The header colour is a picker (not a text box) showing the site's current colour, and opening changes nothing.
  const pickerInfo = await evaluate(`(() => { const l = [...document.querySelectorAll('label')].find(x => x.innerText.trim() === 'Cor do cabeçalho'); const i = l && document.getElementById(l.getAttribute('for')); return i ? JSON.stringify({ type: i.type, value: i.value }) : ''; })()`);
  const picker = pickerInfo ? JSON.parse(pickerInfo) : {};
  check("cor do cabeçalho é um seletor de cor", picker.type === "color", pickerInfo);
  check("seletor mostra a cor atual do site", /^#[0-9a-f]{6}$/.test(picker.value || ""), pickerInfo);
  check("abrir o editor não marca alterações", !(await evaluate(hasText("Há alterações não salvas"))));

  // Change the header colour and preview: the public page must not change.
  // Opening the editor shows the published site, before any edit (openspec: add-automatic-editor-preview).
  const openedSrc = await evaluate(`(document.querySelector('main iframe, iframe') || {}).getAttribute ? document.querySelector('iframe').getAttribute('src') : ''`);
  check("ao abrir, o iframe mostra o site publicado", typeof openedSrc === "string" && openedSrc.includes("/site/" + domain + "/index.html"), String(openedSrc));
  check("ao abrir, nenhuma pré-visualização foi pedida", !(await evaluate(`performance.getEntriesByType('resource').some(r => r.name.includes('/content/preview'))`)));

  // Editing refreshes the preview on its own: no click on "Pré-visualizar".
  await evaluate(setColorByLabel("Cor do cabeçalho", "#123456"));
  const previewed = await waitFor(evaluate, `!!document.querySelector('iframe[src*="/site-preview/"]')`, 15000);
  check("pré-visualização aparece em iframe sem clicar", previewed);
  const autoState = await waitFor(evaluate, `(document.querySelector('[data-testid=preview-state]') || {}).dataset && document.querySelector('[data-testid=preview-state]').dataset.state === 'ready'`, 15000);
  check("indicador mostra pré-visualização atualizada", autoState);
  // The manual button still refreshes immediately.
  await evaluate(clickButton("Pré-visualizar"));
  const manualOk = await waitFor(evaluate, `document.querySelector('[data-testid=preview-state]').dataset.state === 'ready'`, 15000);
  check("botão Pré-visualizar continua funcionando", manualOk);

  // Rapid typing is coalesced: at most one request at a time and a preview of the final text.
  await evaluate(`performance.clearResourceTimings()`);
  for (let i = 1; i <= 8; i++) {
    await evaluate(setByLabel("Título do site", "Titulo rapido " + i));
    await sleep(40);
  }
  await waitFor(evaluate, `(() => { const f = document.querySelector('iframe'); return !!f && f.src.includes('/site-preview/') && document.querySelector('[data-testid=preview-state]').dataset.state === 'ready'; })()`, 20000);
  const previewRequests = await evaluate(`performance.getEntriesByType('resource').filter(r => r.name.includes('/content/preview')).length`);
  check("digitação rápida não gera um pedido por tecla", previewRequests >= 1 && previewRequests <= 3, "pedidos=" + previewRequests);
  const finalFrame = await evaluate(`document.querySelector('iframe').src`);
  const finalHtml = await (await fetch(finalFrame)).text();
  check("a pré-visualização final mostra o último texto digitado", finalHtml.includes("Titulo rapido 8"));
  await waitFor(evaluate, `(() => { const f = document.querySelector('iframe[src*="/site-preview/"]'); return !!f && f.contentDocument && f.contentDocument.readyState === 'complete'; })()`, 10000);
  const previewStyled = await evaluate(`(() => { const f = document.querySelector('iframe[src*="/site-preview/"]'); const d = f && f.contentDocument; return !!d && [...d.styleSheets].some(s => { try { return !!s.href && s.cssRules.length > 0; } catch (e) { return false; } }); })()`);
  check("pré-visualização aplica o estilo do template", previewStyled === true);
  const publicAfterPreview = await (await fetch(EDGE + "/site/" + domain + "/index.html")).text();
  check("pré-visualização não altera a página pública", publicAfterPreview === originalPage);

  // Save: version 1 -> 2.
  await evaluate(clickButton("Salvar"));
  const saved = await waitFor(evaluate, hasText("Conteúdo salvo (versão 2)"), 15000);
  check("salvar grava a nova versão", saved);
  const publicAfterSave = await (await fetch(EDGE + "/site/" + domain + "/index.html")).text();
  check("página pública mostra a cor salva", publicAfterSave.includes("#123456"));

  // Validation: markup in a menu label is reported on that field and nothing is saved.
  await evaluate(`(() => { const l = [...document.querySelectorAll('label')].find(x => x.innerText.trim() === 'Rótulo'); const input = l.nextElementSibling; input.focus(); input.value = '<b>x</b>'; input.dispatchEvent(new Event('input', { bubbles: true })); return true; })()`);
  // Automatic preview of an invalid field: the error shows on the field, the focus stays, the last good preview stays.
  const frameBefore = await evaluate(`document.querySelector('iframe').src`);
  const autoError = await waitFor(evaluate, hasText("não pode conter '<' ou '>'"), 10000);
  check("campo inválido é apontado sem clicar em nada", autoError);
  const focusKept = await evaluate(`(() => { const a = document.activeElement; return !!a && a.tagName === 'INPUT' && a.value === '<b>x</b>'; })()`);
  check("o foco continua no campo que está sendo digitado", focusKept === true);
  check("a última pré-visualização válida continua visível", (await evaluate(`document.querySelector('iframe').src`)) === frameBefore);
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
