// Drives the signature button in headless Chrome (DevTools protocol, Node's built-in WebSocket, no packages).
// Usage: node esign_driver.js <chrome> <page url> <scenario json>
// The signing host is faked: any https://app.zapsign.example/ request is answered by the driver, so "the assignment
// opened the signer" is observable without a network. Prints one JSON object; exits 1 on a timeout.
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const [chrome, pageUrl, scenarioText] = process.argv.slice(2);
const scenario = JSON.parse(scenarioText);
const profile = fs.mkdtempSync(path.join(os.tmpdir(), "esign-chrome-"));
const proc = spawn(chrome, ["--headless=new", "--no-sandbox", "--disable-gpu", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "about:blank"],
                   { stdio: ["ignore", "ignore", "pipe"] });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const done = (code, value) => {
  if (value !== undefined) console.log(JSON.stringify(value));
  try { proc.kill("SIGKILL"); } catch (e) { /* gone */ }
  try { fs.rmSync(profile, { recursive: true, force: true }); } catch (e) { /* busy */ }
  process.exit(code);
};
setTimeout(() => { console.error("driver timeout"); done(1); }, 60000);

function wsUrl() {
  return new Promise((resolve) => {
    let buf = "";
    proc.stderr.on("data", (d) => { buf += d; const m = buf.match(/DevTools listening on (ws:\/\/\S+)/); if (m) resolve(m[1]); });
  });
}

