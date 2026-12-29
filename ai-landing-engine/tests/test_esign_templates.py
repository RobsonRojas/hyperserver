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


def filled_xml(xml, values, upper=()):
    out = t.fill({"docx_b64": word(xml), "values": values, "upper": list(upper)})
    raw = base64.b64decode(out["docx_b64"])
    return zipfile.ZipFile(io.BytesIO(raw)).read("word/document.xml").decode(), out["missing"], raw


class FillTests(unittest.TestCase):
    def test_markers_are_replaced_and_the_rest_is_kept(self):
        xml, missing, raw = filled_xml('<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>Eu, {{NOME}}, CPF {{CPF}}.</w:t></w:r></w:p>', {"NOME": "Maria", "CPF": "123"})
        self.assertIn("<w:rPr><w:b/></w:rPr><w:t>Eu, Maria, CPF 123.</w:t>", xml)
        self.assertEqual(missing, [])
        self.assertEqual(zipfile.ZipFile(io.BytesIO(raw)).read("[Content_Types].xml"), b"<Types/>")

    def test_upper_case_and_xml_escaping(self):
        xml, _, _ = filled_xml("<w:p><w:r><w:t>{{NOME}} / {{RAZAO}}</w:t></w:r></w:p>", {"NOME": "joão ação", "RAZAO": "A & B <ltda>"}, ["NOME"])
        self.assertIn("JOÃO AÇÃO / A &amp; B &lt;ltda&gt;", xml)
        self.assertNotIn("<ltda>", xml)

    def test_a_marker_split_across_runs_is_still_replaced(self):
        xml, missing, _ = filled_xml('<w:p><w:r><w:t>Nome: {{NO</w:t></w:r><w:r><w:rPr><w:i/></w:rPr><w:t>ME}} fim</w:t></w:r></w:p>', {"NOME": "Ana"})
        self.assertIn("Nome: Ana fim", xml)
        self.assertNotIn("{{", xml)
        self.assertEqual(missing, [])

    def test_a_value_without_text_is_left_empty_and_listed_once(self):
        xml, missing, _ = filled_xml("<w:p><w:r><w:t>[{{COMP}}] [{{COMP}}] [{{NOME}}]</w:t></w:r></w:p>", {"NOME": "Ana", "COMP": "  "})
        self.assertIn("[] [] [Ana]", xml)
        self.assertEqual(missing, ["COMP"])

    def test_a_line_break_in_a_value_becomes_a_word_line_break(self):
        xml, _, _ = filled_xml("<w:p><w:r><w:t>{{PODERES}}</w:t></w:r></w:p>", {"PODERES": "um\ndois"})
        self.assertIn('<w:t>um</w:t><w:br/><w:t xml:space="preserve">dois</w:t>', xml)

    def test_control_characters_and_a_value_that_looks_like_a_marker_are_harmless(self):
        xml, _, _ = filled_xml("<w:p><w:r><w:t>{{NOME}}</w:t></w:r></w:p>", {"NOME": "a\x00b{{CPF}}"})
        self.assertIn("ab{{CPF}}", xml)   # the swap is a single pass: what a visitor types is never read as a marker

    def test_bad_input_is_refused(self):
        self.assertIn("error", t.fill({"docx_b64": word("<w:p/>"), "values": "x"}))
        self.assertIn("error", t.fill({"docx_b64": base64.b64encode(b"nope").decode(), "values": {}}))
        macro = docx({**BASE, "word/document.xml": "<w:document/>", "word/vbaProject.bin": "x"})
        self.assertIn("error", t.fill({"docx_b64": macro, "values": {}}))

    def test_every_starter_template_fills_without_leftover_markers(self):
        for key, tpl in t.LIBRARY.items():
            got = t.library_get(key)
            values = {f["key"]: "valor " + f["key"].lower() for f in got["fields"]}
            out = t.fill({"docx_b64": got["docx_b64"], "values": values})
            xml = zipfile.ZipFile(io.BytesIO(base64.b64decode(out["docx_b64"]))).read("word/document.xml").decode()
            self.assertNotIn("{{", xml, key)


class WiringViewTests(unittest.TestCase):
    """The panel's read-only view of what the pages declare (command `wiring`)."""

    def setUp(self):
        import shutil
        import tempfile
        self.dir = tempfile.mkdtemp(prefix="wiring-view-")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def test_lists_what_a_page_declares_and_what_is_missing(self):
        tid = "b" * 32
        with open(os.path.join(self.dir, "index.html"), "w", encoding="utf-8") as fh:
            fh.write('<input id="nome" data-esign-bind="NOME"><input id="cpf"><button id="sign" data-esign-send="%s">Assinar</button>' % tid)
        templates = [{"id": tid, "name": "Procuração", "fields": [{"key": "NOME", "required": True}, {"key": "CPF", "required": True}]}]
        out = t.wiring({"site_dir": self.dir, "templates": templates})
        page = out["pages"]["index.html"]
        self.assertEqual(page["send"]["button"], "#sign")
        self.assertEqual([b["key"] for b in page["bindings"]], ["NOME"])
        self.assertTrue(any("CPF" in p for p in out["open"]), out["open"])

    def test_a_missing_site_is_an_error_and_other_files_are_ignored(self):
        self.assertIn("error", t.wiring({"site_dir": os.path.join(self.dir, "nope")}))
        with open(os.path.join(self.dir, "notes.txt"), "w") as fh:
            fh.write('<input data-esign-bind="NOME">')
        self.assertEqual(t.wiring({"site_dir": self.dir, "templates": []}), {"pages": {}, "open": []})
