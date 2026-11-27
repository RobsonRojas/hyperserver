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
    const seen = await evaluate("location.href + ' | ' + document.body.innerText.slice(0, 300).replace(/\\s+/g, ' ')").catch(() => "(page not readable)");
    throw new Error("timeout waiting for " + label + "; page shows: " + seen);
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
    await click('[data-tab="forms"]');
    await waitFor("!!document.querySelector('[data-testid=crm-forms]')", "forms tab");
    out.steps.setup_visible = await waitFor("!!document.querySelector('[data-testid=crm-triagem-setup]')", "triagem box").then(() => true);
    out.steps.setup_text = await evaluate("document.querySelector('[data-testid=crm-triagem-setup]').innerText");
    await click('[data-action="create-triagem"]');
    await waitFor("document.querySelectorAll('[data-form]').length === 2 && !document.querySelector('[data-testid=crm-triagem-setup]')", "two forms created");
    out.steps.forms_after = await evaluate("document.querySelectorAll('[data-form]').length");
    out.steps.setup_gone = await evaluate("!document.querySelector('[data-testid=crm-triagem-setup]')");
  }

  if (scenario.fileField) {
    await go("/crm/" + scenario.fileField.domain, "!!document.querySelector('[data-testid=crm-screen]')", "crm screen");
    await click('[data-tab="forms"]');
    await waitFor("document.querySelectorAll('[data-form]').length > 0", "a form");
    await click('[data-action="add-field"]');
    out.steps.options_before = await evaluate("!!document.querySelector('[data-testid=crm-file-options]')");
    await evaluate(`(() => { const sel = [...document.querySelectorAll('select[aria-label="Tipo"]')].pop(); sel.value = 'file'; sel.dispatchEvent(new Event('change')); return true; })()`);
    await waitFor("!!document.querySelector('[data-testid=crm-file-options]')", "file options");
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
    out.steps.rows_when_off = await evaluate("document.querySelectorAll('[data-record]').length");
  }
  if (scenario.on) {
    await go("/crm/" + scenario.on.domain, "!!document.querySelector('[data-testid=crm-screen]')", "crm screen");
    await waitFor("document.querySelectorAll('[data-record]').length > 0", "records");
    out.steps.notice_when_on = await evaluate("!!document.querySelector('[data-testid=crm-off-notice]')");
  }

  out.errors = errors;
  done(0, out);
})().catch((e) => { console.error(String(e && e.stack || e)); done(1); });
