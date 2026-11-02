// Show/hide password buttons on login and password change (openspec: add-show-password-toggle).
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
const field = (id) => `document.getElementById(${JSON.stringify(id)})`;
const toggleFor = (id) => `document.querySelector('button[aria-controls="${id}"]')`;
const typeOf = (id) => `${field(id)} && ${field(id)}.type`;
const typeInto = (id, value) => `(() => { const i = ${field(id)}; i.focus(); i.value = ${JSON.stringify(value)}; i.dispatchEvent(new Event('input', { bubbles: true })); return true; })()`;

async function main() {
  await api("/api/register", { username: USER, password: PASS, email: USER + "@example.test", consent: true, privacy_accepted: true });
  const { ws, send, evaluate } = await openPage();
  // Chrome is shared with the earlier checks, which leave a session token in localStorage: sign out first so the
  // login screen is what loads.
  await send("Page.navigate", { url: EDGE + "/admin/index.html" });
  await waitFor(evaluate, `document.readyState === 'complete'`);
  await evaluate(`try { localStorage.removeItem('token'); } catch (e) {} true`);
  await send("Page.navigate", { url: EDGE + "/admin/index.html?logged-out=1#/login" });
  await waitFor(evaluate, `!!${field("login-password")}`);
  await sleep(800);
  await waitFor(evaluate, `!!${field("login-password")}`);

  // Login: hidden by default, "Mostrar" reveals, "Ocultar" masks, and the form is not submitted.
  check("login: senha oculta por padrão", (await evaluate(typeOf("login-password"))) === "password");
  await evaluate(typeInto("login-password", "segredo-visivel"));
  check("login: botão começa como 'Mostrar'", (await evaluate(`${toggleFor("login-password")}.innerText.trim()`)) === "Mostrar");
  check("login: botão informa estado (aria-pressed=false)", (await evaluate(`${toggleFor("login-password")}.getAttribute('aria-pressed')`)) === "false");
  await evaluate(`${toggleFor("login-password")}.click()`);
  check("login: 'Mostrar' revela a senha digitada", (await evaluate(typeOf("login-password"))) === "text" && (await evaluate(`${field("login-password")}.value`)) === "segredo-visivel");
  check("login: botão passa a 'Ocultar' com aria-pressed=true", (await evaluate(`${toggleFor("login-password")}.innerText.trim()`)) === "Ocultar" && (await evaluate(`${toggleFor("login-password")}.getAttribute('aria-pressed')`)) === "true");
  check("login: o clique não envia o formulário", (await evaluate("location.hash")) === "#/login" && !(await evaluate(hasText("inválid"))));
  await evaluate(`${toggleFor("login-password")}.click()`);
  check("login: 'Ocultar' mascara de novo e mantém o valor", (await evaluate(typeOf("login-password"))) === "password" && (await evaluate(`${field("login-password")}.value`)) === "segredo-visivel");

  // Keyboard: the button is focusable and Space/Enter activate it (a native button does both).
  const focusable = await evaluate(`(() => { const b = ${toggleFor("login-password")}; b.focus(); return document.activeElement === b && b.tagName === 'BUTTON' && b.type === 'button'; })()`);
  check("login: botão é focável, do tipo button", focusable === true);

  // Submitting hides it again (wrong password: the form stays on screen).
  await evaluate(`${toggleFor("login-password")}.click()`);
  await evaluate(`(() => { const i = document.querySelector('input[type=text]'); i.value = ${JSON.stringify(USER)}; i.dispatchEvent(new Event('input', { bubbles: true })); return true; })()`);
  await evaluate(`document.querySelector('form button[type=submit], form button.bg-blue-500').click()`);
  await sleep(1200);
  const stillOnLogin = (await evaluate("location.hash")) === "#/login" || !!(await evaluate(field("login-password")));
  if (stillOnLogin && (await evaluate(field("login-password")))) {
    check("login: enviar o formulário oculta a senha de novo", (await evaluate(typeOf("login-password"))) === "password");
  }

  // Sign in for real, then the password-change screen: two independent buttons.
  const login = await loginRetry(USER, PASS);
  await send("Page.addScriptToEvaluateOnNewDocument", {
    source: `try { if (location.origin === ${JSON.stringify(EDGE)}) localStorage.setItem('token', ${JSON.stringify(login.data.token)}); } catch (e) {}`,
  });
  // A different URL (not just another hash) so the page reloads and picks up the stored token.
  await send("Page.navigate", { url: EDGE + "/admin/index.html?signed-in=1#/password" });
  await waitFor(evaluate, `!!${field("change-current-password")} && !!${field("change-new-password")}`);
  await sleep(800);
  await waitFor(evaluate, `!!${field("change-current-password")} && !!${field("change-new-password")}`);
  const t1 = await evaluate(typeOf("change-current-password")), t2 = await evaluate(typeOf("change-new-password"));
  check("alterar senha: os dois campos começam ocultos", t1 === "password" && t2 === "password", `atual=${t1} nova=${t2}`);
  await evaluate(typeInto("change-current-password", PASS));
  await evaluate(typeInto("change-new-password", "nova-senha-123"));
  await evaluate(`${toggleFor("change-current-password")}.click()`);
  check("alterar senha: revelar a atual não revela a nova", (await evaluate(typeOf("change-current-password"))) === "text" && (await evaluate(typeOf("change-new-password"))) === "password");
  await evaluate(`${toggleFor("change-new-password")}.click()`);
  check("alterar senha: cada campo tem o seu botão", (await evaluate(typeOf("change-new-password"))) === "text");

  // Leaving the screen and coming back masks everything again.
  await evaluate("location.hash = '#/sites'");
  await waitFor(evaluate, hasText("Meus sites"));
  await evaluate("location.hash = '#/password'");
  await waitFor(evaluate, `!!${field("change-current-password")}`);
  check("alterar senha: ao voltar à tela, os campos estão ocultos", (await evaluate(typeOf("change-current-password"))) === "password" && (await evaluate(typeOf("change-new-password"))) === "password");

  // The password is still what the server receives: change it through the form and log in with the new one.
  await evaluate(typeInto("change-current-password", PASS));
  await evaluate(typeInto("change-new-password", "nova-senha-123"));
  await evaluate(`${toggleFor("change-new-password")}.click()`);
  await evaluate(`document.querySelector('form button[type=submit]').click()`);
  await sleep(1500);
  const relog = await loginRetry(USER, "nova-senha-123", 4);
  check("a senha enviada é a digitada (login com a nova senha)", relog.status === 200, "status=" + relog.status);
  check("depois de enviar, os campos voltam ocultos e vazios", (await evaluate(`${field("change-new-password")} ? ${typeOf("change-new-password")} === 'password' && ${field("change-new-password")}.value === '' : true`)) === true);

  ws.close();
  for (const r of results) console.log(`${r.ok ? "PASS" : "FAIL"}  ${r.name}${r.detail ? "  (" + r.detail + ")" : ""}`);
  const failed = results.filter((r) => !r.ok).length;
  console.log(`\n${results.length - failed}/${results.length} checks passed`);
  process.exit(failed ? 1 : 0);
}
main().catch((e) => { console.error(e); process.exit(2); });
