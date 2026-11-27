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
