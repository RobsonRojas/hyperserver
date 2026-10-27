// Public abuse report form (openspec: add-compliance-and-abuse, 5.2). Posts JSON to /abuse/report and
// shows the case code the reporter keeps. Kept in its own file so the page works under the default CSP.
(function () {
    "use strict";
    var form = document.getElementById("report-form");
    var button = document.getElementById("submit");
    var result = document.getElementById("result");

    function show(kind, html) {
        result.className = "message " + kind;
        result.innerHTML = html;
    }

    function escapeText(value) {
        var div = document.createElement("div");
        div.textContent = value;
        return div.innerHTML;
    }

    form.addEventListener("submit", function (event) {
        event.preventDefault();
        var category = form.category.value;
        var target = form.target.value.trim();
        var description = form.description.value.trim();
        if (!category || !target || !description) {
            show("error", "Preencha o motivo, o endereço do site e a descrição.");
            return;
        }
        button.disabled = true;
        var body = {
            category: category,
            target: target,
            description: description,
            contact: form.contact.value.trim()
        };
        fetch("/abuse/report", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
            credentials: "omit"
        }).then(function (response) {
            return response.json().catch(function () { return {}; }).then(function (data) {
                return { ok: response.ok, status: response.status, data: data };
            });
        }).then(function (res) {
            if (res.ok) {
                var extra = body.contact
                    ? "Enviamos a confirmação para o e-mail informado."
                    : "Guarde este código para acompanhar a denúncia.";
                show("ok", "Denúncia recebida. Código do caso: <span class=\"code\">" +
                     escapeText(res.data.code) + "</span>. " + extra);
                form.reset();
            } else if (res.status === 429) {
                show("error", "Muitas denúncias seguidas a partir deste endereço. Tente novamente mais tarde.");
            } else {
                show("error", escapeText(res.data.error || "Não foi possível enviar a denúncia. Revise os dados e tente de novo."));
            }
        }).catch(function () {
            show("error", "Sem conexão com o servidor. Tente novamente.");
        }).then(function () {
            button.disabled = false;
        });
    });
})();
