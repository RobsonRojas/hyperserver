// Per-site settings for the owner (openspec: add-growth-features, 4.1). Uses the panel's session token
// from localStorage and the site APIs for the form, SEO, leads and analytics. Server text goes in with textContent.
(function () {
    "use strict";

    var currentDomain = null;

    function $(id) { return document.getElementById(id); }

    function token() {
        try { return localStorage.getItem("token") || ""; } catch (e) { return ""; }
    }

    function api(method, path, body, raw) {
        var headers = {};
        var t = token();
        if (t) headers["Authorization"] = "Bearer " + t;
        if (body !== undefined && !raw) headers["Content-Type"] = "application/json";
        return fetch(path, {
            method: method,
            headers: headers,
            body: body === undefined ? undefined : (raw ? body : JSON.stringify(body))
        }).then(function (response) {
            return response.text().then(function (text) {
                var data = null;
                if (text) { try { data = JSON.parse(text); } catch (e) { data = { raw: text }; } }
                return { status: response.status, ok: response.ok, data: data, response: response };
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
        if (res.status === 403) return "Você não é o dono deste site.";
        if (res.status === 422 && res.data) {
            if (res.data.errors) return "Revise os campos: " + Object.keys(res.data.errors).join(", ") + ".";
            if (res.data.error) return res.data.error;
        }
        return (res.data && res.data.error) || fallback;
    }

    function checked(selector) {
        return Array.prototype.map.call(document.querySelectorAll(selector + ":checked"), function (el) { return el.value; });
    }

    function setChecked(selector, values) {
        Array.prototype.forEach.call(document.querySelectorAll(selector), function (el) {
            el.checked = values.indexOf(el.value) !== -1;
        });
    }

    function cell(text) {
        var td = document.createElement("td");
        td.textContent = text == null ? "" : String(text);
        return td;
    }

    function when(text) { return text ? String(text) : ""; }

    // ---- Sites ----
    function loadSites() {
        api("GET", "/api/sites").then(function (res) {
            if (res.status === 401) { showSignedOut(); return; }
            var select = $("site-select");
            select.textContent = "";
            var sites = Array.isArray(res.data) ? res.data : [];
            sites.forEach(function (site) {
                var option = document.createElement("option");
                option.value = site.domain;
                option.textContent = (site.name || site.domain) + " — " + site.domain;
                select.appendChild(option);
            });
            if (!sites.length) {
                $("site-note").textContent = "Você ainda não tem sites. Crie um no painel.";
                return;
            }
            select.addEventListener("change", function () { openSite(select.value); });
            openSite(sites[0].domain);
        });
    }

    function openSite(domain) {
        currentDomain = domain;
        $("site-note").textContent = "";
        loadForm();
        loadSeo();
        loadLeads();
        loadAnalytics();
    }

    // ---- Form ----
    function loadForm() {
        api("GET", "/api/sites/" + encodeURIComponent(currentDomain) + "/form").then(function (res) {
            if (!res.ok) { say("form-msg", false, failure(res, "Não foi possível carregar o formulário.")); return; }
            var f = res.data;
            $("form-enabled").checked = !!f.enabled;
            setChecked(".field", f.fields || []);
            setChecked(".required", f.required || []);
            $("consent-text").value = f.consent_text || "";
            $("consent-version").value = f.consent_version || "v1";
            $("notify-email").value = f.notify_email || "";
            $("retention-days").value = f.retention_days || 365;
            say("form-msg", true, "");
            $("form-msg").textContent = "";
        });
    }

    function saveForm() {
        var fields = checked(".field");
        var body = {
            enabled: $("form-enabled").checked,
            fields: fields,
            required: checked(".required").filter(function (f) { return fields.indexOf(f) !== -1; }),
            consent_text: $("consent-text").value.trim(),
            consent_version: $("consent-version").value.trim() || "v1",
            notify_email: $("notify-email").value.trim(),
            retention_days: Number($("retention-days").value)
        };
        api("PUT", "/api/sites/" + encodeURIComponent(currentDomain) + "/form", body).then(function (res) {
            if (res.ok) { say("form-msg", true, "Formulário salvo. A página foi publicada de novo."); }
            else say("form-msg", false, failure(res, "Não foi possível salvar o formulário."));
        });
    }

    // ---- SEO ----
    function loadSeo() {
        api("GET", "/api/sites/" + encodeURIComponent(currentDomain) + "/seo").then(function (res) {
            if (!res.ok) { say("seo-msg", false, failure(res, "Não foi possível carregar o SEO.")); return; }
            var seo = res.data.seo || {};
            $("seo-verification").value = seo.verification || "";
            $("seo-canonical").value = seo.canonical || "";
            $("seo-robots").value = seo.robots || "";
            $("seo-status").textContent = res.data.verification_served
                ? "Verificação ativa: a tag está na página inicial do site."
                : "Verificação não configurada.";
            $("seo-msg").textContent = "";
        });
    }

    function saveSeo() {
        var body = {
            verification: $("seo-verification").value.trim(),
            canonical: $("seo-canonical").value.trim(),
            robots: $("seo-robots").value
        };
        api("PUT", "/api/sites/" + encodeURIComponent(currentDomain) + "/seo", body).then(function (res) {
            if (res.ok) { say("seo-msg", true, "SEO salvo. A página foi publicada de novo."); loadSeo(); }
            else say("seo-msg", false, failure(res, "Não foi possível salvar o SEO."));
        });
    }

    // ---- Leads ----
    function loadLeads() {
        api("GET", "/api/sites/" + encodeURIComponent(currentDomain) + "/leads").then(function (res) {
            if (!res.ok) { say("leads-msg", false, failure(res, "Não foi possível carregar os leads.")); return; }
            var body = $("leads-body");
            body.textContent = "";
            res.data.leads.forEach(function (lead) {
                var tr = document.createElement("tr");
                tr.appendChild(cell(when(lead.created_at)));
                tr.appendChild(cell(lead.name));
                tr.appendChild(cell(lead.email));
                tr.appendChild(cell(lead.phone));
                tr.appendChild(cell(lead.message));
                var td = document.createElement("td");
                var del = document.createElement("button");
                del.className = "danger";
                del.textContent = "Excluir";
                del.addEventListener("click", function () {
                    if (!window.confirm("Excluir este lead? Esta ação não pode ser desfeita.")) return;
                    api("DELETE", "/api/leads/" + lead.id).then(function (r) {
                        say("leads-msg", r.ok, r.ok ? "Lead excluído." : failure(r, "Não foi possível excluir."));
                        loadLeads();
                    });
                });
                td.appendChild(del);
                tr.appendChild(td);
                body.appendChild(tr);
            });
            if (!res.data.leads.length) {
                var empty = document.createElement("tr");
                var none = cell("Nenhum lead ainda.");
                none.colSpan = 6;
                empty.appendChild(none);
                body.appendChild(empty);
            }
        });
    }

    function exportLeads() {
        var path = "/api/sites/" + encodeURIComponent(currentDomain) + "/leads.csv";
        var headers = {};
        var t = token();
        if (t) headers["Authorization"] = "Bearer " + t;
        fetch(path, { headers: headers }).then(function (response) {
            if (!response.ok) { say("leads-msg", false, "Não foi possível exportar."); return null; }
            return response.blob();
        }).then(function (blob) {
            if (!blob) return;
            var url = URL.createObjectURL(blob);
            var link = document.createElement("a");
            link.href = url;
            link.download = currentDomain + "-leads.csv";
            document.body.appendChild(link);
            link.click();
            link.remove();
            URL.revokeObjectURL(url);
        });
    }

    // ---- Analytics ----
    function loadAnalytics() {
        api("GET", "/api/sites/" + encodeURIComponent(currentDomain) + "/analytics").then(function (res) {
            if (!res.ok) return;
            $("stat-views").textContent = String(res.data.views);
            $("stat-visitors").textContent = String(res.data.visitors);
            var body = $("pages-body");
            body.textContent = "";
            (res.data.top_pages || []).forEach(function (page) {
                var tr = document.createElement("tr");
                tr.appendChild(cell(page.name));
                tr.appendChild(cell(page.views));
                body.appendChild(tr);
            });
            var labels = { none: "direto", internal: "interno", search: "busca", social: "rede social", other: "outro",
                           desktop: "computador", mobile: "celular" };
            fillRows("referrers-body", res.data.referrers || [], labels);
            fillRows("devices-body", res.data.devices || [], labels);
        });
    }

    function fillRows(bodyId, rows, labels) {
        var body = $(bodyId);
        body.textContent = "";
        rows.forEach(function (row) {
            var tr = document.createElement("tr");
            tr.appendChild(cell(labels[row.name] || row.name));
            tr.appendChild(cell(row.views));
            body.appendChild(tr);
        });
    }

    function downloadCsv(path, fileName) {
        var headers = {};
        var t = token();
        if (t) headers["Authorization"] = "Bearer " + t;
        fetch(path, { headers: headers }).then(function (response) {
            if (!response.ok) { say("leads-msg", false, "Não foi possível exportar."); return null; }
            return response.blob();
        }).then(function (blob) {
            if (!blob) return;
            var url = URL.createObjectURL(blob);
            var link = document.createElement("a");
            link.href = url;
            link.download = fileName;
            document.body.appendChild(link);
            link.click();
            link.remove();
            URL.revokeObjectURL(url);
        });
    }

    function showSignedOut() {
        $("signed-out").classList.remove("hidden");
        $("app").classList.add("hidden");
    }

    if (!token()) {
        showSignedOut();
        return;
    }
    $("form-save").addEventListener("click", saveForm);
    $("seo-save").addEventListener("click", saveSeo);
    $("leads-refresh").addEventListener("click", loadLeads);
    $("leads-export").addEventListener("click", exportLeads);
    $("analytics-export").addEventListener("click", function () {
        downloadCsv("/api/sites/" + encodeURIComponent(currentDomain) + "/analytics.csv", currentDomain + "-visitas.csv");
    });
    loadSites();
})();
