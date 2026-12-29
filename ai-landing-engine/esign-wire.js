/* esign-wire.js - the platform's script for a page that wires its own fields to a document template
 * (openspec: ai-edit-reaches-desmultado-quality, ai-esign-page-wiring).
 *
 * The page only declares what goes where, with attributes; this script does the work:
 *   data-esign-bind="KEY"       a field whose text fills the marker KEY of the template (data-esign-case="upper" writes it in capitals)
 *   data-esign-value="text"     with data-esign-bind: a fixed text for the marker, no field needed
 *   data-esign-attach="name"    an <input type="file">: the chosen file is kept on the CRM record under this name (required = obligatory)
 *   data-esign-when="pf"        with bind/attach: counts only while the page's mode (data-esign-mode-from, below) has this value
 *   data-esign-send="ID"        the button: checks the fields, sends them with the template ID and opens the provider's signing page
 *   data-esign-name-from / data-esign-email-from   on the button: where the signer's name and e-mail are (#id or [name=x], a list is accepted)
 *   data-esign-mode-from        on the button: the field that says the mode of the page (a select, an input or a radio group [name=x])
 *   data-esign-consent          on the button: the checkbox the visitor must tick (#id); without it the page's own text authorises
 *   data-esign-message          on the button: where the messages go (#id); without it a box is added after the button
 *   data-esign-read-as="cnh"    an <input type="file"> holding a CNH, CRLV, cartão CNPJ ("cnpj") or QSA: after the visitor agrees (a box this
 *                               script adds, with the notice that the image goes to an AI provider and is not kept), the server reads it
 *   data-esign-read="cnh.nome, qsa.administrador"   on any field: filled with the first of these readings that has text, but only when the
 *                               field is still empty and the visitor has not typed in it
 * The Word file is filled by the platform's server, so the page needs no library. Nothing here is written by the site's owner.
 */
