// Moderation screens (openspec: add-compliance-and-abuse, 5.1). Uses the session token the panel keeps
// in localStorage and the moderation API. Text from cases and reports is always written with textContent.
(function () {
    "use strict";

    var currentCode = null;

    function $(id) { return document.getElementById(id); }

    function token() {
        try { return localStorage.getItem("token") || ""; } catch (e) { return ""; }
    }

    function api(method, path, body) {
        var headers = { "Content-Type": "application/json" };
        var t = token();
        if (t) headers["Authorization"] = "Bearer " + t;
        return fetch(path, {
            method: method,
            headers: headers,
            body: body === undefined ? undefined : JSON.stringify(body)
        }).then(function (response) {
            return response.json().catch(function () { return {}; }).then(function (data) {
                return { status: response.status, data: data };
            });
        });
    }

    function say(id, ok, text) {
        var el = $(id);
        el.className = "msg " + (ok ? "ok" : "err");
        el.textContent = text;
    }

    function failure(res, fallback) {
        if (res.status === 401) return "Sessão expirada. Entre pelo painel de novo.";
        if (res.status === 403) return "Sua conta não tem permissão de moderação.";
        return (res.data && res.data.error) || fallback;
    }

    function cell(text) {
        var td = document.createElement("td");
        td.textContent = text == null ? "" : String(text);
        return td;
    }

    function when(epoch) {
        if (!epoch) return "";
        return new Date(epoch * 1000).toLocaleString("pt-BR");
    }

    function cellNode(node) {
        var td = document.createElement("td");
        td.appendChild(node);
        return td;
    }

    function button(label, handler, className) {
        var b = document.createElement("button");
        b.textContent = label;
        b.className = className || "secondary";
        b.addEventListener("click", handler);
        return b;
    }

    // ---- Queue ----
    function loadQueue() {
        api("GET", "/api/moderation/cases").then(function (res) {
            if (res.status === 401 || res.status === 403) {
                showSignedOut();
                return;
            }
            if (res.status !== 200) { say("case-msg", false, failure(res, "Não foi possível carregar a fila.")); return; }
            var body = $("queue-body");
            body.textContent = "";
            $("queue-count").textContent = res.data.cases.length + " caso(s) aberto(s) ou em análise";
            res.data.cases.forEach(function (c) {
                var tr = document.createElement("tr");
                tr.className = "clickable";
                tr.tabIndex = 0;
                tr.appendChild(cell(c.code));
                tr.appendChild(cell(c.category));
                tr.appendChild(cell(c.target));
                tr.appendChild(cell(c.priority === "urgent" ? "urgente" : "normal"));
                tr.appendChild(cell(when(c.due_at)));
                tr.appendChild(cell(c.status === "in_review" ? "em análise" : "aberto"));
                tr.addEventListener("click", function () { openCase(c.code); });
                tr.addEventListener("keydown", function (e) { if (e.key === "Enter") openCase(c.code); });
                body.appendChild(tr);
            });
            if (!res.data.cases.length) {
                var empty = document.createElement("tr");
                var td = cell("Nenhuma denúncia na fila.");
                td.colSpan = 6;
                empty.appendChild(td);
                body.appendChild(empty);
            }
        });
    }

    // ---- Case ----
    function openCase(code) {
        currentCode = code;
        $("case-msg").textContent = "";
        api("GET", "/api/moderation/cases/" + encodeURIComponent(code)).then(function (res) {
            if (res.status !== 200) { say("case-msg", false, failure(res, "Caso não encontrado.")); return; }
            var c = res.data;
            $("case-empty").classList.add("hidden");
            $("case-body").classList.remove("hidden");
            $("case-code").textContent = c.code;
            $("case-status").textContent = c.status === "in_review" ? "em análise" : c.status === "open" ? "aberto" :
                c.status === "actioned" ? "com medida" : "encerrado";
            $("case-hold").textContent = c.on_hold ? "retenção legal ativa" : "";
            $("case-meta").textContent = "Motivo: " + c.category + " · alvo: " + c.target + " · prazo: " +
                when(c.due_at) + " · responsável: " + (c.assignee_id || "ninguém");
            $("case-description").textContent = c.description;
            $("case-contact").textContent = c.contact ? "Contato do denunciante: " + c.contact : "Sem contato do denunciante.";
            $("case-notes").textContent = c.notes || "—";
            var list = $("case-events");
            list.textContent = "";
            c.events.forEach(function (e) {
                var li = document.createElement("li");
                li.textContent = e.created_at + " · " + e.event + (e.detail ? " · " + e.detail : "");
                list.appendChild(li);
            });
            if (!c.events.length) {
                var none = document.createElement("li");
                none.textContent = "Ainda sem movimentações.";
                list.appendChild(none);
            }
            var closed = c.status === "actioned" || c.status === "dismissed";
            ["warn", "path-block", "suspend", "dismiss"].forEach(function (id) { $(id).disabled = closed; });
        });
    }

    function caseAction(path, body, okText, afterOk) {
        if (!currentCode) return;
        api("POST", "/api/moderation/cases/" + encodeURIComponent(currentCode) + path, body).then(function (res) {
            if (res.status >= 200 && res.status < 300) {
                say("case-msg", true, okText);
                if (afterOk) afterOk(res);
                openCase(currentCode);
                loadQueue();
            } else {
                say("case-msg", false, failure(res, "Não foi possível concluir a ação."));
            }
        });
    }

    function confirmed(text) {
        return window.confirm(text);
    }

    // ---- Suspensions ----
    function loadSuspensions() {
        api("GET", "/api/moderation/suspensions").then(function (res) {
            if (res.status !== 200) { say("suspension-msg", false, failure(res, "Não foi possível carregar.")); return; }
            var body = $("suspension-body");
            body.textContent = "";
            res.data.suspensions.forEach(function (s) {
                var tr = document.createElement("tr");
                tr.appendChild(cell("site"));
                tr.appendChild(cell(s.domain));
                tr.appendChild(cell(s.reason));
                tr.appendChild(cell(s.created_at));
                tr.appendChild(cellNode(button("Restaurar", function () {
                    var reason = window.prompt("Motivo para restaurar " + s.domain + ":");
                    if (!reason) return;
                    api("POST", "/api/moderation/suspensions/" + encodeURIComponent(s.domain) + "/lift", { reason: reason })
                        .then(function (r) {
                            say("suspension-msg", r.status === 200, r.status === 200 ? "Site restaurado." : failure(r, "Falha ao restaurar."));
                            loadSuspensions();
                        });
                })));
                body.appendChild(tr);
            });
            res.data.path_blocks.forEach(function (p) {
                var tr = document.createElement("tr");
                tr.appendChild(cell("caminho"));
                tr.appendChild(cell(p.domain + p.path));
                tr.appendChild(cell(p.reason));
                tr.appendChild(cell(p.created_at));
                tr.appendChild(cellNode(button("Liberar", function () {
                    var reason = window.prompt("Motivo para liberar " + p.domain + p.path + ":");
                    if (!reason) return;
                    api("POST", "/api/moderation/path-blocks/" + p.id + "/lift", { reason: reason }).then(function (r) {
                        say("suspension-msg", r.status === 200, r.status === 200 ? "Caminho liberado." : failure(r, "Falha ao liberar."));
                        loadSuspensions();
                    });
                })));
                body.appendChild(tr);
            });
            if (!res.data.suspensions.length && !res.data.path_blocks.length) {
                var empty = document.createElement("tr");
                var td = cell("Nenhuma suspensão ou bloqueio ativo.");
                td.colSpan = 5;
                empty.appendChild(td);
                body.appendChild(empty);
            }
        });
    }

    // ---- Audit ----
    function verifyAudit() {
        api("GET", "/api/moderation/audit").then(function (res) {
            if (res.status !== 200) { say("audit-msg", false, failure(res, "Não foi possível verificar.")); return; }
            say("audit-msg", res.data.intact,
                (res.data.intact ? "Cadeia íntegra" : "ATENÇÃO: a cadeia foi alterada") + " — " + res.data.rows + " registro(s).");
        });
    }

    // ---- Incidents ----
    function loadIncidents() {
        api("GET", "/api/moderation/incidents").then(function (res) {
            if (res.status !== 200) { say("incident-msg", false, failure(res, "Não foi possível carregar.")); return; }
            var list = $("incident-list");
            list.textContent = "";
            res.data.incidents.forEach(function (inc) {
                var box = document.createElement("div");
                box.className = "stack";
                var head = document.createElement("div");
                head.appendChild(cellText("strong", "#" + inc.id + " · " + inc.severity + " · " + inc.scope));
                head.appendChild(document.createTextNode(" "));
                var state = document.createElement("span");
                state.className = "pill";
                state.textContent = inc.closed_at ? "encerrado" : "aberto";
                head.appendChild(state);
                box.appendChild(head);
                var summary = document.createElement("pre");
                summary.textContent = inc.summary;
                box.appendChild(summary);
                var timeline = document.createElement("ol");
                timeline.className = "events";
                inc.timeline.forEach(function (e) {
                    var li = document.createElement("li");
                    li.textContent = e.at + " · linha do tempo · " + e.text;
                    timeline.appendChild(li);
                });
                inc.actions.forEach(function (e) {
                    var li = document.createElement("li");
                    li.textContent = e.at + " · ação · " + e.text;
                    timeline.appendChild(li);
                });
                box.appendChild(timeline);
                if (!inc.closed_at) {
                    var row = document.createElement("div");
                    row.className = "row";
                    var kind = document.createElement("select");
                    kind.setAttribute("aria-label", "Tipo de registro");
                    kind.innerHTML = "<option value=\"timeline\">Linha do tempo</option><option value=\"action\">Ação</option>";
                    var text = document.createElement("input");
                    text.placeholder = "Texto";
                    text.setAttribute("aria-label", "Texto do registro");
                    row.appendChild(kind);
                    row.appendChild(text);
                    row.appendChild(button("Registrar", function () {
                        if (!text.value.trim()) return;
                        api("POST", "/api/moderation/incidents/" + inc.id + "/entries",
                            { kind: kind.value, text: text.value.trim() }).then(function (r) {
                            say("incident-msg", r.status === 200, r.status === 200 ? "Registro adicionado." : failure(r, "Falha ao registrar."));
                            loadIncidents();
                        });
                    }));
                    row.appendChild(button("Encerrar incidente", function () {
                        if (!confirmed("Encerrar o incidente #" + inc.id + "? Não será possível registrar mais entradas.")) return;
                        api("POST", "/api/moderation/incidents/" + inc.id + "/close", {}).then(function (r) {
                            say("incident-msg", r.status === 200, r.status === 200 ? "Incidente encerrado." : failure(r, "Falha ao encerrar."));
                            loadIncidents();
                        });
                    }, "danger"));
                    box.appendChild(row);
                }
                list.appendChild(box);
            });
            if (!res.data.incidents.length) {
                var none = document.createElement("p");
                none.className = "muted";
                none.textContent = "Nenhum incidente registrado.";
                list.appendChild(none);
            }
        });
    }

    function cellText(tag, text) {
        var el = document.createElement(tag);
        el.textContent = text;
        return el;
    }

    // ---- Retention ----
    function retention(apply) {
        api("POST", "/api/moderation/retention", { apply: apply }).then(function (res) {
            if (res.status !== 200) { say("retention-msg", false, failure(res, "Não foi possível consultar.")); return; }
            $("retention-mode").textContent = res.data.mode === "enforce" ? "expurgo ativo" : "somente relatório";
            var text = (apply && res.data.applied ? "Expurgados: " : "Elegíveis: ") + res.data.cases + " caso(s), " +
                res.data.notifications + " notificação(ões). Em retenção legal: " + res.data.held + ".";
            if (apply && !res.data.applied) text += " Nada foi apagado: o modo é somente relatório.";
            say("retention-msg", true, text);
        });
    }

    // ---- Subprocessors ----
    function loadSubprocessors() {
        fetch("/api/privacy/subprocessors").then(function (response) {
            return response.json().then(function (data) { return { ok: response.ok, data: data }; });
        }).then(function (res) {
            if (!res.ok) return;
            $("sub-version").textContent = res.data.version;
            var body = $("sub-body");
            body.textContent = "";
            res.data.subprocessors.forEach(function (s) {
                var tr = document.createElement("tr");
                tr.appendChild(cell(s.name));
                tr.appendChild(cell(s.role));
                tr.appendChild(cell(s.data));
                tr.appendChild(cell(s.location));
                body.appendChild(tr);
            });
        });
    }

    function showSignedOut() {
        $("signed-out").classList.remove("hidden");
        $("app").classList.add("hidden");
    }

    // ---- Wiring ----
    function wire() {
        $("refresh-queue").addEventListener("click", loadQueue);
        $("refresh-suspensions").addEventListener("click", loadSuspensions);
        $("refresh-incidents").addEventListener("click", loadIncidents);
        $("verify-audit").addEventListener("click", verifyAudit);
        $("retention-report").addEventListener("click", function () { retention(false); });
        $("retention-apply").addEventListener("click", function () {
            if (!confirmed("Aplicar o expurgo agora? Os dados pessoais de casos encerrados vencidos serão apagados.")) return;
            retention(true);
        });

        $("assign").addEventListener("click", function () {
            var raw = $("assignee").value;
            if (raw === "") return say("case-msg", false, "Informe o id do responsável.");
            caseAction("/assign", { assignee_id: Number(raw) }, "Responsável atribuído.");
        });
        $("in-review").addEventListener("click", function () {
            caseAction("/state", { status: "in_review" }, "Caso marcado como em análise.");
        });
        $("add-note").addEventListener("click", function () {
            var text = $("note").value.trim();
            if (!text) return say("case-msg", false, "A nota está vazia.");
            caseAction("/notes", { text: text }, "Nota adicionada.", function () { $("note").value = ""; });
        });
        $("warn").addEventListener("click", function () {
            var domain = $("warn-domain").value.trim();
            var reason = $("warn-reason").value.trim();
            if (!domain || !reason) return say("case-msg", false, "Informe o domínio e o motivo.");
            caseAction("/warn", { domain: domain, reason: reason }, "Aviso registrado e enviado ao dono.");
        });
        $("path-block").addEventListener("click", function () {
            var domain = $("block-domain").value.trim();
            var path = $("block-path").value.trim();
            var reason = $("block-reason").value.trim();
            if (!domain || !path || !reason) return say("case-msg", false, "Informe o domínio, o caminho e o motivo.");
            if (!confirmed("Bloquear " + path + " em " + domain + "? Só esse caminho sai do ar.")) return;
            caseAction("/path-block", { domain: domain, path: path, reason: reason }, "Caminho bloqueado.");
        });
        $("suspend").addEventListener("click", function () {
            var domain = $("suspend-domain").value.trim();
            var reason = $("suspend-reason").value.trim();
            if (!domain || !reason) return say("case-msg", false, "Informe o domínio e o motivo.");
            if (!confirmed("Suspender " + domain + " inteiro? O site sai do ar para os visitantes.")) return;
            caseAction("/suspend", { domain: domain, reason: reason }, "Site suspenso.");
        });
        $("dismiss").addEventListener("click", function () {
            var reason = $("dismiss-reason").value.trim();
            if (!reason) return say("case-msg", false, "Informe o motivo do encerramento.");
            caseAction("/dismiss", { reason: reason }, "Denúncia encerrada.");
        });
        $("hold").addEventListener("click", function () {
            var reason = $("hold-reason").value.trim();
            if (!reason) return say("case-msg", false, "Informe o motivo da retenção.");
            caseAction("/hold", { reason: reason }, "Retenção legal ativada.");
        });
        $("release").addEventListener("click", function () {
            var reason = $("hold-reason").value.trim() || "Liberado pelo moderador.";
            caseAction("/hold/release", { reason: reason }, "Retenção legal liberada.");
        });

        $("open-incident").addEventListener("click", function () {
            var body = {
                severity: $("incident-severity").value,
                scope: $("incident-scope").value.trim(),
                summary: $("incident-summary").value.trim()
            };
            if (!body.scope || !body.summary) return say("incident-msg", false, "Informe o escopo e o resumo.");
            api("POST", "/api/moderation/incidents", body).then(function (res) {
                say("incident-msg", res.status === 201, res.status === 201 ? "Incidente registrado." : failure(res, "Falha ao registrar."));
                if (res.status === 201) {
                    $("incident-scope").value = "";
                    $("incident-summary").value = "";
                    loadIncidents();
                }
            });
        });
    }

    if (!token()) {
        showSignedOut();
        return;
    }
    wire();
    loadQueue();
    loadSuspensions();
    loadIncidents();
    loadSubprocessors();
    retention(false);
})();
