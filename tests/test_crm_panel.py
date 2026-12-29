"""The CRM screen of the admin panel in a real browser (openspec: add-two-screen-intake-template, group 5).

Starts its own edge and drives the panel in headless Chrome through tests/panel_driver.js (Node's built-in WebSocket, no
packages). Skipped when Chrome or Node is missing. Run from the repository root after building edge-host:
    python3 -m unittest tests.test_crm_panel
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest

from tests.test_crm import ADMIN, BINARY, OUTPUT, CrmBase, call, crm_token, start_edge, stop_edge
import tests.test_crm_attachments as attachments

PDF, PORT = attachments.PDF, attachments.PORT

CHROME = os.environ.get("CHROME_BINARY") or shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
NODE = shutil.which("node")
DRIVER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "panel_driver.js")


class PanelTests(CrmBase):
    port = PORT
    workdir = ""
    proc = None
    # Reuse the attachment tests' helpers without inheriting (and re-running) their tests.
    intake = attachments.AttachmentTests.intake
    send = attachments.AttachmentTests.send
    rows = attachments.AttachmentTests.rows

    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest(f"edge_host binary not found at {BINARY}; build it first")
        if not CHROME or not NODE:
            raise unittest.SkipTest("Chrome and Node are needed to drive the panel")
        cls.workdir = tempfile.mkdtemp(prefix="crm-panel-")
        cls.proc = start_edge(PORT, cls.workdir, {"ESIGN_API_BASE_ZAPSIGN": "http://127.0.0.1:1", "IMPORT_ALLOW_LOOPBACK": "1"})  # a dead provider: requests end as "error"
        cls.addClassCleanup(stop_edge, cls.proc)

    @classmethod
    def tearDownClass(cls):
        stop_edge(cls.proc)
        for domain in cls.domains:
            shutil.rmtree(os.path.join(OUTPUT, domain), ignore_errors=True)
        shutil.rmtree(cls.workdir, ignore_errors=True)

    def drive(self, scenario):
        result = subprocess.run([NODE, DRIVER, CHROME, f"http://127.0.0.1:{PORT}", json.dumps(scenario)],
                                capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        out = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual(out["errors"], [], "the panel raised errors in the browser")
        return out

    def login(self, token):
        return token

    def test_triagem_setup_creates_and_publishes_both_forms(self):
        token, domain = self.owner_site(template="triagem")
        self.enable(token, domain)
        out = self.drive({"token": token, "setup": {"domain": domain}})["steps"]
        self.assertIn("formulario-a.html", out["setup_text"])
        self.assertIn("formulario-b.html", out["setup_text"])
        self.assertEqual(out["forms_after"], 2)
        self.assertTrue(out["setup_gone"])
        _, state = call("GET", f"/api/sites/{domain}/crm", token=token, port=PORT)
        pages = sorted((f["page"], f["template"], f["published"]) for f in state["forms"])
        self.assertEqual(pages, [("formulario-a.html", "quote", True), ("formulario-b.html", "contact", True)])
        home = call("GET", f"/site/{domain}/index.html", port=PORT)[1]
        self.assertNotIn("intake-button--off", home)    # both buttons now lead to a form

    def test_setup_box_is_only_for_the_triagem_template(self):
        token, domain = self.owner_site(template="salon")
        self.enable(token, domain)
        try:
            self.drive({"token": token, "setup": {"domain": domain}})
        except AssertionError as exc:
            self.assertIn("timeout", str(exc))
            return
        self.fail("the triagem box appeared on a site of another template")

    def test_file_field_options_appear_when_the_type_is_file(self):
        token, domain = self.owner_site()
        self.enable(token, domain)
        self.create_form(token, domain)
        out = self.drive({"token": token, "fileField": {"domain": domain}})["steps"]
        self.assertFalse(out["options_before"])
        self.assertTrue(out["options_after"])
        self.assertEqual(out["option_inputs"], 2)

    def test_owner_sees_the_attachment_and_downloads_it(self):
        token, domain, form, t = self.intake()
        self.assertEqual(self.send(domain, form["id"], t, [("cv", "Currículo da Ana.pdf", PDF)])[0], 202)
        out = self.drive({"token": token, "attachment": {"domain": domain}})["steps"]
        self.assertIn("Currículo da Ana.pdf", out["attachment_text"])
        self.assertIn("PDF", out["attachment_text"])
        self.assertEqual(out["saved"]["name"], "Currículo da Ana.pdf")
        self.assertEqual(out["saved"]["size"], len(PDF))
        self.assertFalse(out["token_in_url"])
        self.assertTrue(self.rows("SELECT id FROM crm_audit WHERE site = ? AND action = 'crm_download'", (domain,)))

    def test_records_can_be_filtered_by_form(self):
        token, domain, form_a, t_a = self.intake()
        form_b = self.create_form(token, domain, fields=[{"key": "name", "label": "Nome", "type": "text", "required": True}])
        t_b = crm_token(call("GET", f"/site/{domain}/index.html", port=PORT)[1], form_b["id"])
        time.sleep(2.6)
        self.assertEqual(self.send(domain, form_a["id"], t_a, [("cv", "a.pdf", PDF)], fields={"name": "Da A"})[0], 202)
        self.assertEqual(self.send(domain, form_b["id"], t_b, [], fields={"name": "Da B"})[0], 202)
        out = self.drive({"token": token, "filter": {"domain": domain, "form": form_b["id"], "total": 2, "expected": 1}})["steps"]
        self.assertEqual(out["rows_all"], 2)
        self.assertEqual(out["form_options"], 3)          # "all" plus the two forms
        self.assertEqual(out["rows_filtered"], 1)
        listed = call("GET", f"/api/sites/{domain}/crm/records?form={form_b['id']}", token=token, port=PORT)[1]["records"]
        self.assertEqual([r["form_id"] for r in listed], [form_b["id"]])

    def test_a_site_with_the_crm_off_says_so_and_keeps_the_records_available(self):
        token, domain, form, t = self.intake()
        self.assertEqual(self.send(domain, form["id"], t, [("cv", "a.pdf", PDF)])[0], 202)
        on = self.drive({"token": token, "on": {"domain": domain}})["steps"]
        self.assertFalse(on["notice_when_on"])
        self.enable(token, domain, enabled=False)
        off = self.drive({"token": token, "off": {"domain": domain, "rows": 1}})["steps"]
        self.assertIn("desligado", off["off_notice"])
        self.assertEqual(off["rows_when_off"], 1)          # records already received stay available to the owner

    def test_each_signature_provider_shows_its_own_fields(self):
        token, domain = self.owner_site()
        self.enable(token, domain)
        fields = self.drive({"token": token, "esignFields": {"domain": domain}})["steps"]["fields"]
        self.assertEqual(fields["zapsign"], {"token": True, "d4": False, "ds": False, "click": False, "au": False, "key_is_secret": True})
        self.assertEqual((fields["clicksign"]["token"], fields["clicksign"]["click"]), (True, True))
        self.assertEqual((fields["d4sign"]["token"], fields["d4sign"]["d4"], fields["d4sign"]["ds"]), (True, True, False))
        self.assertEqual((fields["autentique"]["token"], fields["autentique"]["au"]), (True, True))
        self.assertEqual((fields["docusign"]["token"], fields["docusign"]["ds"], fields["docusign"]["d4"]), (False, True, False))   # its own key fields, not a token
        self.assertEqual((fields["govbr"]["token"], fields["govbr"]["ds"], fields["govbr"]["d4"]), (False, False, False))

    def test_the_agent_history_survives_a_reload_has_details_and_apply_is_blocked_while_it_runs(self):
        token, _ = self.owner_site()
        html = "<!doctype html><html><body><main><h1>Titulo antigo</h1></main></body></html>"
        status, data = call("POST", "/api/sites/upload", {"name": "Agente " + os.urandom(3).hex(), "files": [{"path": "index.html", "content": html}]}, token, port=PORT)
        self.assertEqual(status, 201, data)
        domain = data["site"]["domain"]
        self.domains.append(domain)
        out = self.drive({"token": token, "agent": {"domain": domain, "instruction": 'troque "Titulo antigo" por "Titulo novo"'}})["steps"]
        self.assertIn("Nenhuma alteração do Agente", out["history_empty"])
        self.assertEqual(out["busy"], {"button": True, "field": True, "bar": True, "label": "Aplicando…", "form": "true"})
        self.assertEqual(out["calls"], 1, "the second click must not start a second request")
        self.assertEqual(out["idle"], {"button": False, "bar": False})
        self.assertIn("aplicada (frase simples)", out["after_reload"])
        self.assertIn("Titulo antigo", out["after_reload"])
        self.assertIn("index.html", out["details"])
        self.assertIn("Titulo novo", out["details"])
        self.assertTrue(out["details_closed"])
        self.assertIn("a página pode não mostrar esta alteração", out["warning"])
        self.assertIn("linha 130", out["warning"])
        self.assertIn("Titulo novo", call("GET", f"/site/{domain}/index.html", port=PORT)[1])

    def test_owner_configures_the_signature_provider_and_document_in_the_panel(self):
        import base64
        token, domain, form, t = self.intake()
        self.assertEqual(self.send(domain, form["id"], t, [("cv", "a.pdf", PDF)])[0], 202)
        record = self.rows("SELECT id FROM crm_records WHERE site_domain = ?", (domain,))[0][0]
        pdf_path = os.path.join(self.workdir, "Procuracao.pdf")
        with open(pdf_path, "wb") as fh:
            fh.write(PDF)
        call("PUT", f"/api/sites/{domain}/crm/esign", {"provider": "zapsign", "env": "sandbox", "credentials": {"api_token": "tok"}}, token, port=PORT)
        status, _ = call("POST", f"/api/sites/{domain}/crm/records/{record}/esign", {"pdf_b64": base64.b64encode(PDF).decode(), "signer": {"name": "Maria", "email": "m@example.com"}}, token, port=PORT)
        self.assertEqual(status, 502)  # the request is kept as "error" so the owner sees it
        out = self.drive({"token": token, "esign": {"domain": domain, "token": "panel-secret-token-1", "pdf_path": pdf_path, "record": True, "wiring_page": os.path.join(OUTPUT, domain, "contrato.html")}})["steps"]
        self.assertEqual(out["providers"], ["ZapSign", "Clicksign", "D4Sign", "Autentique", "DocuSign", "gov.br (manual)"])
        self.assertIn("Nenhum documento", out["doc_state_before"])
        self.assertTrue(out["token_is_password"])
        self.assertTrue(out["webhook"].endswith(call("GET", f"/api/sites/{domain}/crm/esign", token=token, port=PORT)[1]["webhook_path"]))
        self.assertIn("Nenhum aviso recebido", out["webhook_status"])
        self.assertTrue(out["register_button"])
        self.assertIn("Nenhuma página declara ligação", out["wiring_before"])
        view = call("GET", f"/api/sites/{domain}/crm/esign/wiring", token=token, port=PORT)[1]
        self.assertEqual(view["pages"]["contrato.html"]["send"]["button"], "#sign")
        self.assertIn("1 campo(s) ligado(s)", out["wiring_summary"])
        self.assertIn("envia pelo botão #sign", out["wiring_summary"])
        self.assertTrue(out["wiring_open"])                                                           # the template id on the page does not exist
        self.assertIn("0 leitura(s)", out["reading_before"])
        self.assertFalse(out["reading_checked_before"])
        self.assertTrue(out["reading_checked_after"])
        self.assertTrue(call("GET", f"/api/sites/{domain}/crm/esign/reading", token=token, port=PORT)[1]["enabled"])
        # saving the ZapSign token also tries to register the webhook in the owner's account; the test page is plain http, which the server
        # refuses (the address must be https), so the owner is told to use the button
        self.assertIn("webhook não foi cadastrado", out["save_notice"])
        notes = out["provider_notes"]
        self.assertIn("API ZapSign", notes["zapsign"])
        self.assertIn("Webhook 2.0", notes["d4sign"])
        self.assertIn("Connect", notes["docusign"])
        self.assertIn("Autentique", notes["autentique"])
        self.assertEqual(out["token_after_save"], "")
        self.assertFalse(out["token_in_page"])
        self.assertIn("Procuracao", out["doc_state_after"])
        self.assertIn("Termo de consentimento (LGPD)", out["template_row"])
        self.assertIn("5 campos", out["template_row"])
        self.assertIn("{{CAMPO}}", out["template_help"])
        self.assertTrue(out["auto_smtp_warning"])                                                    # this test server has no SMTP configured
        self.assertIn("Quando assinado: ficha → qualified + etiqueta procuracao-assinada", out["auto_row"])
        cfg = call("GET", f"/api/sites/{domain}/crm/esign", token=token, port=PORT)[1]
        self.assertEqual((cfg["provider"], cfg["has_credentials"]), ("zapsign", True))
        self.assertNotIn("panel-secret-token-1", json.dumps(cfg))
        page = call("GET", f"/site/{domain}/index.html", port=PORT)[1]
        self.assertIn("data-esign-open", page)
        self.assertIn("Erro", out["request_text"])
        self.assertEqual([r["state"] for r in call("GET", f"/api/sites/{domain}/crm/records/{record}", token=token, port=PORT)[1]["record"]["esign"]], ["error"])

    def test_whole_flow_from_the_site_to_the_owner_download(self):
        """The use case of the template: the owner sets up, a lead picks a button, fills the form with a file, the owner reads it."""
        token, domain = self.owner_site(template="triagem")
        self.enable(token, domain)
        self.drive({"token": token, "setup": {"domain": domain}})            # the owner creates both forms in the panel
        _, state = call("GET", f"/api/sites/{domain}/crm", token=token, port=PORT)
        by_page = {f["page"]: f for f in state["forms"]}
        # The lead opens the home and sees two working buttons, then follows the second one.
        home = call("GET", f"/site/{domain}/index.html", port=PORT)[1]
        self.assertEqual(home.count('class="intake-button"'), 2)
        self.assertNotIn("intake-button--off", home)
        # Screen A carries the quote form; give it a file field as the owner would in the editor.
        form_a = by_page["formulario-a.html"]
        fields = form_a["fields"] + [{"key": "anexo", "label": "Arquivo", "type": "file", "required": True, "max_files": 1,
                                      "max_bytes": 100000, "accept": ["pdf"]}]
        status, data = call("PUT", f"/api/sites/{domain}/crm/forms/{form_a['id']}", {"fields": fields, "published": True}, token, port=PORT)
        self.assertEqual(status, 200, data)
        page_a = call("GET", f"/site/{domain}/formulario-a.html", port=PORT)[1]
        self.assertIn('enctype="multipart/form-data"', page_a)
        page_token = crm_token(page_a, form_a["id"])
        time.sleep(2.6)
        quote = {"name": "Ana Souza", "email": "ana@example.com", "phone": "(11) 99999-0000", "service": "Serviço A",
                 "details": "Preciso de um orçamento para o projeto."}
        status, _, body = self.send(domain, form_a["id"], page_token, [("anexo", "briefing do projeto.pdf", PDF)], fields=quote)
        self.assertEqual(status, 202, body)
        # The owner finds the record under the right form and downloads the exact file in the panel.
        out = self.drive({"token": token, "attachment": {"domain": domain}})["steps"]
        self.assertIn("briefing do projeto.pdf", out["attachment_text"])
        self.assertEqual(out["saved"]["size"], len(PDF))
        self.assertFalse(out["token_in_url"])
        records = call("GET", f"/api/sites/{domain}/crm/records", token=token, port=PORT)[1]["records"]
        self.assertEqual([r["form_id"] for r in records], [form_a["id"]])
        # Nothing readable at rest.
        for suffix in ("", "-wal"):
            path = os.path.join(self.workdir, "hosting_admin.sqlite") + suffix
            if os.path.exists(path):
                with open(path, "rb") as fh:
                    raw = fh.read()
                self.assertNotIn(b"briefing do projeto", raw)
                self.assertNotIn(b"ana@example.com", raw)


if __name__ == "__main__":
    unittest.main()
