"""Manual check with the REAL ZapSign sandbox: the Desmultado page, in Chrome, until the provider's signing page opens
(openspec: esign-sign-page-document, 5.1).

Not part of CI (it needs the network, a sandbox token and the real CDN scripts of the page):

    python3 -m unittest tests.desmultado_real_zapsign_check
    (the module exposes only its own test: the class inherits the whole signature suite, which must NOT run against the real sandbox)

What it does: starts the edge locally with NO base-URL override, uploads Desmultado-assinatura.html as a site, saves the ZapSign sandbox
provider (no fixed document), opens the page in Chrome, fills the form of a natural person, clicks "Assinar procuração" and waits for the
browser to land on the provider. Screenshots go to SHOTS_DIR (default /tmp/desmultado-real-zapsign). The documents it creates in the
sandbox are deleted at the end. The signer is ZAPSIGN_SIGNER_EMAIL (default assinante.teste@example.com).
"""
from __future__ import annotations

import json
import os
import shutil
import unittest
import urllib.request

from tests.test_esign import CHROME, NODE, PORT, EsignTests, call
from tests.zapsign_sandbox_check import read_token
import tempfile

from tests.test_crm import BINARY, start_edge, stop_edge


class RealZapsignPage(EsignTests):
    @classmethod
    def setUpClass(cls):
        cls.token = read_token()
        if not cls.token:
            raise unittest.SkipTest("no sandbox token (ZAPSIGN_SANDBOX_TOKEN or ~/.zapsign-sandbox-token)")
        if not os.path.isfile(BINARY) or not CHROME or not NODE:
            raise unittest.SkipTest("edge_host, Chrome and Node are needed")
        cls.workdir = tempfile.mkdtemp(prefix="desmultado-real-")
        cls.log = os.path.join(cls.workdir, "edge.log")
        cls.proc = start_edge(PORT, cls.workdir, {"ESIGN_RECONCILE_SECONDS": "3600"}, log_path=cls.log)     # no ESIGN_API_BASE_ZAPSIGN: the real sandbox
        cls.addClassCleanup(stop_edge, cls.proc)
        cls.port = PORT
        cls.addClassCleanup(shutil.rmtree, cls.workdir, True)

    @classmethod
    def tearDownClass(cls):
        stop_edge(cls.proc)         # the inherited one also stops the suite's fake providers, which this class never starts

    def setUp(self):
        pass

    def api(self, method, path, body=None):
        req = urllib.request.Request("https://sandbox.api.zapsign.com.br/api/v1" + path, method=method, data=json.dumps(body).encode() if body else None,
                                     headers={"Authorization": "Bearer " + self.token, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            return json.loads(raw) if raw else {}

    def drive_real(self, domain, scenario):
        """Like drive(), but the browser leaves the site for the provider's own page, whose scripts (analytics and the like) raise errors that are not
        ours. Errors that name the provider's page or a third-party script are set aside; any other error still fails the check."""
        import subprocess
        result = subprocess.run([NODE, os.path.join(os.path.dirname(os.path.abspath(__file__)), "esign_driver.js"), CHROME,
                                 f"http://127.0.0.1:{PORT}/site/{domain}/index.html", json.dumps(scenario)], capture_output=True, text=True, timeout=150)
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        out = json.loads(result.stdout.strip().splitlines()[-1])
        foreign = ("googletagmanager", "zapsign", "google-analytics", "hotjar", "facebook", "doubleclick", "sentry", "intercom", "clarity")
        own = [e for e in out["errors"] if not any(k in e.lower() for k in foreign)]
        ignored = len(out["errors"]) - len(own)
        if ignored:
            print(f"(ignorados {ignored} erro(s) de scripts da página do provedor)")
        self.assertEqual(own, [], "the site's own page raised errors in the browser")
        return out

    def test_the_click_opens_the_providers_signing_page(self):
        page_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Desmultado-assinatura.html")
        if not os.path.isfile(page_path):
            self.skipTest("Desmultado-assinatura.html is not in the repository root")
        with open(page_path, encoding="utf-8") as fh:
            token, domain = self.static_site(html=fh.read())
        put = call("PUT", f"/api/sites/{domain}/crm/esign", {"provider": "zapsign", "env": "sandbox", "credentials": {"api_token": self.token}, "pages": ["index.html"]}, token, port=PORT)
        self.assertEqual(put[0], 200, put)
        shots = os.environ.get("SHOTS_DIR", "/tmp/desmultado-real-zapsign")
        os.makedirs(shots, exist_ok=True)
        email = os.environ.get("ZAPSIGN_SIGNER_EMAIL", "assinante.teste@example.com")
        values = dict(self.PF_VALUES, email=email)
        created = []
        try:
            out = self.drive_real(domain, {"expect": "page_redirect", "real_provider": True, "mode": "pf", "page_values": values, "screenshot_dir": shots})
            steps = out["steps"]
            print("\npágina do provedor:", steps["landed"].split("?")[0][:120])
            print("título:", steps.get("landed_title"))
            print("texto visível:", " ".join((steps.get("landed_text") or "").split())[:300])
            print("capturas em:", shots, sorted(os.listdir(shots)))
            rows = self.rows("SELECT external_id, state FROM esign_requests WHERE site_domain = ?", (domain,))
            created = [r[0] for r in rows]
            self.assertEqual(len(rows), 1, rows)
            self.assertRegex(steps["landed"], r"^https://[^/]*zapsign[^/]*/")
            self.assertFalse(steps["platform_button_shown"])
            self.assertIn("Curitiba, data da assinatura digital.", steps["preview_text"])
            doc = self.api("GET", f"/docs/{rows[0][0]}/")
            print("documento no ZapSign:", doc.get("name"), "| status:", doc.get("status"), "| signatário:", doc["signers"][0].get("name"), "| e-mail:", doc["signers"][0].get("email"))
            self.assertEqual(doc["status"], "pending")
            self.assertEqual(doc["signers"][0]["email"], email)
            self.assertTrue(doc["name"].startswith("Procuração - Maria Souza"))
        finally:
            for doc_token in created:
                try:
                    self.api("DELETE", f"/docs/{doc_token}/")
                    print("documento de teste removido do sandbox:", doc_token[:8] + "…")
                except Exception as exc:    # noqa: BLE001
                    print("não consegui remover o documento de teste:", exc.__class__.__name__)


def load_tests(loader, tests, pattern):
    """Only the real-provider check. RealZapsignPage inherits every test of EsignTests for its helpers; running those here would be noise."""
    suite = unittest.TestSuite()
    suite.addTest(RealZapsignPage("test_the_click_opens_the_providers_signing_page"))
    return suite


if __name__ == "__main__":
    unittest.main()