(async () => {
  const browserWs = await wsUrl();
  const port = new URL(browserWs).port;
  const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
  const page = targets.find((t) => t.type === "page");
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((r) => ws.addEventListener("open", r));
  let id = 0;
  const pending = new Map();
  const errors = [];
  const api = [];       // calls the page made to /api/esign/
  const opened = [];    // navigations to the (faked) signing host
  let send;
  ws.addEventListener("message", (event) => {
    const msg = JSON.parse(event.data);
    if (msg.id && pending.has(msg.id)) { pending.get(msg.id)(msg); pending.delete(msg.id); }
    if (msg.method === "Runtime.exceptionThrown") errors.push(msg.params.exceptionDetails.text + " " + ((msg.params.exceptionDetails.exception || {}).description || ""));
    if (msg.method === "Network.requestWillBeSent" && msg.params.request.url.includes("/api/esign/")) {
      api.push(msg.params.request.method + " " + new URL(msg.params.request.url).pathname.replace(/^.*\/api\/esign\/[^/]+/, ""));
    }
    if (msg.method === "Fetch.requestPaused") {
      const url = msg.params.request.url;
      if (url.startsWith("https://app.zapsign.example/") || url.startsWith("https://assina.ae/") || url.startsWith("https://demo.docusign.net/")) {
        if (msg.params.resourceType === "Document") opened.push(url);  // not the favicon the browser asks for next
        send("Fetch.fulfillRequest", { requestId: msg.params.requestId, responseCode: 200, responseHeaders: [{ name: "Content-Type", value: "text/html" }],
                                       body: Buffer.from("<html><body id=signer>signer opened</body></html>").toString("base64") });
      } else if (url.startsWith("https://cdnjs.cloudflare.com/") && scenario.cdn_stubs) {
        // The real page loads JSZip and pdf.js from a CDN. Offline, JSZip is replaced by one that hands back a real Word file the test built.
        const js = url.includes("jszip") && scenario.jszip_path
          ? fs.readFileSync(scenario.jszip_path, "utf8")
          : url.includes("jszip")
          ? "window.JSZip={loadAsync:async function(){var x='<w:t>{{NOME}}</w:t>';return{file:function(n,d){if(d===undefined)return{async:async function(){return x}};x=d},generateAsync:async function(o){var b=atob(" + JSON.stringify(scenario.docx_b64) + "),a=new Uint8Array(b.length);for(var i=0;i<b.length;i++)a[i]=b.charCodeAt(i);return new Blob([a],{type:o.mimeType})}}}};"
          : "window.pdfjsLib={GlobalWorkerOptions:{},getDocument:function(){throw new Error('not in this test')}};";
        send("Fetch.fulfillRequest", { requestId: msg.params.requestId, responseCode: 200, responseHeaders: [{ name: "Content-Type", value: "application/javascript" }],
                                       body: Buffer.from(js).toString("base64") });
      } else if (url.startsWith("https://sandbox.d4sign.com.br/")) {
        // D4Sign's signing page, replaced by one that tells its parent "signed" (what the real page posts when the signer finishes).
        const page = "<html><body>d4sign<script>setTimeout(function () { parent.postMessage('signed', '*'); }, 300);</script></body></html>";
        send("Fetch.fulfillRequest", { requestId: msg.params.requestId, responseCode: 200, responseHeaders: [{ name: "Content-Type", value: "text/html" }],
                                       body: Buffer.from(page).toString("base64") });
      } else if (url.startsWith("https://cdn-public-library.clicksign.com/")) {
        // The embedded widget's script, replaced by a recorder: the test only needs to see how the page drives it.
        const script = "window.Clicksign = function (id) { window.__cs = { id: id, events: [] }; window.__csw = this; };" +
          "Clicksign.prototype.on = function (ev, cb) { window.__cs.events.push(ev); this.cb = cb; };" +
          "Clicksign.prototype.mount = function (target) { window.__cs.mounted = target; window.__cs.endpoint = this.endpoint; window.__cs.origin = this.origin; };";
        send("Fetch.fulfillRequest", { requestId: msg.params.requestId, responseCode: 200, responseHeaders: [{ name: "Content-Type", value: "application/javascript" }],
                                       body: Buffer.from(script).toString("base64") });
      } else {
        send("Fetch.continueRequest", { requestId: msg.params.requestId });
      }
    }
  });
  send = (method, params = {}) => new Promise((resolve) => { const n = ++id; pending.set(n, resolve); ws.send(JSON.stringify({ id: n, method, params })); });
  const evaluate = async (expression) => {
    const res = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (res.result.exceptionDetails) throw new Error("evaluate failed: " + JSON.stringify(res.result.exceptionDetails).slice(0, 400));
    return res.result.result.value;
  };
  const waitFor = async (expression, label, ms = 15000) => {
    const end = Date.now() + ms;
    while (Date.now() < end) { try { if (await evaluate(expression)) return true; } catch (e) { /* navigating */ } await sleep(150); }
    const seen = await evaluate("location.href + ' | ' + document.body.innerText.slice(0, 300).replace(/\\s+/g, ' ')").catch(() => "(page not readable)");
    throw new Error("timeout waiting for " + label + "; page shows: " + seen);
  };
  await send("Runtime.enable");
  await send("Page.enable");
  await send("Network.enable");
  if (scenario.real_provider) { scenario.cdn_stubs = false; }
  await send("Fetch.enable", { patterns: [{ urlPattern: "https://app.zapsign.example/*" }, { urlPattern: "https://assina.ae/*" }, { urlPattern: "https://demo.docusign.net/*" }, { urlPattern: "https://cdn-public-library.clicksign.com/*" }, { urlPattern: "https://sandbox.d4sign.com.br/*" }, { urlPattern: "https://cdnjs.cloudflare.com/*" }] });
  await send("Page.navigate", { url: pageUrl });
  await waitFor("document.readyState === 'complete'", "page load");
  const out = { steps: {} };

  if (scenario.expect === "page_redirect") {
    // The page that signs its own procuração: fill the form of one kind of client, read the preview, press the page's own button, and see where
    // the browser goes (the provider's signing page is faked, so a navigation to it is observable).
    const BTN = scenario.button_id || "sign", STATUS = scenario.status_id || "sst", PREVIEW = scenario.preview_id || "pv";
    if (scenario.mode === "wire") await waitFor(`!!document.getElementById(${JSON.stringify(BTN)})`, "the wired page");
    else if (scenario.mode !== "template") await evaluate(`document.getElementById(${JSON.stringify(scenario.mode === "pj" ? "mpj" : "mpf")}).click(), true`);
    else await waitFor("!!document.getElementById('esign-send')", "the generated form");
    // Steps a person does before the form is filled: choose a file, tick a box, type (trusted keystrokes), wait, and note what the page shows.
    for (const st of scenario.pre_steps || []) {
      if (st.op === "upload") {
        const root = await send("DOM.getDocument", {});
        const node = await send("DOM.querySelector", { nodeId: root.result.root.nodeId, selector: st.selector });
        await send("DOM.setFileInputFiles", { nodeId: node.result.nodeId, files: [st.file] });
      } else if (st.op === "click") {
        await evaluate(`(() => { const e = document.querySelector(${JSON.stringify(st.selector)}); e.click(); return true; })()`);
      } else if (st.op === "type") {
        await evaluate(`(() => { const e = document.querySelector(${JSON.stringify(st.selector)}); e.focus(); e.select && e.select(); return true; })()`);
        await send("Input.insertText", { text: st.text });
      } else if (st.op === "wait") {
        await waitFor(st.expr, st.expr);
      } else if (st.op === "snapshot") {
        out.steps[st.key] = await evaluate(st.expr);
      }
      await sleep(st.pause || 150);
    }
    for (const k of scenario.pre_clicks || []) { await evaluate(`(() => { const e = document.querySelector(${JSON.stringify(k)}); e.click(); e.dispatchEvent(new Event('change', { bubbles: true })); return true; })()`); await sleep(100); }
    for (const [id, value] of Object.entries(scenario.page_values)) {
      await evaluate(`(() => { const e = document.getElementById(${JSON.stringify(id)}); e.value = ${JSON.stringify(value)}; e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); return true; })()`);
    }
    for (const [id, file] of Object.entries(scenario.upload_files || {})) {   // files chosen the way a person does: through the file input
      const root = await send("DOM.getDocument", {});
      const node = await send("DOM.querySelector", { nodeId: root.result.root.nodeId, selector: id.startsWith("[") ? id : "#" + id });
      await send("DOM.setFileInputFiles", { nodeId: node.result.nodeId, files: [file] });
    }
    const shot = async (name) => {
      if (!scenario.screenshot_dir) return;
      try { const r = await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: false });
            fs.writeFileSync(path.join(scenario.screenshot_dir, name), Buffer.from(r.result.data, "base64")); } catch (e) { /* page gone */ }
    };
    await evaluate(`document.getElementById(${JSON.stringify(PREVIEW)}).scrollIntoView({block: 'center'})`);
    await sleep(300);
    await shot("1-formulario-e-previa.png");
    out.steps.preview_text = await evaluate(`document.getElementById(${JSON.stringify(PREVIEW)}).innerText`);
    out.steps.preview_missing = await evaluate("Array.from(document.querySelectorAll('#pv .miss')).map(e => e.textContent)");
    out.steps.platform_button_shown = await evaluate("Array.from(document.querySelectorAll('.esign-btn, [data-esign-open], [data-esign-button]')).some(e => e.getClientRects().length > 0)");
    out.steps.sign_domain = await evaluate("typeof ESIGN_DOMAIN === 'string' ? ESIGN_DOMAIN : null");
    if (scenario.no_click) { out.errors = errors; out.api = api; out.opened = opened; return done(0, out); }
    await evaluate(`document.getElementById(${JSON.stringify(BTN)}).scrollIntoView({block: 'center'})`);
    await sleep(200);
    await shot("2-antes-do-clique.png");
    await evaluate(`document.getElementById(${JSON.stringify(BTN)}).click(), true`);
    const end = Date.now() + (scenario.real_provider ? 60000 : 20000);
    const isProviderPage = () => scenario.real_provider ? evaluate("location.hostname").then((h) => /zapsign/.test(h), () => false) : Promise.resolve(opened.length > 0);
    while (Date.now() < end && !(await isProviderPage())) {
      try { if (/Não foi possível|Sem conexão|não está disponível|Faltam/.test(await evaluate(`document.getElementById(${JSON.stringify(STATUS)}).textContent`))) break; } catch (e) { /* navigating */ }
      await sleep(150);
    }
    await sleep(scenario.real_provider ? 6000 : 300);   // the real provider's page needs a moment to draw
    await shot("3-pagina-do-provedor.png");
    out.steps.landed = await evaluate("location.href").catch(() => "(navigated)");
    out.steps.landed_title = await evaluate("document.title").catch(() => "");
    out.steps.landed_text = await evaluate("document.body ? document.body.innerText.slice(0, 600) : ''").catch(() => "");
    out.steps.status_class = await evaluate(`document.getElementById(${JSON.stringify(STATUS)}) ? document.getElementById(${JSON.stringify(STATUS)}).className : ''`).catch(() => "");
    out.steps.status_text = await evaluate(`document.getElementById(${JSON.stringify(STATUS)}) ? document.getElementById(${JSON.stringify(STATUS)}).textContent : ''`).catch(() => "");
    out.errors = errors; out.api = api; out.opened = opened;
    return done(0, out);
  }
  if (scenario.expect === "page_document") {
    // The site's OWN button and form (the real Desmultado page): the page builds its Word file and posts it to the platform's address.
    await evaluate("document.getElementById('mpf').click(), true");
    for (const [id, value] of Object.entries(scenario.page_values)) {
      await evaluate(`(() => { const e = document.getElementById(${JSON.stringify(id)}); e.value = ${JSON.stringify(value)}; e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); return true; })()`);
    }
    await evaluate("document.getElementById('sign').click(), true");
    await waitFor("!document.getElementById('done').hidden || /Faltam|Não foi possível/.test(document.getElementById('sst').textContent)", "the page's answer", 20000);
    out.steps.done_visible = await evaluate("!document.getElementById('done').hidden");
    out.steps.status_text = await evaluate("document.getElementById('sst').textContent");
    out.steps.link_visible = await evaluate("!document.getElementById('slink').hidden");
    out.steps.link_href = await evaluate("document.getElementById('slink').href");
    out.steps.demo_note_visible = await evaluate("!document.getElementById('demo').hidden");
    out.errors = errors; out.api = api; out.opened = opened;
    return done(0, out);
  }
  const OPEN = scenario.open_selector || "[data-esign-open]";   // an owner's own button (data-esign-trigger) can be the one that opens it
  out.steps.has_button = await evaluate(`!!document.querySelector(${JSON.stringify(OPEN)})`);
  out.steps.platform_button = await evaluate("!!document.querySelector('[data-esign-open]')");
  out.steps.unavailable = await evaluate("!!document.querySelector('[data-esign-unavailable]')");
  if (!out.steps.has_button) { out.errors = errors; out.api = api; out.opened = opened; return done(0, out); }

  out.steps.form_hidden_at_start = await evaluate("document.querySelector('[data-esign-form]').hidden");
  if (scenario.page_fields) {
    for (const [sel, value] of Object.entries(scenario.page_fields)) await evaluate(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); e.value = ${JSON.stringify(value)}; return true; })()`);
  }
  await evaluate(`document.querySelector(${JSON.stringify(OPEN)}).click(), true`);
  out.steps.form_visible_after_click = await evaluate("!document.querySelector('[data-esign-form]').hidden");
  if (scenario.page_fields) {   // values typed in the owner's own form before opening, and what the signature form shows after
    out.steps.prefilled = await evaluate("({ name: document.querySelector('[data-esign-form]').elements.name.value, email: document.querySelector('[data-esign-form]').elements.email.value })");
  }
  out.steps.expanded = await evaluate(`document.querySelector(${JSON.stringify(OPEN)}).getAttribute('aria-expanded')`);

  if (scenario.no_submit) { out.errors = errors; out.api = api; out.opened = opened; return done(0, out); }   // only looking at the form: no request is left pending

  const fill = `(() => { const f = document.querySelector('[data-esign-form]');
    f.elements.name.value = ${JSON.stringify(scenario.name || "")}; f.elements.email.value = ${JSON.stringify(scenario.email || "")};
    f.elements.consent.checked = ${scenario.consent !== false}; return true; })()`;
  await evaluate(fill);
  if (scenario.double_click) {
    await evaluate("(() => { const f = document.querySelector('[data-esign-form]'); f.requestSubmit(); f.requestSubmit(); return true; })()");
  } else {
    await evaluate("document.querySelector('[data-esign-form]').requestSubmit(), true");
  }
  if (scenario.expect === "govbr") {
    await waitFor("!!document.querySelector('[data-esign-embed] input[type=file]')", "the three steps");
    out.steps.download_href = await evaluate("document.querySelector('[data-esign-embed] a[download]').getAttribute('href')");
    out.steps.assinador_href = await evaluate("document.querySelector('[data-esign-embed] a[target=_blank]').href");
    out.steps.assinador_target = await evaluate("document.querySelector('[data-esign-embed] a[target=_blank]').target");
    out.steps.assinador_rel = await evaluate("document.querySelector('[data-esign-embed] a[target=_blank]').rel");
    out.steps.form_hidden = await evaluate("document.querySelector('[data-esign-form]').hidden");
    out.steps.embed_visible = await evaluate("!document.querySelector('[data-esign-embed]').hidden");
    const root = await send("DOM.getDocument", {});
    const node = await send("DOM.querySelector", { nodeId: root.result.root.nodeId, selector: "[data-esign-embed] input[type=file]" });
    await send("DOM.setFileInputFiles", { nodeId: node.result.nodeId, files: [scenario.pdf_path] });
    await evaluate("document.querySelector('[data-esign-embed] button').click(), true");
    await waitFor("document.querySelector('[data-esign-msg]').textContent.indexOf('Documento assinado recebido') === 0", "the received message");
    out.steps.message = await evaluate("document.querySelector('[data-esign-msg]').textContent");
  } else if (scenario.expect === "d4") {
    await waitFor("!!document.querySelector('[data-esign-embed] iframe')", "the signing frame");
    out.steps.iframe_src = await evaluate("document.querySelector('[data-esign-embed] iframe').src");
    out.steps.form_hidden = await evaluate("document.querySelector('[data-esign-form]').hidden");
    out.steps.embed_visible = await evaluate("!document.querySelector('[data-esign-embed]').hidden");
    await waitFor("document.querySelector('[data-esign-msg]').textContent.indexOf('Assinatura conclu') === 0", "the signed message");
    out.steps.message = await evaluate("document.querySelector('[data-esign-msg]').textContent");
  } else if (scenario.expect === "embed") {
    await waitFor("window.__cs && !!window.__cs.mounted", "the embedded widget");
    out.steps.widget = await evaluate("({ id: window.__cs.id, endpoint: window.__cs.endpoint, mounted: window.__cs.mounted, origin: window.__cs.origin, events: window.__cs.events })");
    out.steps.form_hidden = await evaluate("document.querySelector('[data-esign-form]').hidden");
    out.steps.embed_visible = await evaluate("!document.querySelector('[data-esign-embed]').hidden");
    await evaluate("window.__csw.cb(), true");
    out.steps.after_signed = await evaluate("document.querySelector('[data-esign-msg]').textContent");
  } else if (scenario.expect === "open") {
    await waitFor("document.body && document.body.id === 'signer'", "signer page");
  } else {
    await waitFor("document.querySelector('[data-esign-msg]') && document.querySelector('[data-esign-msg]').textContent.length > 0", "message");
    await sleep(800);
    out.steps.message = await evaluate("document.querySelector('[data-esign-msg]').textContent");
    out.steps.submit_enabled_again = await evaluate("!document.querySelector('[data-esign-form] button[type=submit]').disabled");
  }
  out.errors = errors;
  out.api = api;
  out.opened = opened;
  done(0, out);
})().catch((e) => { console.error(String(e && e.stack || e)); done(1); });
