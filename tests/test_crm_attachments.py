"""File attachments in CRM forms, ingestion side (openspec: add-two-screen-intake-template, groups 2 and 3.2).

Starts its own edge with a master key and a private database. Run from the repository root after building edge-host:
    python3 -m unittest tests.test_crm_attachments
"""

from __future__ import annotations

import os
import shutil
import tempfile
import time
import unittest
import uuid

from tests.test_crm import (ADMIN, BINARY, OUTPUT, CrmBase, call, crm_token, eventually, page_for, raw_call, start_edge,
                            stop_edge)

PORT = int(os.environ.get("TEST_CRM_ATTACH_PORT", "18520"))
BOUNDARY = "----attachBoundary7MA4YWxk"
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
EXE = b"MZ\x90\x00\x03\x00\x00\x00" + b"\x00" * 64


def raw_call_bytes(method, path, token=None):
    """Like raw_call but the body stays bytes (a download is binary)."""
    import http.client
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=30)
    headers = {"Authorization": "Bearer " + token} if token else {}
    conn.request(method, path, headers=headers)
    response = conn.getresponse()
    body = response.read()
    out = {k.lower(): v for k, v in response.getheaders()}
    conn.close()
    return response.status, out, body


def multipart(fields, files):
    """fields: {name: value}; files: [(field, filename, bytes)]."""
    parts = []
    for name, value in fields.items():
        parts.append(f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    for field, filename, content in files:
        parts.append((f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
                      "Content-Type: application/pdf\r\n\r\n").encode() + content + b"\r\n")
    parts.append(f"--{BOUNDARY}--\r\n".encode())
    return b"".join(parts)


class AttachmentTests(CrmBase):
    port = PORT
    workdir = ""
    proc = None

    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest(f"edge_host binary not found at {BINARY}; build it first")
        cls.workdir = tempfile.mkdtemp(prefix="crm-att-")
        cls.proc = start_edge(PORT, cls.workdir, {"CRM_MAX_UPLOAD_BYTES": str(1024 * 1024), "CRM_SITE_STORAGE_BYTES": "3000"})
        cls.addClassCleanup(stop_edge, cls.proc)
        _, login = call("POST", "/api/login", {"username": ADMIN[0], "password": ADMIN[1]}, port=PORT)
        cls.admin = login["token"]

    @classmethod
    def tearDownClass(cls):
        stop_edge(cls.proc)
        for domain in cls.domains:
            shutil.rmtree(os.path.join(OUTPUT, domain), ignore_errors=True)
        shutil.rmtree(cls.workdir, ignore_errors=True)

    def intake(self, file_field=None, retention=None):
        """A site with the CRM on and a published form that has a file field. Returns (token, domain, form, page token)."""
        token, domain = self.owner_site()
        self.enable(token, domain)
        field = {"key": "cv", "label": "Currículo", "type": "file", "required": True, "max_files": 2, "max_bytes": 20000,
                 "accept": ["pdf", "png"]}
        field.update(file_field or {})
        fields = [{"key": "name", "label": "Nome", "type": "text", "required": True}, field]
        extra = {"retention_days": retention} if retention else {}
        form = self.create_form(token, domain, fields=fields, **extra)
        page = page_for(domain, port=PORT)
        page_token = crm_token(page, form["id"])
        self.assertIn('enctype="multipart/form-data"', page)
        time.sleep(2.6)  # tokens must be older than the minimum completion time
        return token, domain, form, page_token

    def send(self, domain, form_id, page_token, files, fields=None, consent=True):
        data = {"name": "Ana", "t": page_token, **(fields or {})}
        if consent:
            data["consent"] = "on"
        headers = {"Content-Type": f"multipart/form-data; boundary={BOUNDARY}", "Origin": f"http://{domain}",
                   "Referer": f"http://{domain}/index.html"}
        return raw_call("POST", f"/crm/{domain}/{form_id}", raw=multipart(data, files), headers=headers, port=PORT)

    def rows(self, sql, args=()):
        conn = self.db()
        try:
            return conn.execute(sql, args).fetchall()
        finally:
            conn.close()

    # ---- ingestion ----

    def test_01_valid_file_is_stored_sealed(self):
        token, domain, form, t = self.intake()
        secret = b"SEGREDO-" + uuid.uuid4().hex.encode()
        status, _, body = self.send(domain, form["id"], t, [("cv", "meu-curriculo-privado.pdf", PDF + secret)])
        self.assertEqual(status, 202, body)
        rows = self.rows("SELECT field_key, kind, size, name, data FROM crm_attachments WHERE site_domain = ?", (domain,))
        self.assertEqual(len(rows), 1)
        field_key, kind, size, name, data = rows[0]
        self.assertEqual((field_key, kind, size), ("cv", "pdf", len(PDF + secret)))
        self.assertNotIn(b"meu-curriculo-privado", name)
        self.assertNotIn(secret, data)
        self.assertNotIn(b"%PDF", data)
        for suffix in ("", "-wal"):
            path = os.path.join(self.workdir, "hosting_admin.sqlite") + suffix
            if os.path.exists(path):
                with open(path, "rb") as fh:
                    blob = fh.read()
                self.assertNotIn(secret, blob)
                self.assertNotIn(b"meu-curriculo-privado", blob)
        self.assertEqual(len(self.rows("SELECT id FROM crm_records WHERE site_domain = ?", (domain,))), 1)

    def test_02_two_files_and_the_declared_type_is_ignored(self):
        token, domain, form, t = self.intake()
        # The part header says application/pdf for both; the PNG is recognised from its bytes.
        status, _, body = self.send(domain, form["id"], t, [("cv", "a.pdf", PDF), ("cv", "b.pdf", PNG)])
        self.assertEqual(status, 202, body)
        kinds = sorted(r[0] for r in self.rows("SELECT kind FROM crm_attachments WHERE site_domain = ?", (domain,)))
        self.assertEqual(kinds, ["pdf", "png"])

    def test_03_disguised_executable_is_refused_and_nothing_is_stored(self):
        token, domain, form, t = self.intake()
        status, _, body = self.send(domain, form["id"], t, [("cv", "inocente.pdf", EXE)])
        self.assertEqual(status, 422, body)
        self.assertIn("cv", body)
        self.assertEqual(self.rows("SELECT id FROM crm_attachments WHERE site_domain = ?", (domain,)), [])
        self.assertEqual(self.rows("SELECT id FROM crm_records WHERE site_domain = ?", (domain,)), [])

    def test_04_type_not_accepted_by_the_field(self):
        token, domain, form, t = self.intake(file_field={"accept": ["pdf"]})
        status, _, body = self.send(domain, form["id"], t, [("cv", "a.png", PNG)])
        self.assertEqual(status, 422, body)
        self.assertEqual(self.rows("SELECT id FROM crm_records WHERE site_domain = ?", (domain,)), [])

    def test_05_required_file_missing(self):
        token, domain, form, t = self.intake()
        status, _, body = self.send(domain, form["id"], t, [])
        self.assertEqual(status, 422, body)
        self.assertIn("cv", body)
        # An input left empty by the browser (empty name, no bytes) counts as missing too.
        status, _, body = self.send(domain, form["id"], t, [("cv", "", b"")])
        self.assertEqual(status, 422, body)
        self.assertEqual(self.rows("SELECT id FROM crm_records WHERE site_domain = ?", (domain,)), [])

    def test_06_optional_file_may_be_omitted(self):
        token, domain, form, t = self.intake(file_field={"required": False})
        status, _, body = self.send(domain, form["id"], t, [])
        self.assertEqual(status, 202, body)
        self.assertEqual(len(self.rows("SELECT id FROM crm_records WHERE site_domain = ?", (domain,))), 1)
        self.assertEqual(self.rows("SELECT id FROM crm_attachments WHERE site_domain = ?", (domain,)), [])

    def test_07_field_limits(self):
        token, domain, form, t = self.intake(file_field={"max_files": 1, "max_bytes": 100})
        status, _, body = self.send(domain, form["id"], t, [("cv", "a.pdf", PDF), ("cv", "b.pdf", PDF)])
        self.assertEqual(status, 422, body)                       # too many files for the field
        status, _, body = self.send(domain, form["id"], t, [("cv", "big.pdf", PDF + b"x" * 200)])
        self.assertEqual(status, 422, body)                       # larger than the field allows
        status, _, body = self.send(domain, form["id"], t, [("other", "a.pdf", PDF)])
        self.assertEqual(status, 422, body)                       # a file for a field the form does not have
        self.assertEqual(self.rows("SELECT id FROM crm_records WHERE site_domain = ?", (domain,)), [])

    def test_08_request_above_the_crm_limit_is_413_before_anything_is_stored(self):
        token, domain, form, t = self.intake(file_field={"max_bytes": 10 * 1024 * 1024})
        big = PDF + b"x" * (2 * 1024 * 1024)                      # above CRM_MAX_UPLOAD_BYTES (1 MB here), below the HTTP limit
        status, _, _ = self.send(domain, form["id"], t, [("cv", "big.pdf", big)])
        self.assertEqual(status, 413)
        self.assertEqual(self.rows("SELECT id FROM crm_records WHERE site_domain = ?", (domain,)), [])

    def test_08b_request_above_the_http_limit_is_refused(self):
        # The HTTP layer refuses on the declared length and closes; the client may see the 413 or a reset, never a success.
        token, domain, form, t = self.intake(file_field={"max_bytes": 10 * 1024 * 1024})
        big = PDF + b"x" * (9 * 1024 * 1024)
        try:
            status = self.send(domain, form["id"], t, [("cv", "big.pdf", big)])[0]
            self.assertEqual(status, 413)
        except (ConnectionError, OSError):
            pass
        self.assertEqual(self.rows("SELECT id FROM crm_records WHERE site_domain = ?", (domain,)), [])

    def test_09_malformed_multipart_is_400(self):
        token, domain, form, t = self.intake()
        headers = {"Content-Type": f"multipart/form-data; boundary={BOUNDARY}", "Origin": f"http://{domain}",
                   "Referer": f"http://{domain}/index.html"}
        status, _, _ = raw_call("POST", f"/crm/{domain}/{form['id']}", raw=b"not a multipart body", headers=headers, port=PORT)
        self.assertEqual(status, 400)
        headers["Content-Type"] = "multipart/form-data"
        status, _, _ = raw_call("POST", f"/crm/{domain}/{form['id']}", raw=multipart({"name": "x"}, []), headers=headers, port=PORT)
        self.assertEqual(status, 400)

    def test_10_a_file_cannot_be_sent_as_text_and_text_cannot_fill_a_file_field(self):
        token, domain, form, t = self.intake()
        status, _, body = self.send(domain, form["id"], t, [("cv", "a.pdf", PDF)], fields={"cv": "texto"})
        self.assertEqual(status, 422, body)

    def test_11_repeat_of_the_same_submission_stores_one_record(self):
        token, domain, form, t = self.intake()
        for _ in range(2):
            status, _, _ = self.send(domain, form["id"], t, [("cv", "a.pdf", PDF)])
            self.assertEqual(status, 202)
        self.assertEqual(len(self.rows("SELECT id FROM crm_records WHERE site_domain = ?", (domain,))), 1)
        self.assertEqual(len(self.rows("SELECT id FROM crm_attachments WHERE site_domain = ?", (domain,))), 1)

    # ---- lifetime ----

    def test_20_deleting_the_record_deletes_its_files(self):
        token, domain, form, t = self.intake()
        self.assertEqual(self.send(domain, form["id"], t, [("cv", "a.pdf", PDF)])[0], 202)
        status, data = call("GET", f"/api/sites/{domain}/crm/records", token=token, port=PORT)
        record_id = data["records"][0]["id"]
        self.assertEqual(call("DELETE", f"/api/sites/{domain}/crm/records/{record_id}", token=token, port=PORT)[0], 200)
        self.assertEqual(self.rows("SELECT id FROM crm_attachments WHERE site_domain = ?", (domain,)), [])

    def test_21_bulk_delete_and_site_erasure_delete_files(self):
        token, domain, form, t = self.intake()
        self.assertEqual(self.send(domain, form["id"], t, [("cv", "a.pdf", PDF)])[0], 202)
        _, data = call("GET", f"/api/sites/{domain}/crm/records", token=token, port=PORT)
        ids = [r["id"] for r in data["records"]]
        status, body = call("POST", f"/api/sites/{domain}/crm/records/bulk-delete", {"ids": ids}, token, port=PORT)
        self.assertEqual(status, 200, body)
        self.assertEqual(self.rows("SELECT id FROM crm_attachments WHERE site_domain = ?", (domain,)), [])
        token2, domain2, form2, t2 = self.intake()
        self.assertEqual(self.send(domain2, form2["id"], t2, [("cv", "a.pdf", PDF)])[0], 202)
        self.assertEqual(call("DELETE", f"/api/sites/{domain2}/crm/data", {"confirm": domain2}, token2, port=PORT)[0], 200)
        self.assertEqual(self.rows("SELECT id FROM crm_attachments WHERE site_domain = ?", (domain2,)), [])

    def test_22_retention_deletes_files_with_the_record(self):
        token, domain, form, t = self.intake()
        self.assertEqual(self.send(domain, form["id"], t, [("cv", "a.pdf", PDF)])[0], 202)
        conn = self.db()
        conn.execute("UPDATE crm_records SET expires_at = 1 WHERE site_domain = ?", (domain,))
        conn.commit()
        conn.close()
        self.assertTrue(eventually(lambda: not self.rows("SELECT id FROM crm_attachments WHERE site_domain = ?", (domain,)), 20),
                        "the retention sweep did not remove the attachment")

    def test_23_key_rotation_reencrypts_files(self):
        token, domain, form, t = self.intake()
        self.assertEqual(self.send(domain, form["id"], t, [("cv", "a.pdf", PDF)])[0], 202)
        before = self.rows("SELECT id, data FROM crm_attachments WHERE site_domain = ?", (domain,))
        status, data = call("POST", f"/api/admin/crm/sites/{domain}/rotate-key", token=self.admin, port=PORT)
        self.assertEqual(status, 200, data)
        after = self.rows("SELECT id, data FROM crm_attachments WHERE site_domain = ?", (domain,))
        self.assertEqual(len(after), 1)
        self.assertNotEqual(before[0][1][1], after[0][1][1], "the key generation byte should change")
        self.assertNotEqual(before[0][1], after[0][1])
        record_id, att = self.first_attachment(token, domain)
        status, headers, body = self.download(token, domain, record_id, att["id"])
        self.assertEqual(status, 200)
        self.assertEqual(body, PDF)   # still opens with the new key

    # ---- download and detail ----

    def first_attachment(self, token, domain):
        _, data = call("GET", f"/api/sites/{domain}/crm/records", token=token, port=PORT)
        record_id = data["records"][0]["id"]
        _, detail = call("GET", f"/api/sites/{domain}/crm/records/{record_id}", token=token, port=PORT)
        return record_id, detail["record"]["attachments"][0]

    def download(self, token, domain, record_id, att_id):
        return raw_call_bytes("GET", f"/api/sites/{domain}/crm/records/{record_id}/files/{att_id}", token=token)

    def test_30_record_detail_lists_attachments_with_the_original_name(self):
        token, domain, form, t = self.intake()
        self.assertEqual(self.send(domain, form["id"], t, [("cv", "Currículo da Ana.pdf", PDF)])[0], 202)
        record_id, att = self.first_attachment(token, domain)
        self.assertEqual((att["field"], att["kind"], att["size"], att["name"]), ("cv", "pdf", len(PDF), "Currículo da Ana.pdf"))

    def test_31_owner_downloads_the_exact_bytes_as_an_attachment(self):
        token, domain, form, t = self.intake()
        self.assertEqual(self.send(domain, form["id"], t, [("cv", "Currículo da Ana.pdf", PDF)])[0], 202)
        record_id, att = self.first_attachment(token, domain)
        status, headers, body = self.download(token, domain, record_id, att["id"])
        self.assertEqual(status, 200)
        self.assertEqual(body, PDF)
        self.assertEqual(headers["content-type"], "application/octet-stream")
        self.assertTrue(headers["content-disposition"].startswith("attachment;"))
        self.assertIn("filename*=UTF-8''Curr%C3%ADculo%20da%20Ana.pdf", headers["content-disposition"])
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertIn("sandbox", headers["content-security-policy"])

    def test_32_other_users_and_bad_ids_get_the_same_404_and_the_denial_is_audited(self):
        token, domain, form, t = self.intake()
        self.assertEqual(self.send(domain, form["id"], t, [("cv", "a.pdf", PDF)])[0], 202)
        record_id, att = self.first_attachment(token, domain)
        other, _ = self.owner_site()
        before = self.rows("SELECT COUNT(*) FROM crm_audit WHERE site = ? AND outcome <> 'ok'", (domain,))[0][0]
        denied = self.download(other, domain, record_id, att["id"])
        self.assertEqual(denied[0], 404)
        self.assertGreater(self.rows("SELECT COUNT(*) FROM crm_audit WHERE site = ? AND outcome <> 'ok'", (domain,))[0][0], before)
        self.assertEqual(self.download(token, domain, record_id, "0" * 32)[0], 404)          # unknown file
        self.assertEqual(self.download(token, domain, "f" * 32, att["id"])[0], 404)          # file under another record id
        self.assertEqual(self.download(token, domain, record_id, "zz")[0], 404)              # malformed id
        self.assertEqual(self.download("", domain, record_id, att["id"])[0], 401)            # anonymous
        for method in ("POST", "DELETE", "PUT"):
            status, _, _ = raw_call_bytes(method, f"/api/sites/{domain}/crm/records/{record_id}/files/{att['id']}", token=token)
            self.assertEqual(status, 404, method)

    def test_33_download_is_audited_without_content_or_name(self):
        token, domain, form, t = self.intake()
        self.assertEqual(self.send(domain, form["id"], t, [("cv", "nome-secreto-xyz.pdf", PDF)])[0], 202)
        record_id, att = self.first_attachment(token, domain)
        self.assertEqual(self.download(token, domain, record_id, att["id"])[0], 200)
        rows = self.rows("SELECT action, target, detail FROM crm_audit WHERE site = ? AND action = 'crm_download'", (domain,))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1], att["id"])
        self.assertNotIn("nome-secreto", rows[0][2])
        self.assertNotIn("%PDF", rows[0][2])

    def test_34_a_blob_moved_to_another_record_does_not_open(self):
        token, domain, form, t = self.intake()
        self.assertEqual(self.send(domain, form["id"], t, [("cv", "a.pdf", PDF)])[0], 202)
        token2, domain2, form2, t2 = self.intake()
        self.assertEqual(self.send(domain2, form2["id"], t2, [("cv", "b.pdf", PDF + b"other")])[0], 202)
        record_id, att = self.first_attachment(token, domain)
        record2, att2 = self.first_attachment(token2, domain2)
        conn = self.db()
        conn.execute("UPDATE crm_attachments SET data = (SELECT data FROM crm_attachments WHERE id = ?) WHERE id = ?", (att2["id"], att["id"]))
        conn.commit()
        conn.close()
        self.assertEqual(self.download(token, domain, record_id, att["id"])[0], 500)       # authentication fails, nothing is returned

    # ---- storage quota ----

    def test_40_site_storage_limit_refuses_what_would_pass_it(self):
        token, domain, form, t = self.intake(file_field={"max_bytes": 5000})
        filler = PDF + b"x" * 1900                                  # ~1.9 KB; the limit of this edge is 3000 bytes
        status, _, body = self.send(domain, form["id"], t, [("cv", "a.pdf", filler)])
        self.assertEqual(status, 202, body)
        status, _, body = self.send(domain, form["id"], t, [("cv", "b.pdf", filler)], fields={"name": "Outra"})
        self.assertEqual(status, 507, body)
        self.assertEqual(len(self.rows("SELECT id FROM crm_records WHERE site_domain = ?", (domain,))), 1)
        self.assertEqual(len(self.rows("SELECT id FROM crm_attachments WHERE site_domain = ?", (domain,))), 1)
        self.assertTrue(self.rows("SELECT id FROM crm_audit WHERE site = ? AND detail = 'attachment storage limit'", (domain,)))

    def test_41_space_returns_when_the_record_is_deleted(self):
        token, domain, form, t = self.intake(file_field={"max_bytes": 5000})
        filler = PDF + b"x" * 1900
        self.assertEqual(self.send(domain, form["id"], t, [("cv", "a.pdf", filler)])[0], 202)
        record_id, _ = self.first_attachment(token, domain)
        self.assertEqual(call("DELETE", f"/api/sites/{domain}/crm/records/{record_id}", token=token, port=PORT)[0], 200)
        status, _, body = self.send(domain, form["id"], t, [("cv", "b.pdf", filler)], fields={"name": "Outra"})
        self.assertEqual(status, 202, body)

    def test_42_the_limit_is_per_site(self):
        for _ in range(2):
            token, domain, form, t = self.intake(file_field={"max_bytes": 5000})
            self.assertEqual(self.send(domain, form["id"], t, [("cv", "a.pdf", PDF + b"x" * 1900)])[0], 202)


    # ---- template triagem: the two screens are bound to their forms by page ----

    def test_50_triagem_site_binds_each_button_to_the_form_of_its_page(self):
        token, domain = self.owner_site(template="triagem")
        home = page_for(domain, port=PORT)
        self.assertEqual(home.count("intake-button--off"), 2)                 # CRM off: both choices unavailable
        self.enable(token, domain)
        a = self.create_form(token, domain, template="quote", page="formulario-a.html",
                             fields=[{"key": "name", "label": "Nome", "type": "text", "required": True},
                                     {"key": "cv", "label": "Arquivo", "type": "file", "required": False}])
        home = raw_call("GET", f"/site/{domain}/index.html", port=PORT)[2]
        self.assertEqual(home.count("intake-button--off"), 1)                 # only the screen without a form stays off
        b = self.create_form(token, domain, template="contact", page="formulario-b.html")
        home = raw_call("GET", f"/site/{domain}/index.html", port=PORT)[2]
        self.assertEqual(home.count("intake-button--off"), 0)
        page_a = raw_call("GET", f"/site/{domain}/formulario-a.html", port=PORT)[2]
        page_b = raw_call("GET", f"/site/{domain}/formulario-b.html", port=PORT)[2]
        self.assertIn(f'data-crm-form="{a["id"]}"', page_a)
        self.assertNotIn(f'data-crm-form="{b["id"]}"', page_a)
        self.assertIn(f'data-crm-form="{b["id"]}"', page_b)
        self.assertIn('enctype="multipart/form-data"', page_a)
        time.sleep(2.6)
        t = crm_token(page_a, a["id"])
        status, _, body = self.send(domain, a["id"], t, [("cv", "a.pdf", PDF)], fields={"name": "Ana"})
        self.assertEqual(status, 202, body)
        self.assertEqual(len(self.rows("SELECT id FROM crm_records WHERE site_domain = ? AND form_id = ?", (domain, a["id"]))), 1)
        self.assertEqual(self.rows("SELECT id FROM crm_records WHERE site_domain = ? AND form_id = ?", (domain, b["id"])), [])


if __name__ == "__main__":
    unittest.main()
