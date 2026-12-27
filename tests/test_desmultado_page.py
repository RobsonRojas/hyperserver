"""The Desmultado page that signs its own procuração (Desmultado-assinatura.html at the repository root; the file is the site owner's, it
is not part of the platform, so these tests skip when it is absent: openspec esign-sign-page-document)."""

from __future__ import annotations

import base64
import io
import os
import re
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "Desmultado-assinatura.html")
ORIGINAL = os.path.join(ROOT, "Desmultado.html")


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def template(page, name):
    return zipfile.ZipFile(io.BytesIO(base64.b64decode(re.search(r"const " + name + r'="([A-Za-z0-9+/=]+)"', page).group(1))))


@unittest.skipUnless(os.path.isfile(PATH), "Desmultado-assinatura.html is not in the repository root")
class DesmultadoSigningPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = read(PATH)

    def test_the_place_of_the_signature_is_the_municipality_of_the_form_in_the_preview_and_in_both_word_templates(self):
        self.assertNotIn("Palhoça", self.page)                                         # not in the page's text, nor inside the base64 templates
        self.assertIn('v(val("mun"),"município")+", data da assinatura digital."', self.page)
        for name in ("TPL", "TPL_PJ"):
            zf = template(self.page, name)
            self.assertIsNone(zf.testzip())
            xml = zf.read("word/document.xml").decode("utf-8")
            self.assertNotIn("Palho", xml, name)
            self.assertEqual(xml.count("{{MUN}}"), 2, name)                            # the address and the place of the signature

    def test_every_placeholder_of_the_templates_is_filled_by_the_page(self):
        keys = set(re.findall(r"(?:^|[{,\s])([A-Z][A-Z0-9]*):", re.search(r"const m=\{(.*?)\};\s*xml=", self.page, re.S).group(1)))
        for name in ("TPL", "TPL_PJ"):
            placeholders = set(re.findall(r"\{\{(\w+)\}\}", template(self.page, name).read("word/document.xml").decode("utf-8")))
            self.assertLessEqual(placeholders, keys, f"{name} has placeholders the page never fills")

    def test_the_page_sends_to_the_platform_and_goes_to_the_providers_page(self):
        self.assertNotIn("api.esign.com.br", self.page)                                # nothing invented
        self.assertNotRegex(self.page, r'WEBHOOK_URL\s*=\s*"https?://')
        self.assertIn('/api/esign/"+encodeURIComponent(ESIGN_DOMAIN)+"/document', self.page)
        self.assertIn("location.href=link", self.page)
        self.assertIn("consent:true", self.page)
        self.assertIn("docx_b64:docx", self.page)
        self.assertNotIn("procuracao_docx_base64", self.page)

    def test_the_platforms_own_button_does_not_show(self):
        self.assertIn(".esign{display:none!important}", self.page)

    def test_the_rest_of_the_page_is_the_original(self):
        if not os.path.isfile(ORIGINAL):
            self.skipTest("Desmultado.html is not in the repository root")
        original = read(ORIGINAL)
        strip = lambda p: re.sub(r'const TPL(?:_PJ)?="[A-Za-z0-9+/=]+"', "TPL", p)       # noqa: E731
        a, b = strip(original), strip(self.page)
        self.assertGreater(len(b), len(a) * 0.97)
        for must in ('id="mpf"', 'id="mpj"', "function buildDocx", "function missing", "function rowData", 'id="csv"', 'id="doc"'):
            self.assertIn(must, b)


if __name__ == "__main__":
    unittest.main()
