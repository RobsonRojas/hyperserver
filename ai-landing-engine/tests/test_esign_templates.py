"""The template checker and the starter library (openspec: esign-document-templates-and-automations, esign-document-templates)."""
import base64
import io
import os
import sys
import unittest
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import esign_templates as t  # noqa: E402


def docx(parts):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return base64.b64encode(buf.getvalue()).decode()


BASE = {"[Content_Types].xml": "<Types/>"}


def word(xml):
    return docx({**BASE, "word/document.xml": f"<w:document><w:body>{xml}</w:body></w:document>"})


FIELDS = [{"key": "NOME", "label": "Nome", "type": "text"}, {"key": "CPF", "label": "CPF", "type": "cpf", "applies": "pf"}]


class CheckTests(unittest.TestCase):
    def test_every_starter_template_is_valid(self):
        self.assertEqual(len(t.LIBRARY), 8)
        for key in t.LIBRARY:
            got = t.library_get(key)
            r = t.check({"docx_b64": got["docx_b64"], "fields": got["fields"]})
            self.assertTrue(r["ok"], (key, r))

    def test_a_marker_without_a_field_is_refused_and_listed(self):
        r = t.check({"docx_b64": word("<w:p><w:r><w:t>{{NOME}} {{ENDERECO}} {{CEP}}</w:t></w:r></w:p>"), "fields": FIELDS})
        self.assertFalse(r["ok"])
        self.assertEqual(r["missing"], ["ENDERECO", "CEP"])

    def test_a_marker_split_by_word_across_runs_is_found(self):
        xml = "<w:p><w:r><w:t>{{NO</w:t></w:r><w:r><w:t>ME}} e {{CP</w:t></w:r><w:r><w:t>F}}</w:t></w:r></w:p>"
        r = t.check({"docx_b64": word(xml), "fields": FIELDS})
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["placeholders"], ["NOME", "CPF"])

    def test_macros_and_non_word_files_are_refused(self):
        macro = docx({**BASE, "word/document.xml": "<w:document/>", "word/vbaProject.bin": "x"})
        self.assertFalse(t.check({"docx_b64": macro, "fields": FIELDS})["ok"])
        self.assertFalse(t.check({"docx_b64": base64.b64encode(b"not a zip").decode(), "fields": FIELDS})["ok"])
        self.assertFalse(t.check({"docx_b64": docx({"a.txt": "x"}), "fields": FIELDS})["ok"])
        self.assertFalse(t.check({"docx_b64": "###", "fields": FIELDS})["ok"])

    def test_a_zip_that_expands_too_much_is_refused_without_being_read(self):
        bomb = docx({**BASE, "word/document.xml": "<w:document/>", "word/big.bin": "0" * (21 * 1024 * 1024)})
        r = t.check({"docx_b64": bomb, "fields": FIELDS})
        self.assertFalse(r["ok"])
        self.assertIn("grande", r["errors"][0])

    def test_field_definitions_are_checked(self):
        ok = word("<w:p><w:r><w:t>{{NOME}}</w:t></w:r></w:p>")
        for bad in ([], "x", [{"key": "nome", "label": "x"}], [{"key": "NOME", "label": ""}], [{"key": "NOME", "label": "x", "type": "exe"}],
                    [{"key": "NOME", "label": "x", "applies": "zz"}], [{"key": "NOME", "label": "a"}, {"key": "NOME", "label": "b"}],
                    [{"key": "K%d" % i, "label": "x"} for i in range(61)]):
            self.assertFalse(t.check({"docx_b64": ok, "fields": bad})["ok"], bad)

    def test_unknown_properties_are_dropped(self):
        r = t.check({"docx_b64": word("<w:p><w:r><w:t>{{NOME}}</w:t></w:r></w:p>"), "fields": [{"key": "NOME", "label": "Nome", "script": "<x>", "type": "text"}]})
        self.assertEqual(r["fields"], [{"key": "NOME", "label": "Nome", "type": "text", "required": True, "applies": "both"}])


if __name__ == "__main__":
    unittest.main()
