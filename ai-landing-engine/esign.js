// Handler of the "Assinar documento" button (openspec: add-e-signature-providers, 4.1). No provider detail lives
// here: the edge answers with the signing link. Text from the server goes in with textContent only.
(function () {
    "use strict";
    var MESSAGES = {
        esign_token_invalid: "A página expirou. Recarregue e tente de novo.",
        esign_token_used: "Este pedido já foi enviado.",
        esign_rate_limited: "Muitos pedidos agora. Tente de novo mais tarde.",
        esign_unavailable: "A assinatura não está disponível agora. Tente de novo mais tarde.",
        esign_provider_missing: "A assinatura não está disponível neste site.",
        esign_document_missing: "A assinatura não está disponível neste site.",
        consent_required: "Aceite o uso dos dados para continuar.",
        invalid_signer: "Informe seu nome e um e-mail válido."
    };

    // Providers without a signing link are signed in their own embedded widget. The script address and the allowed hosts are
    // fixed here: nothing the server answers can choose which script this page loads.
    var CLICKSIGN_SCRIPT = "https://cdn-public-library.clicksign.com/embedded/embedded.min-2.1.0.js";
    var CLICKSIGN_HOSTS = ["https://app.clicksign.com", "https://sandbox.clicksign.com"];
    var UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

    // D4Sign has no script: its signing page is an iframe, whose address this page builds from fixed hosts, a validated document id
    // and what the visitor typed (the e-mail and name are not sent to us again).
    var D4SIGN_HOSTS = ["https://secure.d4sign.com.br", "https://sandbox.d4sign.com.br"];

    // gov.br has no signing API: the visitor downloads the document, signs it in the Assinador gov.br and sends the PDF back.
    // The address of the Assinador is fixed here; the server only provides the upload key (64 hex characters).
    var GOVBR_ASSINADOR = "https://assinador.iti.br/";
    var GOVBR_KEY = /^[0-9a-f]{64}$/i;
    var GOVBR_MESSAGES = {
        esign_signature_missing: "O arquivo não tem assinatura digital. Assine no Assinador gov.br e envie o arquivo que ele gera.",
        esign_not_pdf: "Envie o arquivo em PDF.",
        esign_file_invalid: "O arquivo não é válido ou é grande demais.",
        esign_storage_full: "Não foi possível guardar o arquivo agora. Fale com o responsável pelo site.",
        esign_key_expired: "O prazo deste pedido acabou. Recarregue a página e comece de novo.",
        esign_already_done: "Este documento já foi enviado."
    };

    function loadScript(src, ok, bad) {
        if (window.Clicksign) { ok(); return; }
        var el = document.createElement("script");
        el.src = src;
        el.async = true;
        el.onload = ok;
        el.onerror = bad;
        document.head.appendChild(el);
    }

    function init(root) {
        var domain = root.getAttribute("data-esign-domain");
        var own = root.querySelector("[data-esign-open]");
        // A button of the site's owner marked data-esign-trigger can open the form in place of the platform's own button.
        var triggers = own ? [own] : Array.prototype.slice.call(document.querySelectorAll("[data-esign-trigger]"));
        var form = root.querySelector("[data-esign-form]");
        var msg = root.querySelector("[data-esign-msg]");
        if (!domain || !triggers.length || !form || !msg) return;
        var busy = false;

        function say(text) { msg.textContent = text; }
        function base() { return "/api/esign/" + encodeURIComponent(domain); }

        // The owner's button can say where the signer's name and e-mail are already typed on the page
        // (data-esign-name-from / data-esign-email-from: a CSS selector). Only as field text, and never over what the visitor typed here.
        function prefill(btn) {
            [["name", "data-esign-name-from"], ["email", "data-esign-email-from"]].forEach(function (pair) {
                var list = btn.getAttribute(pair[1]);
                var target = form.elements[pair[0]];
                if (!list || !target || target.value) return;
                // Several candidate fields (separated by commas): the first one that has something typed wins.
                list.split(",").forEach(function (selector) {
                    if (target.value) return;
                    selector = selector.trim();
                    if (!selector) return;
                    try {
                        var source = document.querySelector(selector);
                        if (!source || form.contains(source)) return;
                        var value = ("value" in source ? source.value : source.textContent) || "";
                        value = String(value).trim().slice(0, 254);
                        if (value) target.value = value;
                    } catch (e) { /* an invalid selector is skipped */ }
                });
            });
        }

        triggers.forEach(function (open) {
            open.setAttribute("aria-controls", form.id || "esign-form");
            open.addEventListener("click", function (event) {
                if (!own) event.preventDefault();
                form.hidden = !form.hidden;
                if (!form.hidden) prefill(open);
                triggers.forEach(function (t) { t.setAttribute("aria-expanded", form.hidden ? "false" : "true"); });
                if (!form.hidden) { var first = form.querySelector("input"); if (first) first.focus(); }
            });
        });

        function fail(res, data) {
            var code = data && data.code;
            say(MESSAGES[code] || "Não foi possível iniciar a assinatura. Tente de novo.");
            busy = false;
            form.querySelector("button[type=submit]").disabled = false;
        }

        form.addEventListener("submit", function (event) {
            event.preventDefault();
            if (busy) return;  // a double click sends one request only
            var name = form.elements.name.value.trim();
            var email = form.elements.email.value.trim();
            if (!name || email.indexOf("@") < 1) { say(MESSAGES.invalid_signer); return; }
            if (!form.elements.consent.checked) { say(MESSAGES.consent_required); return; }
            busy = true;
            form.querySelector("button[type=submit]").disabled = true;
            say("Preparando a assinatura…");
            fetch(base() + "/token", { credentials: "same-origin" })
                .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
                .then(function (t) {
                    if (!t.ok || !t.d.t) { fail(t, t.d); return null; }
                    return fetch(base() + "/request", {
                        method: "POST",
                        credentials: "same-origin",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ t: t.d.t, signer: { name: name, email: email }, consent: true })
                    }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); });
                })
                .then(function (res) {
                    if (!res) return;
                    var embed = res.ok && res.d && res.d.embed;
                    if (embed && embed.provider === "govbr") {
                        if (!GOVBR_KEY.test(String(embed.key))) { fail(res, res.d); return; }
                        var steps = root.querySelector("[data-esign-embed]");
                        steps.textContent = "";
                        var list = document.createElement("ol");
                        var li1 = document.createElement("li");
                        var down = document.createElement("a");
                        down.href = base() + "/document." + embed.key;
                        down.textContent = "Baixe o documento";
                        down.setAttribute("download", "");
                        li1.appendChild(down);
                        var li2 = document.createElement("li");
                        var gov = document.createElement("a");
                        gov.href = GOVBR_ASSINADOR;
                        gov.target = "_blank";
                        gov.rel = "noopener noreferrer";
                        gov.textContent = "Assine no Assinador gov.br";
                        li2.appendChild(gov);
                        li2.appendChild(document.createTextNode(" (é preciso ter conta gov.br nível prata ou ouro). Baixe o arquivo assinado pelo ícone de download, sem usar a opção de imprimir."));
                        var li3 = document.createElement("li");
                        var pick = document.createElement("input");
                        pick.type = "file";
                        pick.accept = "application/pdf,.pdf";
                        pick.setAttribute("aria-label", "PDF assinado");
                        var send = document.createElement("button");
                        send.type = "button";
                        send.className = "esign-btn";
                        send.textContent = "Enviar o documento assinado";
                        li3.appendChild(pick);
                        li3.appendChild(send);
                        list.appendChild(li1); list.appendChild(li2); list.appendChild(li3);
                        steps.appendChild(list);
                        form.hidden = true;
                        triggers.forEach(function (t) { t.hidden = true; });
                        steps.hidden = false;
                        say("");
                        var sending = false;
                        send.addEventListener("click", function () {
                            if (sending) return;
                            var file = pick.files && pick.files[0];
                            if (!file) { say("Escolha o arquivo PDF assinado."); return; }
                            sending = true;
                            send.disabled = true;
                            say("Enviando…");
                            var reader = new FileReader();
                            reader.onerror = function () { sending = false; send.disabled = false; say(GOVBR_MESSAGES.esign_file_invalid); };
                            reader.onload = function () {
                                var data = String(reader.result || "");
                                var comma = data.indexOf(",");
                                fetch(base() + "/upload." + embed.key, {
                                    method: "POST",
                                    credentials: "same-origin",
                                    headers: { "Content-Type": "application/json" },
                                    body: JSON.stringify({ pdf_b64: comma < 0 ? "" : data.slice(comma + 1) })
                                }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
                                  .then(function (r) {
                                      if (r.ok) { say("Documento assinado recebido. Obrigado!"); pick.disabled = true; return; }
                                      sending = false; send.disabled = false;
                                      say(GOVBR_MESSAGES[r.d && r.d.code] || "Não foi possível enviar o arquivo. Tente de novo.");
                                  })
                                  .catch(function () { sending = false; send.disabled = false; say("Não foi possível enviar o arquivo. Tente de novo."); });
                            };
                            reader.readAsDataURL(file);
                        });
                        return;
                    }
                    if (embed && embed.provider === "d4sign") {
                        if (D4SIGN_HOSTS.indexOf(embed.host) === -1 || !UUID.test(String(embed.document))) { fail(res, res.d); return; }
                        var holder = root.querySelector("[data-esign-embed]");
                        var frame = document.createElement("iframe");
                        frame.src = embed.host + "/embed/viewblob/" + embed.document + "?email=" + encodeURIComponent(email) + "&display_name=" + encodeURIComponent(name);
                        frame.title = "Assinatura do documento";
                        frame.setAttribute("allow", "geolocation");
                        frame.style.cssText = "border:0;width:100%;min-height:520px";
                        window.addEventListener("message", function (event) {
                            // Only the signing page we framed may talk to this one; its word is a convenience (the owner's state comes from the webhook).
                            if (event.origin !== embed.host) return;
                            if (event.data === "signed") say("Assinatura concluída. Obrigado!");
                            else if (event.data === "wrong-data") say("Os dados informados não conferem. Confira o nome e o e-mail.");
                        });
                        form.hidden = true;
                        triggers.forEach(function (t) { t.hidden = true; });
                        holder.hidden = false;
                        holder.appendChild(frame);
                        say("");
                        return;
                    }
                    if (embed) {
                        if (embed.provider !== "clicksign" || !UUID.test(String(embed.signer_id)) || CLICKSIGN_HOSTS.indexOf(embed.endpoint) === -1) { fail(res, res.d); return; }
                        say("Carregando o assinador…");
                        loadScript(CLICKSIGN_SCRIPT, function () {
                            var box = root.querySelector("[data-esign-embed]");
                            try {
                                var widget = new window.Clicksign(embed.signer_id);
                                widget.endpoint = embed.endpoint;
                                widget.origin = window.location.origin;
                                widget.on("signed", function () {
                                    // The browser event is only a convenience: the state the owner sees comes from the provider's webhook.
                                    say("Assinatura concluída. Obrigado!");
                                });
                                form.hidden = true;
                                triggers.forEach(function (t) { t.hidden = true; });
                                box.hidden = false;
                                widget.mount(box.id);
                                say("");
                            } catch (e) { fail(null, null); }
                        }, function () { fail(null, null); });
                        return;
                    }
                    var url = res.ok && res.d && res.d.sign_url;
                    if (!url || url.indexOf("https://") !== 0) { fail(res, res.d); return; }
                    say("Abrindo o assinador…");
                    window.location.assign(url);
                })
                .catch(function () { fail(null, null); });
        });
    }

    var roots = document.querySelectorAll("[data-esign-domain]");
    for (var i = 0; i < roots.length; i++) init(roots[i]);
})();
