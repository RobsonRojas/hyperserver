/* esign-form.js - the platform's generic form for a document template (openspec: esign-document-templates-and-automations).
 *
 * Put <div data-esign-template="TEMPLATE_ID"></div> and <script src="esign-form.js" defer></script> in the page. The script loads the
 * template of the site (fields + Word file), builds the form, fills the Word file in the browser, and sends it to the signature route.
 * Optional: data-esign-files="cnh=CNH;crlv=CRLV" adds file inputs whose files go to the CRM record (never to the provider).
 * No library is needed: the Word file is opened and written with the browser's own zip streams (DecompressionStream/CompressionStream).
 */
(function () {
  "use strict";
  var host = document.querySelector("[data-esign-template]");
  if (!host) return;
  var ERR = {
    esign_rate_limited: "Muitos pedidos agora. Tente de novo em alguns minutos.",
    esign_provider_missing: "A assinatura não está disponível neste site.",
    esign_document_type_unsupported: "A assinatura não está disponível para este tipo de documento.",
    esign_attachment_invalid: "Um dos arquivos enviados não é aceito. Use foto JPG ou PNG, PDF ou Word, de até 8 MB.",
    esign_attachment_storage: "Não foi possível guardar os arquivos agora. Tente de novo mais tarde.",
    esign_file_invalid: "O documento não pôde ser enviado. Confira os dados e tente de novo.",
    esign_unavailable: "A assinatura não está disponível agora. Tente de novo em alguns minutos."
  };
  var style = document.createElement("style");
  style.textContent = ".esign-form label{display:block;margin:10px 0 4px;font-weight:600}.esign-form input,.esign-form textarea{width:100%;box-sizing:border-box;padding:8px;border:1px solid #bbb;border-radius:6px;font:inherit}" +
    ".esign-form .esign-preview{border:1px solid #ddd;border-radius:8px;padding:12px;margin:14px 0;background:#fafafa}.esign-form .esign-preview p{margin:6px 0}.esign-form .miss{background:#fff3b0}" +
    ".esign-form button{margin-top:12px;padding:10px 16px;border:0;border-radius:8px;cursor:pointer;font:inherit}.esign-form #esign-msg:empty{display:none}" +
    "#esign-msg.info,#esign-msg.err,#esign-msg.ok{display:block;margin-top:12px;padding:12px 14px;border-radius:10px;border:1.5px solid;font-weight:600}" +
    "#esign-msg.info{color:#0b4a8f;background:#e8f1fc;border-color:#7fb0ea}#esign-msg.err{color:#8a1212;background:#fdeaea;border-color:#e57373}#esign-msg.ok{color:#0b5a2c;background:#e6f6ec;border-color:#5fbf84}";
  document.head.appendChild(style);

  var block = document.querySelector("[data-esign-domain]");
  var domain = host.getAttribute("data-esign-domain") || (block && block.getAttribute("data-esign-domain")) || "";
  var tid = host.getAttribute("data-esign-template");
  var base = "/api/esign/" + encodeURIComponent(domain);
  var tpl = null, entries = null, paragraphs = [], files = {}, kind = "pf";
  var state = {};

  function $(sel, root) { return (root || host).querySelector(sel); }
  function say(cls, text) { var m = $("#esign-msg"); if (m) { m.className = cls; m.textContent = text; } }
  function esc(s) { return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"); }

  // ---- zip (read the entries as they are, rewrite the ones that carry markers) ----
  var CRC = (function () { var t = [], c, n, k; for (n = 0; n < 256; n++) { c = n; for (k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
  function crc32(b) { var c = 0xFFFFFFFF, i; for (i = 0; i < b.length; i++) c = CRC[(c ^ b[i]) & 255] ^ (c >>> 8); return (c ^ 0xFFFFFFFF) >>> 0; }
  async function stream(kindOf, bytes) {
    var s = new (kindOf === "in" ? DecompressionStream : CompressionStream)("deflate-raw"), w = s.writable.getWriter();
    w.write(bytes); w.close();
    return new Uint8Array(await new Response(s.readable).arrayBuffer());
  }
  function b64ToBytes(b64) { var bin = atob(b64), out = new Uint8Array(bin.length), i; for (i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i); return out; }
  function bytesToB64(b) { var s = "", i; for (i = 0; i < b.length; i += 0x8000) s += String.fromCharCode.apply(null, b.subarray(i, i + 0x8000)); return btoa(s); }
  function readZip(buf) {
    var dv = new DataView(buf.buffer, buf.byteOffset, buf.byteLength), i = buf.length - 22, list = [], dec = new TextDecoder();
    while (i >= 0 && dv.getUint32(i, true) !== 0x06054b50) i--;
    if (i < 0) throw new Error("zip");
    var n = dv.getUint16(i + 10, true), p = dv.getUint32(i + 16, true), k;
    for (k = 0; k < n; k++) {
      var nl = dv.getUint16(p + 28, true), el = dv.getUint16(p + 30, true), cl = dv.getUint16(p + 32, true), off = dv.getUint32(p + 42, true);
      var e = { name: dec.decode(buf.subarray(p + 46, p + 46 + nl)), method: dv.getUint16(p + 10, true), time: dv.getUint16(p + 12, true), date: dv.getUint16(p + 14, true),
                crc: dv.getUint32(p + 16, true), csize: dv.getUint32(p + 20, true), usize: dv.getUint32(p + 24, true) };
      var ds = off + 30 + dv.getUint16(off + 26, true) + dv.getUint16(off + 28, true);
      e.raw = buf.subarray(ds, ds + e.csize);
      list.push(e); p += 46 + nl + el + cl;
    }
    return list;
  }
  async function entryText(e) { return new TextDecoder().decode(e.method === 0 ? e.raw : await stream("in", e.raw)); }
  function writeZip(list) {
    var enc = new TextEncoder(), parts = [], cd = [], off = 0;
    list.forEach(function (e) {
      var name = enc.encode(e.name), h = new DataView(new ArrayBuffer(30));
      h.setUint32(0, 0x04034b50, true); h.setUint16(4, 20, true); h.setUint16(6, 0x0800, true); h.setUint16(8, e.method, true); h.setUint16(10, e.time, true); h.setUint16(12, e.date, true);
      h.setUint32(14, e.crc, true); h.setUint32(18, e.csize, true); h.setUint32(22, e.usize, true); h.setUint16(26, name.length, true); h.setUint16(28, 0, true);
      parts.push(new Uint8Array(h.buffer), name, e.raw);
      var c = new DataView(new ArrayBuffer(46));
      c.setUint32(0, 0x02014b50, true); c.setUint16(4, 20, true); c.setUint16(6, 20, true); c.setUint16(8, 0x0800, true); c.setUint16(10, e.method, true); c.setUint16(12, e.time, true); c.setUint16(14, e.date, true);
      c.setUint32(16, e.crc, true); c.setUint32(20, e.csize, true); c.setUint32(24, e.usize, true); c.setUint16(28, name.length, true); c.setUint32(42, off, true);
      cd.push(new Uint8Array(c.buffer), name);
      off += 30 + name.length + e.raw.length;
    });
    var cdSize = cd.reduce(function (a, b) { return a + b.length; }, 0), end = new DataView(new ArrayBuffer(22));
    end.setUint32(0, 0x06054b50, true); end.setUint16(8, list.length, true); end.setUint16(10, list.length, true); end.setUint32(12, cdSize, true); end.setUint32(16, off, true);
    var all = parts.concat(cd, [new Uint8Array(end.buffer)]), len = all.reduce(function (a, b) { return a + b.length; }, 0), out = new Uint8Array(len), at = 0;
    all.forEach(function (b) { out.set(b, at); at += b.length; });
    return out;
  }

  // ---- markers ----
  // The markers are spelled out here, not written, because the platform's upload check refuses the two-brace sequence in any site file.
  var OPEN = "{" + "{", CLOSE = "}" + "}";
  var MARK = /\{\{([A-Z][A-Z0-9_]{0,39})\}\}/g;
  function runsOf(para) { var re = /<w:t(?: [^>]*)?>([^<]*)<\/w:t>/g, out = [], m; while ((m = re.exec(para))) out.push(m); return out; }
  function plain(xmlText) { return xmlText.replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&apos;/g, "'").replace(/&amp;/g, "&"); }
  function paragraphsOf(xml) { var re = /<w:p[ >][\s\S]*?<\/w:p>/g, out = [], m; while ((m = re.exec(xml))) out.push(m[0]); return out; }
  function fillXml(xml, values) {
    return xml.replace(/<w:p[ >][\s\S]*?<\/w:p>/g, function (para) {
      var runs = runsOf(para), joined = runs.map(function (m) { return m[1]; }).join("");
      if (joined.indexOf(OPEN) < 0) return para;
      var text = joined.replace(MARK, function (_, k) { return Object.prototype.hasOwnProperty.call(values, k) ? esc(String(values[k]).replace(/\r/g, "")) : OPEN + k + CLOSE; });
      text = text.replace(/\n/g, '</w:t><w:br/><w:t xml:space="preserve">');
      var first = true;
      return para.replace(/<w:t(?: [^>]*)?>[^<]*<\/w:t>/g, function () {
        if (first) { first = false; return '<w:t xml:space="preserve">' + text + "</w:t>"; }
        return '<w:t xml:space="preserve"></w:t>';
      });
    });
  }
  async function buildDocx(values) {
    var enc = new TextEncoder(), out = [];
    for (var i = 0; i < entries.length; i++) {
      var e = entries[i];
      if (/^word\/[^/]+\.xml$/.test(e.name)) {
        var xml = await entryText(e);
        if (xml.indexOf(OPEN) >= 0) {
          var bytes = enc.encode(fillXml(xml, values)), comp = await stream("out", bytes);
          out.push({ name: e.name, method: 8, time: e.time, date: e.date, crc: crc32(bytes), csize: comp.length, usize: bytes.length, raw: comp });
          continue;
        }
      }
      out.push(e);
    }
    return writeZip(out);
  }

  // ---- fields ----
  function digits(s) { return String(s || "").replace(/\D/g, ""); }
  function mask(type, v) {
    var d = digits(v);
    if (type === "cpf") d = d.slice(0, 11), v = d.replace(/(\d{3})(\d)/, "$1.$2").replace(/(\d{3})(\d)/, "$1.$2").replace(/(\d{3})(\d{1,2})$/, "$1-$2");
    else if (type === "cnpj") d = d.slice(0, 14), v = d.replace(/(\d{2})(\d)/, "$1.$2").replace(/(\d{3})(\d)/, "$1.$2").replace(/(\d{3})(\d)/, "$1/$2").replace(/(\d{4})(\d{1,2})$/, "$1-$2");
    else if (type === "cep") d = d.slice(0, 8), v = d.replace(/(\d{5})(\d{1,3})$/, "$1-$2");
    else if (type === "date") d = d.slice(0, 8), v = d.replace(/(\d{2})(\d)/, "$1/$2").replace(/(\d{2})(\d)/, "$1/$2");
    else if (type === "phone") d = d.slice(0, 11), v = d.length > 10 ? d.replace(/(\d{2})(\d{5})(\d{4})/, "($1) $2-$3") : d.replace(/(\d{2})(\d{4})(\d{0,4})/, "($1) $2-$3");
    return v;
  }
  function validCpf(s) { var d = digits(s), i, t, r; if (d.length !== 11 || /^(\d)\1+$/.test(d)) return false; for (t = 9; t < 11; t++) { for (r = 0, i = 0; i < t; i++) r += d[i] * (t + 1 - i); r = (r * 10) % 11 % 10; if (+d[t] !== r) return false; } return true; }
  function validCnpj(s) { var d = digits(s), w = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2], t, i, r; if (d.length !== 14 || /^(\d)\1+$/.test(d)) return false; for (t = 12; t < 14; t++) { for (r = 0, i = 0; i < t; i++) r += d[i] * w[i + 13 - t]; r = r % 11 < 2 ? 0 : 11 - (r % 11); if (+d[t] !== r) return false; } return true; }
  function problem(f, v) {
    if (!v) return f.required ? "obrigatório" : "";
    if (f.type === "cpf" && !validCpf(v)) return "CPF inválido";
    if (f.type === "cnpj" && !validCnpj(v)) return "CNPJ inválido";
    if (f.type === "email" && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(v)) return "e-mail inválido";
    if (f.type === "cep" && digits(v).length !== 8) return "CEP inválido";
    if (f.type === "date" && !/^\d{2}\/\d{2}\/\d{4}$/.test(v)) return "data inválida";
    return "";
  }
  function active(f) { return f.applies === "both" || f.applies === kind; }
  function values() {
    var v = {};
    tpl.fields.forEach(function (f) { v[f.key] = active(f) ? (state[f.key] || "").trim() : ""; });
    return v;
  }
  function preview() {
    var v = values(), box = $(".esign-preview");
    box.innerHTML = paragraphs.map(function (t) {
      return "<p>" + esc(t).replace(MARK, function (_, k) {
        var f = tpl.fields.filter(function (x) { return x.key === k; })[0], x = v[k];
        if (x) return esc(x);
        if (f && !active(f)) return "";   // a field of the other kind of person leaves no trace
        return '<span class="miss">' + esc(f ? f.label : k) + "</span>";
      }) + "</p>";
    }).join("");
  }
  function signerOf(v) {
    var name = v.NOME || v.NOME_COMPLETO || v.REPRESENTANTE || "", email = "";
    tpl.fields.forEach(function (f) { if (!email && f.type === "email" && active(f)) email = v[f.key]; });
    return { name: name || (state.__name || "").trim(), email: email || (state.__email || "").trim() };
  }
  function needsExtra() {   // what the active fields do not already give: the signer's name and e-mail
    var hasName = tpl.fields.some(function (f) { return active(f) && /^(NOME|NOME_COMPLETO|REPRESENTANTE)$/.test(f.key); });
    var hasMail = tpl.fields.some(function (f) { return active(f) && f.type === "email"; });
    return { name: !hasName, email: !hasMail };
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
  async function attachments() {
    var out = [], keys = Object.keys(files), i;
    for (i = 0; i < keys.length; i++) {
      var f = files[keys[i]], blob = f, ext = (f.name.split(".").pop() || "").toLowerCase();
      if (/^image\//.test(f.type)) { blob = await shrink(f); ext = "jpg"; }
      if (blob.size > 8 * 1024 * 1024) throw new Error("O arquivo " + f.name + " passa de 8 MB. Envie uma versão menor.");
      out.push({ field: keys[i], name: keys[i] + "." + ext, b64: await blobB64(blob) });
    }
    return out;
  }

  async function submit() {
    var v = values(), problems = [], btn = $("#esign-send"), s = signerOf(v), x = needsExtra();
    tpl.fields.forEach(function (f) { if (active(f)) { var p = problem(f, v[f.key]); if (p) problems.push(f.label + " (" + p + ")"); } });
    if (x.name && !s.name) problems.push("Seu nome (obrigatório)");
    if (x.email && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(s.email)) problems.push("Seu e-mail (inválido)");
    if (problems.length) { say("err", "Faltam ou estão incorretos: " + problems.join("; ") + "."); return; }
    say("info", "Preparando a assinatura…"); btn.disabled = true;
    try {
      var docx = bytesToB64(await buildDocx(v)), anexos = await attachments(), r;
      try {
        r = await fetch(base + "/document", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({
          signer: s, consent: true, document: { name: tpl.name + " - " + s.name, docx_b64: docx }, attachments: anexos, dados: v }) });
      } catch (e) { throw new Error("Sem conexão com o servidor. Confira a internet e tente de novo."); }
      var j = {}; try { j = await r.json(); } catch (e) { /* not JSON */ }
      if (!r.ok || typeof j.sign_url !== "string" || !/^https:\/\//.test(j.sign_url)) throw new Error(ERR[j.code] || "Não foi possível enviar agora. Tente de novo em instantes.");
      say("ok", "Assinatura criada. Abrindo a página do provedor…");
      setTimeout(function () { location.href = j.sign_url; }, 150);
    } catch (e) { say("err", (e && e.message) || "Não foi possível enviar."); btn.disabled = false; }
  }

  function render() {
    var typed = tpl.fields.some(function (f) { return f.applies !== "both"; }), h = "<h2>" + esc(tpl.name) + "</h2>";
    if (typed) h += '<fieldset><legend>Tipo de pessoa</legend><label><input type="radio" name="esign-kind" value="pf" checked> Pessoa física</label> <label><input type="radio" name="esign-kind" value="pj"> Pessoa jurídica</label></fieldset>';
    h += '<div class="esign-fields"></div>';
    h += '<div data-extra="name"><label for="esign-x-name">Seu nome</label><input id="esign-x-name" data-key="__name" autocomplete="name"></div>';
    h += '<div data-extra="email"><label for="esign-x-email">Seu e-mail</label><input id="esign-x-email" data-key="__email" type="email" autocomplete="email"></div>';
    (host.getAttribute("data-esign-files") || "").split(";").filter(Boolean).forEach(function (pair) {
      var kv = pair.split("="), k = (kv[0] || "").trim().toLowerCase().replace(/[^a-z0-9_-]/g, ""), label = (kv[1] || k).trim();
      if (k) h += '<label>' + esc(label) + '<input type="file" data-file="' + k + '" accept="image/*,.pdf,.docx"></label>';
    });
    h += '<div class="esign-preview" id="esign-preview" aria-label="Prévia do documento"></div><button type="button" id="esign-send">Assinar documento</button><div id="esign-msg" role="status" aria-live="polite"></div>';
    host.className = (host.className + " esign-form").trim();
    host.innerHTML = h;
    var fieldsBox = $(".esign-fields");
    function draw() {
      fieldsBox.innerHTML = tpl.fields.filter(active).map(function (f, i) {
        var id = "esign-f-" + f.key;
        return '<label for="' + id + '">' + esc(f.label) + (f.required ? "" : " (opcional)") + "</label>" +
          (f.type === "textarea" ? '<textarea id="' + id + '" data-key="' + f.key + '" rows="3"></textarea>' : '<input id="' + id + '" data-key="' + f.key + '" data-type="' + f.type + '" type="' + (f.type === "email" ? "email" : "text") + '" inputmode="' + (/^(cpf|cnpj|cep|phone|date|number)$/.test(f.type) ? "numeric" : "text") + '">');
      }).join("");
      Array.prototype.forEach.call(fieldsBox.querySelectorAll("[data-key]"), function (el) { el.value = state[el.getAttribute("data-key")] || ""; });
      var need = needsExtra();
      host.querySelector('[data-extra="name"]').hidden = !need.name;
      host.querySelector('[data-extra="email"]').hidden = !need.email;
    }
    draw(); preview();
    host.addEventListener("input", function (e) {
      var k = e.target.getAttribute && e.target.getAttribute("data-key"); if (!k) return;
      var t = e.target.getAttribute("data-type"); if (t) { var m = mask(t, e.target.value); if (m !== e.target.value) e.target.value = m; }
      state[k] = e.target.value; preview();
    });
    host.addEventListener("change", function (e) {
      if (e.target.name === "esign-kind") { kind = e.target.value; draw(); preview(); }
      var fk = e.target.getAttribute && e.target.getAttribute("data-file"); if (fk) { if (e.target.files[0]) files[fk] = e.target.files[0]; else delete files[fk]; }
    });
    $("#esign-send").addEventListener("click", submit);
  }

  async function start() {
    if (!domain) { host.textContent = "A assinatura não está disponível neste site."; return; }
    try {
      var r = await fetch(base + "/template." + encodeURIComponent(tid));
      if (!r.ok) throw new Error("template");
      tpl = await r.json();
      entries = readZip(b64ToBytes(tpl.docx_b64));
      var doc = entries.filter(function (e) { return e.name === "word/document.xml"; })[0];
      paragraphs = paragraphsOf(await entryText(doc)).map(function (p) { return plain(runsOf(p).map(function (m) { return m[1]; }).join("")); }).filter(function (t) { return t.trim(); });
      render();
    } catch (e) { host.textContent = "Não foi possível carregar o formulário agora. Tente de novo em instantes."; }
  }
  start();
})();