(function () {
  "use strict";
  var platform = document.querySelector("[data-esign-button]");
  var send = null, all = document.querySelectorAll("[data-esign-send]"), n;
  for (n = 0; n < all.length; n++) if (!(platform && platform.contains(all[n]))) { send = all[n]; break; }
  if (!send) return;
  var ERR = {
    esign_rate_limited: "Muitos pedidos agora. Tente de novo em alguns minutos.",
    esign_provider_missing: "A assinatura não está disponível neste site.",
    esign_document_type_unsupported: "A assinatura não está disponível para este tipo de documento.",
    esign_attachment_invalid: "Um dos arquivos enviados não é aceito. Use foto JPG ou PNG, PDF ou Word, de até 8 MB.",
    esign_attachment_storage: "Não foi possível guardar os arquivos agora. Tente de novo mais tarde.",
    esign_file_invalid: "O documento não pôde ser enviado. Confira os dados e tente de novo.",
    esign_template_invalid: "O modelo do documento não está disponível. Avise o responsável pelo site.",
    esign_token_invalid: "A página expirou. Recarregue e tente de novo.",
    esign_unavailable: "A assinatura não está disponível agora. Tente de novo em alguns minutos.",
    esign_read_rate_limited: "Muitas leituras agora. Preencha os campos à mão ou tente mais tarde.",
    esign_read_file_invalid: "Esse arquivo não pôde ser lido. Use foto JPG ou PNG, PDF ou Word, de até 8 MB.",
    esign_read_consent_required: "Marque a caixa de autorização para ler o documento.",
    esign_read_off: "A leitura automática não está ligada neste site. Preencha os campos à mão.",
    esign_reading_unavailable: "A leitura automática não está disponível agora. Preencha os campos à mão.",
    esign_reading_failed: "Não consegui ler o documento. Preencha os campos à mão."
  };
  var style = document.createElement("style");
  style.textContent = ".esign-wire-msg:empty{display:none}.esign-wire-msg.info,.esign-wire-msg.err,.esign-wire-msg.ok{display:block;margin-top:12px;padding:12px 14px;border-radius:10px;border:1.5px solid;font-weight:600}" +
    ".esign-read-consent{margin:8px 0;font-size:.9em}.esign-read-filled{background:#fff8d6 !important}" +
    ".esign-wire-msg.info{color:#0b4a8f;background:#e8f1fc;border-color:#7fb0ea}.esign-wire-msg.err{color:#8a1212;background:#fdeaea;border-color:#e57373}.esign-wire-msg.ok{color:#0b5a2c;background:#e6f6ec;border-color:#6fc28b}";
  document.head.appendChild(style);

  var domain = (platform && platform.getAttribute("data-esign-domain")) || (document.querySelector("[data-esign-domain]") || { getAttribute: function () { return ""; } }).getAttribute("data-esign-domain") || "";
  var tid = send.getAttribute("data-esign-send");
  var base = "/api/esign/" + encodeURIComponent(domain);
  var box = null, tpl = null;

  function outside(el) { return !(platform && platform.contains(el)); }
  function one(selector) {   // "#id" or "[name=x]"; a radio group answers with the chosen one
    selector = (selector || "").trim();
    var by = /^#([A-Za-z][\w-]*)$/.exec(selector), nm = /^\[name=["']?([\w-]+)["']?\]$/.exec(selector), list, i;
    if (by) return document.getElementById(by[1]);
    if (!nm) return null;
    list = document.getElementsByName(nm[1]);
    for (i = 0; i < list.length; i++) if (list[i].type === "radio" && list[i].checked) return list[i];
    for (i = 0; i < list.length; i++) if (list[i].type !== "radio") return list[i];
    return null;
  }
  function textOf(el) {
    if (!el) return "";
    if (el.type === "checkbox") return el.checked ? "Sim" : "";
    return String(el.value == null ? "" : el.value).trim();
  }
  function firstValue(selectors) {   // the first of a list of fields that has something typed in it
    var parts = (selectors || "").split(","), i, v;
    for (i = 0; i < parts.length; i++) { v = textOf(one(parts[i])); if (v) return v; }
    return "";
  }
  function mode() { var s = send.getAttribute("data-esign-mode-from"); return s ? textOf(one(s)).toLowerCase() : ""; }
  function counts(el, current) { var w = el.getAttribute("data-esign-when"); return !w || w === current; }
  function say(cls, text) { if (!box) return; box.className = (box.getAttribute("data-base") || "") + " " + cls; box.textContent = text; }

  function digits(s) { return String(s || "").replace(/\D/g, ""); }
  function validCpf(s) { var d = digits(s), i, t, r; if (d.length !== 11 || /^(\d)\1+$/.test(d)) return false; for (t = 9; t < 11; t++) { for (r = 0, i = 0; i < t; i++) r += d[i] * (t + 1 - i); r = (r * 10) % 11 % 10; if (+d[t] !== r) return false; } return true; }
  function validCnpj(s) { var d = digits(s), w = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2], t, i, r; if (d.length !== 14 || /^(\d)\1+$/.test(d)) return false; for (t = 12; t < 14; t++) { for (r = 0, i = 0; i < t; i++) r += d[i] * w[i + 13 - t]; r = r % 11 < 2 ? 0 : 11 - r % 11; if (+d[t] !== r) return false; } return true; }
  function problem(f, v) {
    if (!v) return "obrigatório";
    if (f.type === "cpf" && !validCpf(v)) return "CPF inválido";
    if (f.type === "cnpj" && !validCnpj(v)) return "CNPJ inválido";
    if (f.type === "email" && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(v)) return "e-mail inválido";
    if (f.type === "cep" && digits(v).length !== 8) return "CEP inválido";
    if (f.type === "date" && !/^\d{2}\/\d{2}\/\d{4}$/.test(v)) return "data inválida";
    return "";
  }

  function shrink(file) {
    return new Promise(function (res, rej) {
      var img = new Image(), url = URL.createObjectURL(file);
      img.onload = function () {
        var s = Math.min(1, 1600 / Math.max(img.width, img.height)), c = document.createElement("canvas");
        c.width = Math.round(img.width * s); c.height = Math.round(img.height * s);
        c.getContext("2d").drawImage(img, 0, 0, c.width, c.height); URL.revokeObjectURL(url);
        c.toBlob(function (b) { b ? res(b) : rej(new Error("imagem")); }, "image/jpeg", 0.85);
      };
      img.onerror = function () { rej(new Error("Não consegui abrir a imagem. Use JPG ou PNG.")); };
      img.src = url;
    });
  }
  function blobB64(blob) { return new Promise(function (res, rej) { var r = new FileReader(); r.onload = function () { res(String(r.result).split(",")[1]); }; r.onerror = rej; r.readAsDataURL(blob); }); }

  function labelOf(el) {
    var l = el.id ? document.querySelector('label[for="' + el.id + '"]') : null, p = el.closest ? el.closest("label") : null;
    return ((l || p || { textContent: "" }).textContent || el.getAttribute("data-esign-attach") || "arquivo").replace(/\s+/g, " ").trim().slice(0, 40);
  }

  async function attachments(current, problems) {
    var out = [], els = document.querySelectorAll("[data-esign-attach]"), i;
    for (i = 0; i < els.length; i++) {
      var el = els[i];
      if (!outside(el) || el.type !== "file" || !counts(el, current)) continue;
      var f = el.files && el.files[0];
      if (!f) { if (el.required) problems.push(labelOf(el) + " (envie o arquivo)"); continue; }
      var blob = f, ext = (f.name.split(".").pop() || "").toLowerCase().replace(/[^a-z0-9]/g, "").slice(0, 5) || "bin";
      if (/^image\//.test(f.type)) { blob = await shrink(f); ext = "jpg"; }
      if (blob.size > 8 * 1024 * 1024) throw new Error("O arquivo " + f.name + " passa de 8 MB. Envie uma versão menor.");
      var name = el.getAttribute("data-esign-attach");
      out.push({ field: name, name: name + "." + ext, b64: await blobB64(blob) });
    }
    return out;
  }

  function collect(current) {   // marker -> text, and the markers to write in capitals
    var values = {}, upper = [], els = document.querySelectorAll("[data-esign-bind]"), i;
    for (i = 0; i < els.length; i++) {
      var el = els[i];
      if (!outside(el) || !counts(el, current)) continue;
      var key = el.getAttribute("data-esign-bind"), fixed = el.getAttribute("data-esign-value"), v = fixed ? fixed : textOf(el);
      if (v && !values[key]) values[key] = v;
      if (el.getAttribute("data-esign-case") === "upper" && upper.indexOf(key) < 0) upper.push(key);
    }
    return { values: values, upper: upper };
  }

  async function submit(event) {
    if (event) event.preventDefault();
    var current = mode(), got = collect(current), problems = [], signer, consent = send.getAttribute("data-esign-consent");
    if (!tpl) { say("err", "O formulário ainda está carregando. Tente de novo em um instante."); return; }
    tpl.fields.forEach(function (f) {
      var applies = f.applies === "both" || f.applies === current, v = got.values[f.key] || "";
      if (!v && !(f.required && applies)) return;
      var p = problem(f, v);
      if (p) problems.push(f.label + " (" + p + ")");
    });
    signer = { name: firstValue(send.getAttribute("data-esign-name-from")), email: firstValue(send.getAttribute("data-esign-email-from")) };
    if (!signer.name) problems.push("Seu nome (obrigatório)");
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(signer.email)) problems.push("Seu e-mail (inválido)");
    if (consent && !(one(consent) || {}).checked) problems.push("Autorização (marque a caixa)");
    if (problems.length) { say("err", "Faltam ou estão incorretos: " + problems.join("; ") + "."); return; }
    say("info", "Preparando a assinatura…"); send.disabled = true;
    try {
      var files = await attachments(current, problems);
      if (problems.length) { say("err", "Faltam ou estão incorretos: " + problems.join("; ") + "."); send.disabled = false; return; }
      var r;
      try {
        r = await fetch(base + "/document", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({
          signer: signer, consent: true, template: { id: tid, values: got.values, upper: got.upper, name: tpl.name + " - " + signer.name },
          attachments: files, dados: got.values }) });
      } catch (e) { throw new Error("Sem conexão com o servidor. Confira a internet e tente de novo."); }
      var j = {}; try { j = await r.json(); } catch (e) { /* not JSON */ }
      if (!r.ok || typeof j.sign_url !== "string" || !/^https:\/\//.test(j.sign_url)) throw new Error(ERR[j.code] || "Não foi possível enviar agora. Tente de novo em instantes.");
      say("ok", "Assinatura criada. Abrindo a página do provedor…");
      setTimeout(function () { location.href = j.sign_url; }, 150);
    } catch (e) { say("err", (e && e.message) || "Não foi possível enviar."); send.disabled = false; }
  }


  // ---- reading of documents: the server reads the file the visitor chose, the page only declares where each value goes ----
  var readers = Array.prototype.filter.call(document.querySelectorAll("input[type=file][data-esign-read-as]"), outside);
  var readBox = null, readDone = {}, readPending = {};
  function targets() { return Array.prototype.filter.call(document.querySelectorAll("[data-esign-read]"), outside); }
  function fillFrom() {
    targets().forEach(function (el) {
      if (String(el.value == null ? "" : el.value).trim() || el.getAttribute("data-esign-typed")) return;   // never over what the visitor wrote
      var parts = (el.getAttribute("data-esign-read") || "").split(","), i, pair, got;
      for (i = 0; i < parts.length; i++) {
        pair = parts[i].trim().split(".");
        got = readDone[pair[0]] && readDone[pair[0]][pair[1]];
        if (got) {
          el.value = got; el.classList.add("esign-read-filled");
          el.dispatchEvent(new Event("input", { bubbles: true })); el.dispatchEvent(new Event("change", { bubbles: true }));
          return;
        }
      }
    });
  }
  async function readOne(input) {
    var f = input.files && input.files[0], kind = input.getAttribute("data-esign-read-as");
    if (!f) { delete readPending[kind]; return; }
    if (!counts(input, mode())) return;
    var consent = readBox && readBox.querySelector("input");
    if (!consent || !consent.checked) { readPending[kind] = input; say("info", "Marque a caixa de autorização para ler o documento, ou preencha os campos à mão."); return; }
    delete readPending[kind];
    say("info", "Lendo o documento…");
    try {
      var blob = f, mime = f.type;
      if (/^image\//.test(f.type)) { blob = await shrink(f); mime = "image/jpeg"; }
      else if (!mime && /\.docx$/i.test(f.name)) mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
      if (blob.size > 8 * 1024 * 1024) throw new Error("O arquivo " + f.name + " passa de 8 MB. Envie uma versão menor.");
      var r;
      try {
        r = await fetch(base + "/read", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ type: kind, consent: true, file: { mime: mime, b64: await blobB64(blob) } }) });
      } catch (e) { throw new Error("Sem conexão com o servidor. Confira a internet e tente de novo."); }
      var j = {}; try { j = await r.json(); } catch (e) { /* not JSON */ }
      if (!r.ok || !j.fields) throw new Error(ERR[j.code] || "Não consegui ler o documento. Preencha os campos à mão.");
      readDone[kind] = j.fields;
      fillFrom();
      say("ok", "Pronto. Confira os campos preenchidos antes de enviar.");
    } catch (e) { say("err", (e && e.message) || "Não consegui ler o documento. Preencha os campos à mão."); }
  }
  if (readers.length) {
    readBox = document.createElement("div");
    readBox.className = "esign-read-consent";
    readBox.innerHTML = '<label><input type="checkbox"> Concordo que a imagem do documento seja enviada a um provedor de inteligência artificial para ler os dados e preencher este formulário. A imagem não é guardada.</label>';
    readers[0].parentNode.insertBefore(readBox, readers[0].nextSibling);
    readBox.querySelector("input").addEventListener("change", function () {
      Object.keys(readPending).forEach(function (k) { readOne(readPending[k]); });
    });
    readers.forEach(function (input) { input.addEventListener("change", function () { readOne(input); }); });
    document.addEventListener("input", function (e) {
      if (e.isTrusted && e.target.getAttribute && e.target.getAttribute("data-esign-read")) { e.target.setAttribute("data-esign-typed", "1"); e.target.classList.remove("esign-read-filled"); }
    });
  }

  var target = send.getAttribute("data-esign-message") ? one(send.getAttribute("data-esign-message")) : null;
  if (target) { box = target; } else { box = document.createElement("div"); send.parentNode.insertBefore(box, send.nextSibling); }
  box.setAttribute("data-base", ((box.className || "").replace(/\b(info|err|ok|esign-wire-msg)\b/g, "") + " esign-wire-msg").trim());
  box.setAttribute("role", "status"); box.setAttribute("aria-live", "polite");
  box.className = box.getAttribute("data-base");
  send.addEventListener("click", submit);
  if (send.form) send.form.addEventListener("submit", function (e) { e.preventDefault(); });

  if (!domain) { say("err", "A assinatura não está disponível neste site."); return; }
  fetch(base + "/template." + encodeURIComponent(tid)).then(function (r) { if (!r.ok) throw new Error("template"); return r.json(); })
    .then(function (t) { tpl = { name: t.name || "Documento", fields: Array.isArray(t.fields) ? t.fields : [] }; })
    .catch(function () { say("err", "Não foi possível carregar o formulário agora. Tente de novo em instantes."); });
})();
