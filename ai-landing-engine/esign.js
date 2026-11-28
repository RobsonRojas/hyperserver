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
        var open = root.querySelector("[data-esign-open]");
        var form = root.querySelector("[data-esign-form]");
        var msg = root.querySelector("[data-esign-msg]");
        if (!domain || !open || !form || !msg) return;
        var busy = false;

        function say(text) { msg.textContent = text; }
        function base() { return "/api/esign/" + encodeURIComponent(domain); }

        open.addEventListener("click", function () {
            form.hidden = !form.hidden;
            open.setAttribute("aria-expanded", form.hidden ? "false" : "true");
            if (!form.hidden) { var first = form.querySelector("input"); if (first) first.focus(); }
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
                        open.hidden = true;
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
                                open.hidden = true;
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
