// Drives the admin panel in headless Chrome over the DevTools protocol (no dependencies: Node's built-in WebSocket).
// Usage: node panel_driver.js <chrome> <base url> <scenario json>
// Prints one JSON object with what the scenario observed; exits 1 on a timeout.
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const [chrome, base, scenarioText] = process.argv.slice(2);
const scenario = JSON.parse(scenarioText);
const profile = fs.mkdtempSync(path.join(os.tmpdir(), "panel-chrome-"));
const proc = spawn(chrome, ["--headless=new", "--no-sandbox", "--disable-gpu", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "about:blank"],
                   { stdio: ["ignore", "ignore", "pipe"] });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const done = (code, value) => {
  if (value !== undefined) console.log(JSON.stringify(value));
  try { proc.kill("SIGKILL"); } catch (e) { /* gone */ }
  try { fs.rmSync(profile, { recursive: true, force: true }); } catch (e) { /* busy */ }
  process.exit(code);
};
setTimeout(() => { console.error("driver timeout"); done(1); }, 90000);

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
  ws.addEventListener("message", (event) => {
    const msg = JSON.parse(event.data);
    if (msg.id && pending.has(msg.id)) { pending.get(msg.id)(msg); pending.delete(msg.id); }
    if (msg.method === "Runtime.exceptionThrown") errors.push(msg.params.exceptionDetails.text + " " + ((msg.params.exceptionDetails.exception || {}).description || ""));
    if (msg.method === "Runtime.consoleAPICalled" && msg.params.type === "error") errors.push("console.error " + msg.params.args.map((a) => a.value || a.description).join(" "));
  });
  const send = (method, params = {}) => new Promise((resolve) => { const n = ++id; pending.set(n, resolve); ws.send(JSON.stringify({ id: n, method, params })); });
  const evaluate = async (expression) => {
    const res = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (res.result.exceptionDetails) throw new Error("evaluate failed: " + JSON.stringify(res.result.exceptionDetails).slice(0, 400));
    return res.result.result.value;
  };
  const waitFor = async (expression, label, ms = 15000) => {
    const end = Date.now() + ms;
    while (Date.now() < end) { try { if (await evaluate(expression)) return true; } catch (e) { /* page navigating */ } await sleep(150); }
    const seen = await evaluate("location.href + ' | ' + document.body.innerText.slice(0, 1200).replace(/\\s+/g, ' ')").catch(() => "(page not readable)");
    throw new Error("timeout waiting for " + label + "; page shows: " + seen + (errors.length ? " | browser errors: " + errors.join(" ; ").slice(0, 600) : ""));
  };
  await send("Runtime.enable");
  await send("Page.enable");
  await send("Page.navigate", { url: base + "/admin/" });
  await waitFor("document.readyState === 'complete'", "panel load");
  await evaluate(`localStorage.setItem('token', ${JSON.stringify(scenario.token)}); true`);
  const out = { steps: {} };

  const go = async (hash, readyExpr, label) => {
    await send("Page.navigate", { url: base + "/admin/#" + hash });
    await evaluate("location.reload(), true").catch(() => {});
    await waitFor(readyExpr, label);
  };
  const click = (selector) => evaluate(`(() => { const el = document.querySelector(${JSON.stringify(selector)}); if (!el) return false; el.click(); return true; })()`);

  if (scenario.setup) {
    await go("/crm/" + scenario.setup.domain, "!!document.querySelector('[data-testid=crm-screen]')", "crm screen");
    // The screen can still be loading the site's data when it first appears, and that reload resets the tab: click until it sticks.
    for (let attempt = 0; attempt < 10; attempt++) {
      await click('[data-tab="forms"]');
      if (await waitFor("!!document.querySelector('[data-testid=crm-forms]')", "forms tab", 1500).then(() => true, () => false)) break;
    }
    await waitFor("!!document.querySelector('[data-testid=crm-forms]')", "forms tab");
    out.steps.setup_visible = await waitFor("!!document.querySelector('[data-testid=crm-triagem-setup]')", "triagem box").then(() => true);
    out.steps.setup_text = await evaluate("document.querySelector('[data-testid=crm-triagem-setup]').innerText");
    await click('[data-action="create-triagem"]');
    await waitFor("document.querySelectorAll('[data-form]').length === 2 && !document.querySelector('[data-testid=crm-triagem-setup]')", "two forms created");
    out.steps.forms_after = await evaluate("document.querySelectorAll('[data-form]').length");
    out.steps.setup_gone = await evaluate("!document.querySelector('[data-testid=crm-triagem-setup]')");
  }

  if (scenario.agent) {
    // The agent area: the history comes from the server (it survives a reload), each item has details, and Apply is blocked with a progress bar.
    const sc = scenario.agent;
    await go("/site/" + sc.domain, "!!document.querySelector('[data-testid=site-agent]')", "site screen");
    await waitFor("(document.querySelector('[data-testid=agent-history-empty]') || {innerText: ''}).innerText.includes('Nenhuma')", "the empty history");
    out.steps.history_empty = await evaluate("document.querySelector('[data-testid=agent-history-empty]').innerText");
    // slow the request down so the busy state can be seen, and count how many requests leave the page
    await evaluate(`(() => { const f = window.fetch; window.__agentCalls = 0; window.fetch = async (u, o) => { if (String(u).endsWith('/api/agent')) { window.__agentCalls++; await new Promise(r => setTimeout(r, 1800)); } return f(u, o); }; return true; })()`);
    await evaluate(`(() => { const t = document.querySelector('[data-testid=agent-instruction]'); t.value = ${JSON.stringify(sc.instruction)}; t.dispatchEvent(new Event('input')); return true; })()`);
    await click('[data-testid="agent-submit"]');
    await waitFor("!!document.querySelector('[data-testid=agent-progress]')", "the progress bar");
    out.steps.busy = await evaluate(`({ button: document.querySelector('[data-testid=agent-submit]').disabled, field: document.querySelector('[data-testid=agent-instruction]').disabled,
      bar: !!document.querySelector('[role=progressbar]'), label: document.querySelector('[data-testid=agent-submit]').innerText, form: document.querySelector('[data-testid=site-agent] form').getAttribute('aria-busy') })`);
    await click('[data-testid="agent-submit"]');   // a second click while it runs
    await waitFor("document.querySelectorAll('[data-testid=agent-history-item]').length === 1", "the history item");
    out.steps.calls = await evaluate("window.__agentCalls");
    out.steps.idle = await evaluate(`({ button: document.querySelector('[data-testid=agent-submit]').disabled, bar: !!document.querySelector('[data-testid=agent-progress]') })`);
    // a reload keeps the history
    await go("/site/" + sc.domain, "!!document.querySelector('[data-testid=agent-history-item]')", "the history after a reload");
    await sleep(1200);   // the page reloads itself once more after it first shows: wait for the settled one
    await waitFor("!!document.querySelector('[data-testid=agent-history-item]')", "the history after the reload settled");
    out.steps.after_reload = await evaluate("document.querySelector('[data-testid=agent-history-item]').innerText");
    await click('[data-testid="agent-history-details"]');
    await waitFor("!!document.querySelector('[data-testid=agent-history-change]')", "the details");
    out.steps.details = await evaluate("document.querySelector('[data-testid=agent-history-detail]').innerText");
    await click('[data-testid="agent-history-details"]');
    out.steps.details_closed = await evaluate("!document.querySelector('[data-testid=agent-history-detail]')");
    // a preview that carries a warning shows it beside the buttons (the answer is faked: the engine side has its own tests)
    await evaluate(`(() => { const f = window.fetch; window.fetch = async (u, o) => { if (String(u).endsWith('/api/agent') && !window.__fakedOnce) { window.__fakedOnce = true;
      return new Response(JSON.stringify({ result: { status: 'preview', session: 'x'.repeat(48), summary: 'botão renomeado', changes: [{ file: 'index.html', kind: 'changed', before: 'a', after: 'b' }],
      warnings: ['o texto de #sign em index.html é reescrito por um script na linha 130'] } }), { status: 200, headers: { 'Content-Type': 'application/json' } }); } return f(u, o); }; return true; })()`);
    await evaluate(`(() => { const t = document.querySelector('[data-testid=agent-instruction]'); t.value = 'troque o texto do botão'; t.dispatchEvent(new Event('input')); return true; })()`);
    await click('[data-testid="agent-submit"]');
    await waitFor("!!document.querySelector('[data-testid=agent-warnings]')", "the warning of the preview");
    out.steps.warning = await evaluate("document.querySelector('[data-testid=agent-warnings]').innerText");
  }

  if (scenario.fileField) {
    await go("/crm/" + scenario.fileField.domain, "!!document.querySelector('[data-testid=crm-screen]')", "crm screen");
    // The screen finishes loading after it first shows: a click on the tab made before that can be undone by the reload. Click again until it holds.
    for (let attempt = 0; attempt < 5; attempt++) {
      await click('[data-tab="forms"]');
      try { await waitFor("document.querySelectorAll('[data-form]').length > 0", "a form", 3000); break; } catch (e) { if (attempt === 4) throw e; }
    }
    await sleep(1200);  // the tab reloads its forms right after it shows them, and a reload drops a field added meanwhile
    await click('[data-action="add-field"]');
    out.steps.options_before = await evaluate("!!document.querySelector('[data-testid=crm-file-options]')");
    await evaluate(`(() => { const sel = [...document.querySelectorAll('select[aria-label="Tipo"]')].pop(); sel.value = 'file'; sel.dispatchEvent(new Event('change')); return true; })()`);
    await waitFor("!!document.querySelector('[data-testid=crm-file-options]')", "file options");
    await waitFor("document.querySelectorAll('[data-testid=crm-file-options] input').length > 0", "file option inputs");
    out.steps.options_after = true;
    out.steps.option_inputs = await evaluate("document.querySelectorAll('[data-testid=crm-file-options] input').length");
  }

  if (scenario.attachment) {
    await go("/crm/" + scenario.attachment.domain, "!!document.querySelector('[data-testid=crm-screen]')", "crm screen");
    await waitFor("!!document.querySelector('[data-action=open]')", "a record row");
    await click('[data-action="open"]');
    await waitFor("!!document.querySelector('[data-testid=crm-attachments] [data-attachment]')", "attachment row");
    out.steps.attachment_text = await evaluate("document.querySelector('[data-testid=crm-attachments] [data-attachment]').innerText");
    // Record what the page would save instead of letting Chrome write a file.
    await evaluate(`(() => { window.__saved = null; const make = URL.createObjectURL.bind(URL);
      URL.createObjectURL = (blob) => { window.__blob = blob; return make(blob); };
      HTMLAnchorElement.prototype.click = function () { window.__saved = { name: this.download, size: window.__blob ? window.__blob.size : -1, type: window.__blob ? window.__blob.type : '' }; };
      return true; })()`);
    await click('[data-action="download"]');
    await waitFor("window.__saved !== null", "download");
    out.steps.saved = await evaluate("window.__saved");
    out.steps.token_in_url = await evaluate("[...performance.getEntriesByType('resource')].some(e => /[?&](token|access_token)=/.test(e.name))");
  }

  if (scenario.filter) {
    await go("/crm/" + scenario.filter.domain, "!!document.querySelector('[data-testid=crm-screen]')", "crm screen");
    await waitFor("document.querySelectorAll('[data-record]').length === " + scenario.filter.total, "all records");
    out.steps.rows_all = await evaluate("document.querySelectorAll('[data-record]').length");
    out.steps.form_options = await evaluate("document.querySelectorAll('[data-testid=crm-filter-form] option').length");
    await evaluate(`(() => { const sel = document.querySelector('[data-testid=crm-filter-form]'); sel.value = ${JSON.stringify(scenario.filter.form)}; sel.dispatchEvent(new Event('change')); return true; })()`);
    await evaluate("(() => { const form = document.querySelector('[data-testid=crm-records] form'); form.dispatchEvent(new Event('submit', { cancelable: true })); return true; })()");
    await waitFor("document.querySelectorAll('[data-record]').length === " + scenario.filter.expected, "filtered records");
    out.steps.rows_filtered = await evaluate("document.querySelectorAll('[data-record]').length");
  }

  if (scenario.off) {
    await go("/crm/" + scenario.off.domain, "!!document.querySelector('[data-testid=crm-screen]')", "crm screen");
    await waitFor("!!document.querySelector('[data-testid=crm-off-notice]')", "off notice");
    out.steps.off_notice = await evaluate("document.querySelector('[data-testid=crm-off-notice]').innerText");
    // The notice renders before the list loads: wait for the rows the test expects instead of counting right away.
    if (scenario.off.rows !== undefined) {
      await waitFor("document.querySelectorAll('[data-record]').length === " + scenario.off.rows, "rows when off");
    }
    out.steps.rows_when_off = await evaluate("document.querySelectorAll('[data-record]').length");
  }
  if (scenario.on) {
    await go("/crm/" + scenario.on.domain, "!!document.querySelector('[data-testid=crm-screen]')", "crm screen");
    await waitFor("document.querySelectorAll('[data-record]').length > 0", "records");
    out.steps.notice_when_on = await evaluate("!!document.querySelector('[data-testid=crm-off-notice]')");
  }

  if (scenario.esignFields) {
    await go("/crm/" + scenario.esignFields.domain, "!!document.querySelector('[data-testid=crm-screen]')", "crm screen");
    await click('[data-tab="esign"]');
    await waitFor("!!document.querySelector('[data-testid=crm-esign] [data-field=provider]')", "esign tab");
    out.steps.fields = {};
    for (const provider of ["zapsign", "clicksign", "d4sign", "autentique", "docusign", "govbr"]) {
      await evaluate(`(() => { const el = document.querySelector('[data-field=provider]'); el.value = ${JSON.stringify(provider)}; el.dispatchEvent(new Event('change')); return true; })()`);
      await sleep(150);
      out.steps.fields[provider] = await evaluate(`({ token: !!document.querySelector('[data-field=token]'), d4: !!document.querySelector('[data-testid=esign-d4sign-fields]'),
        ds: !!document.querySelector('[data-testid=esign-docusign-fields]'), click: !!document.querySelector('[data-testid=esign-clicksign-note]'),
        au: !!document.querySelector('[data-testid=esign-autentique-note]'), key_is_secret: !document.querySelector('[data-field=private-key]') || document.querySelector('[data-field=private-key]').tagName === 'TEXTAREA' })`);
    }
  }

  if (scenario.esign) {
    const sc = scenario.esign;
    await go("/crm/" + sc.domain, "!!document.querySelector('[data-testid=crm-screen]')", "crm screen");
    await click('[data-tab="esign"]');
    await waitFor("!!document.querySelector('[data-testid=crm-esign] [data-field=provider]')", "esign tab");
    out.steps.providers = await evaluate("[...document.querySelectorAll('[data-field=provider] option')].map(o => o.textContent)");
    out.steps.doc_state_before = await evaluate("document.querySelector('[data-testid=esign-doc-state]').innerText");
    const set = (field, value) => evaluate(`(() => { const el = document.querySelector('[data-field=${field}]'); el.value = ${JSON.stringify(value)}; el.dispatchEvent(new Event(el.tagName === 'SELECT' ? 'change' : 'input')); return true; })()`);
    await set("provider", "zapsign");
    out.steps.token_is_password = await evaluate("document.querySelector('[data-field=token]').type === 'password'");
    await set("token", sc.token);
    await set("pages", "index.html");
    await click('[data-action="esign-save"]');
    await waitFor("!!document.querySelector('[data-testid=esign-webhook]')", "webhook address");
    await waitFor("(document.querySelector('[data-testid=flash]') || {innerText: ''}).innerText.includes('webhook')", "the webhook registration notice");
    out.steps.save_notice = await evaluate("document.querySelector('[data-testid=flash]').innerText");
    out.steps.webhook = await evaluate("document.querySelector('[data-testid=esign-webhook]').innerText");
    out.steps.webhook_status = await evaluate("(document.querySelector('[data-testid=esign-webhook-status]') || {}).innerText || ''");
    out.steps.register_button = await evaluate("!!document.querySelector('[data-action=esign-register-webhook]')");
    out.steps.reading_before = await evaluate("document.querySelector('[data-testid=esign-reading-usage]').innerText");
    out.steps.reading_checked_before = await evaluate("document.querySelector('[data-action=esign-reading-toggle]').checked");
    await evaluate("window.confirm = () => true; true");
    await click('[data-action="esign-reading-toggle"]');
    await waitFor("document.querySelector('[data-action=esign-reading-toggle]').checked === true", "reading turned on");
    out.steps.reading_checked_after = await evaluate("document.querySelector('[data-action=esign-reading-toggle]').checked");
    out.steps.provider_notes = {};
    for (const [prov, id] of [["zapsign", "esign-zapsign-note"], ["d4sign", "esign-d4sign-note"], ["docusign", "esign-docusign-note"], ["autentique", "esign-autentique-note"]]) {
      await set("provider", prov);
      await waitFor(`!!document.querySelector('[data-testid=${id}]')`, "the " + prov + " note");
      out.steps.provider_notes[prov] = await evaluate(`document.querySelector('[data-testid=${id}]').innerText`);
    }
    await set("provider", "zapsign");
    await sleep(500);
    out.steps.token_after_save = await evaluate("document.querySelector('[data-field=token]').value");
    out.steps.token_in_page = await evaluate(`document.documentElement.innerHTML.includes(${JSON.stringify(sc.token)})`);
    // The file input is filled the way a person would: through the browser's file chooser.
    const root = await send("DOM.getDocument", {});
    const node = await send("DOM.querySelector", { nodeId: root.result.root.nodeId, selector: "[data-field=document]" });
    await send("DOM.setFileInputFiles", { nodeId: node.result.nodeId, files: [sc.pdf_path] });
    await waitFor("document.querySelector('[data-testid=esign-doc-state]').innerText.includes('KB') || document.querySelector('[data-testid=esign-doc-state]').innerText.includes(' B')", "document saved");
    out.steps.doc_state_after = await evaluate("document.querySelector('[data-testid=esign-doc-state]').innerText");
    // a starter template is copied from the library, listed with its id, and the Vue template does not swallow the {{CAMPO}} example
    await waitFor("document.querySelector('[data-field=template-library]').options.length > 1", "the starter library");
    await set("template-library", "termo-lgpd");
    await click('[data-action="esign-template-copy"]');
    await waitFor("document.querySelectorAll('[data-testid=esign-template-row]').length === 1", "the copied template");
    out.steps.template_row = await evaluate("document.querySelector('[data-testid=esign-template-row]').innerText");
    out.steps.template_help = await evaluate("document.querySelector('[data-testid=esign-templates]').innerText");
    // an automation is added from the panel and listed in words; the page warns that this server has no e-mail configured
    out.steps.auto_smtp_warning = await evaluate("!!document.querySelector('[data-testid=esign-auto-smtp]')");
    await set("auto-kind", "signed|stage");
    await set("auto-tag", "procuracao-assinada");
    await set("auto-status", "qualified");
    await click('[data-action="esign-auto-add"]');
    await waitFor("document.querySelectorAll('[data-testid=esign-auto-row]').length === 1", "the new automation");
    out.steps.auto_row = await evaluate("document.querySelector('[data-testid=esign-auto-row]').innerText");
    // a page that declares a wiring to a template that does not exist (written now: saving the provider republished the site): the view lists what is
    // bound and what is wrong. Adding an automation reloads the screen.
    out.steps.wiring_before = await evaluate("(document.querySelector('[data-testid=esign-wiring-empty]') || {}).innerText || ''");
    fs.writeFileSync(sc.wiring_page, '<input id="nome" name="nome" data-esign-bind="NOME"><button id="sign" data-esign-send="' + "a".repeat(32) + '">Assinar</button>');
    await set("auto-kind", "expired|stage");
    await set("auto-tag", "expirou");
    await click('[data-action="esign-auto-add"]');
    await waitFor("[...document.querySelectorAll('[data-testid=esign-wiring-page]')].some(e => e.innerText.includes('contrato.html'))", "the wiring view");
    out.steps.wiring_summary = await evaluate("[...document.querySelectorAll('[data-testid=esign-wiring-page]')].map(e => e.innerText).join(' | ')");
    out.steps.wiring_open = await evaluate("(document.querySelector('[data-testid=esign-wiring-open]') || {}).innerText || ''");
    if (sc.record) {
      await click('[data-tab="records"]');
      await waitFor("!!document.querySelector('[data-action=open]')", "a record row");
      await sleep(1500);  // the tab shows the rows it already had while it reloads them; reloading closes an open detail
      await click('[data-action="open"]');
      await waitFor("!!document.querySelector('[data-testid=crm-attachments]')", "record detail");
      out.steps.detail_text = await evaluate("document.querySelector('[data-testid=crm-attachments]').parentElement.innerText");
      await waitFor("!!document.querySelector('[data-testid=crm-esign-requests] [data-esign-request]')", "request row");
      out.steps.request_text = await evaluate("document.querySelector('[data-testid=crm-esign-requests]').innerText");
    }
  }

  out.errors = errors;
  done(0, out);
})().catch((e) => { console.error(String(e && e.stack || e)); done(1); });
