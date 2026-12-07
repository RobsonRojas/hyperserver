"""Unit tests for AI editing of uploaded static sites."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import llm_adapter
import release_store
import site_agent


class TestUploadedStaticAgent(unittest.TestCase):

    def setUp(self):
        self.site_dir = tempfile.mkdtemp(prefix="uploaded_static_agent_")
        with open(os.path.join(self.site_dir, "index.html"), "w", encoding="utf-8") as fh:
            fh.write("<html><body><h1>Old title</h1></body></html>")
        with open(os.path.join(self.site_dir, "style.css"), "w", encoding="utf-8") as fh:
            fh.write("h1 { color: blue; }")
        self.releases = tempfile.mkdtemp(prefix="uploaded_static_releases_")
        self._restore_env = {}
        for key in ("RELEASES_ENABLED", "RELEASES_DIR", "STORAGE_BACKEND"):
            self._restore_env[key] = os.environ.pop(key, None)

    def tearDown(self):
        for key, value in self._restore_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(self.site_dir, ignore_errors=True)
        shutil.rmtree(self.releases, ignore_errors=True)

    def enable_releases(self):
        os.environ["RELEASES_ENABLED"] = "true"
        os.environ["STORAGE_BACKEND"] = "local"
        os.environ["RELEASES_DIR"] = self.releases

    def test_detects_uploaded_static_site(self):
        self.assertTrue(site_agent.is_uploaded_static_site(self.site_dir))

    def test_two_quoted_phrases_without_a_replace_verb_are_not_a_literal_replacement(self):
        # 'o botão "A" deve substituir o botão "B"': "A" is the NEW text. Never swap it for "B".
        with self.assertRaises(site_agent.CustomizationError):
            site_agent._apply_static_deterministic(self.site_dir, 'O botão "Old title" deve substituir a função do botão "New title"')
        with open(os.path.join(self.site_dir, "index.html"), encoding="utf-8") as fh:
            self.assertIn("Old title", fh.read())

    def test_explicit_replace_verbs_with_por_or_para_still_work(self):
        site_agent._apply_static_deterministic(self.site_dir, 'Troque o título "Old title" para "New title"')
        with open(os.path.join(self.site_dir, "index.html"), encoding="utf-8") as fh:
            self.assertIn("New title", fh.read())

    def test_text_inside_the_platform_esign_button_is_not_editable_by_the_agent(self):
        import esign_button
        path = os.path.join(self.site_dir, "index.html")
        with open(path, encoding="utf-8") as fh:
            html = fh.read()
        html = html.replace("</body>", esign_button.render_button("d.example", True) + "</body>", 1) if "</body>" in html else html + esign_button.render_button("d.example", True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(html)
        with self.assertRaises(site_agent.CustomizationError) as ctx:
            site_agent.replace_in_uploaded_file(self.site_dir, "index.html", "Assinar documento</button><form", "x")
        self.assertIn("botão de assinatura", str(ctx.exception))
        with self.assertRaises(site_agent.CustomizationError):
            site_agent.replace_in_uploaded_file(self.site_dir, "index.html", "Assinar documento", "Assinar procuração")
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), html)

    def read_index(self):
        with open(os.path.join(self.site_dir, "index.html"), encoding="utf-8") as fh:
            return fh.read()

    def insert(self, anchor, content, position="after", rel="index.html"):
        return site_agent._execute_tool(self.site_dir, "insert_in_file", {"relpath": rel, "anchor": anchor, "position": position, "content": content})

    def test_insert_after_and_before_an_anchor_publishes_and_reports_what_was_inserted(self):
        result = self.insert("<h1>Old title</h1>", "<p id=\"novo\">depois</p>")
        self.assertIn("<h1>Old title</h1><p id=\"novo\">depois</p>", self.read_index())
        self.assertEqual(result["inserted"]["file"], "index.html")
        self.assertIn("depois", result["inserted"]["content"])
        self.assertIn("inserido em index.html", result["summary"])
        self.insert("<h1>Old title</h1>", "<p>antes</p>", position="before")
        self.assertIn("<p>antes</p><h1>Old title</h1>", self.read_index())

    def test_insert_a_script_into_the_page(self):
        self.insert("</body>", "<script>document.title='ok'</script>", position="before")
        self.assertIn("<script>document.title='ok'</script></body>", self.read_index())

    def test_insert_with_a_missing_or_repeated_anchor_changes_nothing(self):
        before = self.read_index()
        with self.assertRaises(site_agent.CustomizationError):
            self.insert("nao existe", "<p>x</p>")
        with open(os.path.join(self.site_dir, "index.html"), "w", encoding="utf-8") as fh:
            fh.write("<html><body><p>a</p><p>a</p></body></html>")
        repeated = self.read_index()
        with self.assertRaises(site_agent.CustomizationError) as ctx:
            self.insert("<p>a</p>", "<p>x</p>")
        self.assertIn("2 vezes", str(ctx.exception))
        self.assertEqual(self.read_index(), repeated)
        self.assertNotEqual(before, repeated)

    def test_insert_over_the_size_limit_is_refused(self):
        os.environ["LLM_INSERT_MAX_CHARS"] = "300"
        self.addCleanup(os.environ.pop, "LLM_INSERT_MAX_CHARS", None)
        before = self.read_index()
        with self.assertRaises(site_agent.CustomizationError) as ctx:
            self.insert("<h1>Old title</h1>", "<p>" + "x" * 400 + "</p>")
        self.assertIn("limite", str(ctx.exception))
        self.assertEqual(self.read_index(), before)

    def test_insert_never_pulls_in_code_or_pages_from_elsewhere(self):
        before = self.read_index()
        for bad in ('<script src="https://evil.example/x.js"></script>', '<iframe src="https://x.example"></iframe>',
                    '<link rel="stylesheet" href="//x.example/a.css">', '<style>@import url(https://x.example/a.css);</style>',
                    "<script>import('https://x.example/m.js')</script>"):
            with self.assertRaises(site_agent.CustomizationError, msg=bad):
                self.insert("</body>", bad, position="before")
        self.assertEqual(self.read_index(), before)

    def test_insert_that_the_upload_validator_rejects_publishes_nothing(self):
        before = self.read_index()
        with self.assertRaises(site_agent.CustomizationError):
            self.insert("</body>", '<meta http-equiv="refresh" content="0; url=https://x.example">', position="before")
        self.assertEqual(self.read_index(), before)

    def test_insert_inside_or_next_to_the_platform_block_is_refused(self):
        import esign_button
        block = esign_button.render_button("d.example", True)
        with open(os.path.join(self.site_dir, "index.html"), "w", encoding="utf-8") as fh:
            fh.write("<html><body><main>" + block + "</main></body></html>")
        before = self.read_index()
        with self.assertRaises(site_agent.CustomizationError):
            self.insert("Assinar documento</button>", "<i>x</i>")
        with self.assertRaises(site_agent.CustomizationError):
            self.insert('<form id="esign-form"', "<i>x</i>", position="before")
        self.assertEqual(self.read_index(), before)

    def test_insert_is_not_available_on_template_sites(self):
        with open(os.path.join(self.site_dir, "site.json"), "w", encoding="utf-8") as fh:
            fh.write("{}")
        with self.assertRaises(site_agent.CustomizationError):
            site_agent._execute_tool(self.site_dir, "insert_in_file", {"relpath": "index.html", "anchor": "x", "position": "after", "content": "y"})

    # ---- set_esign_prefill (openspec: ai-esign-prefill-tool-and-honest-noop) ----

    PAGE_WITH_FORMS = ('<!doctype html><html><body><main><h2>Atendimento Empresa</h2><input id="nome-pj"><input id="mail">'
                       '<h2>Atendimento Pessoa Física</h2><input id="nome-pf"><button id="sign">Assinar procuração</button></main></body></html>')

    def esign_site(self, page=None):
        import esign_button
        with open(os.path.join(self.site_dir, "index.html"), "w", encoding="utf-8") as fh:
            fh.write(esign_button.inject_static("d.example", {"pages": ["index.html"], "available": True}, {"index.html": page or self.PAGE_WITH_FORMS})["index.html"])

    def prefill(self, button="#sign", name_from="#nome-pj, #nome-pf", email_from="#mail"):
        return site_agent._execute_tool(self.site_dir, "set_esign_prefill",
                                        {"relpath": "index.html", "button": button, "name_from": name_from, "email_from": email_from})

    def test_prefill_marks_the_button_writes_the_attributes_and_drops_the_platform_button(self):
        self.esign_site()
        self.assertIn("data-esign-open", self.read_index())
        result = self.prefill()
        html = self.read_index()
        self.assertIn('<button id="sign" data-esign-trigger data-esign-name-from="#nome-pj, #nome-pf" data-esign-email-from="#mail">Assinar procuração</button>', html)
        self.assertNotIn("data-esign-open", html)                 # the block was written again, without its own button
        self.assertEqual(html.count("data-esign-button"), 1)
        self.assertIn("data-esign-form", html)
        self.assertIn("ligado aos campos", result["summary"])

    def test_prefill_is_repeatable_and_replaces_the_previous_fields(self):
        self.esign_site()
        self.prefill()
        once = self.read_index()
        self.prefill()
        self.assertEqual(self.read_index(), once)
        self.prefill(name_from="#nome-pf", email_from="")
        html = self.read_index()
        self.assertEqual(html.count("data-esign-name-from"), 1)
        self.assertNotIn("data-esign-email-from", html)
        self.assertEqual(html.count("data-esign-trigger"), 1)

    def test_prefill_finds_the_button_by_its_visible_text(self):
        self.esign_site()
        self.prefill(button="assinar PROCURAÇÃO")
        self.assertIn("data-esign-trigger", self.read_index())

    def test_prefill_refusals_change_nothing(self):
        self.esign_site()
        before = self.read_index()
        for kwargs in ({"name_from": "#nao-existe"}, {"name_from": "div > #nome-pj"}, {"button": "#fantasma"}, {"button": "texto que nao existe"},
                       {"name_from": "", "email_from": ""}, {"name_from": "#esign-form"}):
            with self.assertRaises(site_agent.CustomizationError, msg=str(kwargs)):
                self.prefill(**kwargs)
        self.assertEqual(self.read_index(), before)

    def test_prefill_needs_an_active_signature_on_the_page(self):
        with open(os.path.join(self.site_dir, "index.html"), "w", encoding="utf-8") as fh:
            fh.write(self.PAGE_WITH_FORMS)
        with self.assertRaises(site_agent.CustomizationError) as ctx:
            self.prefill()
        self.assertIn("não está ativa", str(ctx.exception))

    def test_prefill_with_two_buttons_of_the_same_text_asks_for_the_id(self):
        self.esign_site(self.PAGE_WITH_FORMS.replace("</main>", '<button id="outro">Assinar procuração</button></main>'))
        with self.assertRaises(site_agent.CustomizationError) as ctx:
            self.prefill(button="Assinar procuração")
        self.assertIn("2 botões", str(ctx.exception))
        self.prefill(button="#outro")

    def test_marking_a_button_with_replace_also_drops_the_platform_button(self):
        self.esign_site()
        site_agent.replace_in_uploaded_file(self.site_dir, "index.html", '<button id="sign">', '<button id="sign" data-esign-trigger>')
        self.assertNotIn("data-esign-open", self.read_index())

    def test_prefill_on_the_real_desmultado_page(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "Desmultado.html")
        if not os.path.isfile(path):
            self.skipTest("Desmultado.html is not in the repository root")
        with open(path, encoding="utf-8") as fh:
            self.esign_site(fh.read())
        self.prefill(button="#sign", name_from="#nome", email_from="#email")
        html = self.read_index()
        self.assertIn('id="sign" data-esign-trigger data-esign-name-from="#nome" data-esign-email-from="#email"', html)
        self.assertNotIn("data-esign-open", html)

    def test_replaces_text_and_preserves_other_file(self):
        result = site_agent.apply_instruction(
            self.site_dir,
            'substitua "Old title" por "New title"',
        )
        with open(os.path.join(self.site_dir, "index.html"), encoding="utf-8") as fh:
            html = fh.read()
        with open(os.path.join(self.site_dir, "style.css"), encoding="utf-8") as fh:
            css = fh.read()
        self.assertIn("New title", html)
        self.assertEqual(css, "h1 { color: blue; }")
        self.assertEqual(result["files"], ["index.html"])
        self.assertNotIn("release_id", result)  # releases are off by default

    def test_edit_publishes_a_release_when_enabled(self):
        self.enable_releases()
        result = site_agent.apply_instruction(
            self.site_dir,
            'substitua "Old title" por "New title"',
        )
        self.assertIn("release_id", result)
        self.assertNotIn("release_error", result)
        store = release_store.LocalStorage(self.releases)
        domain = os.path.basename(self.site_dir)
        self.assertEqual(release_store.read_pointer(store, domain)["release"], result["release_id"])
        with open(os.path.join(self.site_dir, "index.html"), encoding="utf-8") as fh:
            self.assertIn("New title", fh.read())

    def test_rejected_edit_creates_no_release(self):
        self.enable_releases()
        with self.assertRaises(site_agent.CustomizationError):
            site_agent.replace_in_uploaded_file(self.site_dir, "index.html", "Old title", "<?php echo 1; ?>")
        domain = os.path.basename(self.site_dir)
        store = release_store.LocalStorage(self.releases)
        self.assertIsNone(release_store.read_pointer(store, domain))
        self.assertEqual(release_store.list_releases(store, domain), [])

    def test_release_failure_is_reported_and_the_edit_stays_live(self):
        self.enable_releases()
        os.environ["STORAGE_BACKEND"] = "ftp"  # unsupported backend: publishing fails after the local swap
        result = site_agent.apply_instruction(
            self.site_dir,
            'substitua "Old title" por "New title"',
        )
        self.assertIn("release_error", result)
        self.assertNotIn("release_id", result)
        with open(os.path.join(self.site_dir, "index.html"), encoding="utf-8") as fh:
            self.assertIn("New title", fh.read())

    def test_publish_static_swaps_the_whole_directory_and_publishes(self):
        self.enable_releases()
        root = tempfile.mkdtemp(prefix="uploaded_static_publish_")
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        os.makedirs(os.path.join(root, "upload.example"))
        with open(os.path.join(root, "upload.example", "stale.txt"), "w", encoding="utf-8") as fh:
            fh.write("old")
        result = site_agent.publish_static(root, "upload.example", [
            {"path": "index.html", "content": "<h1>new</h1>"},
            {"path": "assets/style.css", "content": "body{}"},
        ])
        self.assertTrue(result["ok"])
        self.assertIn("release_id", result)
        self.assertFalse(os.path.exists(os.path.join(root, "upload.example", "stale.txt")))
        self.assertEqual(os.listdir(os.path.join(root, ".staging")), [])

    def test_publish_static_works_when_the_output_root_is_a_symlink(self):
        # Production: <release>/output is a symlink to the shared output directory. Every upload failed with
        # "path escapes site directory" because the containment check compared a realpath with an abspath.
        real = tempfile.mkdtemp(prefix="uploaded_static_real_")
        self.addCleanup(shutil.rmtree, real, ignore_errors=True)
        link = real + "-link"
        os.symlink(real, link)
        self.addCleanup(os.unlink, link)
        result = site_agent.publish_static(link, "upload.example", [
            {"path": "index.html", "content": "<h1>new</h1>"},
            {"path": "assets/style.css", "content": "body{}"},
        ])
        self.assertTrue(result["ok"])
        with open(os.path.join(real, "upload.example", "assets", "style.css"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "body{}")
        with self.assertRaises(site_agent.CustomizationError):   # traversal is still refused through the link
            site_agent.publish_static(link, "upload.example", [{"path": "../escape.html", "content": "x"}])

    def test_static_inventory_excludes_unsupported_files(self):
        with open(os.path.join(self.site_dir, "notes.txt"), "w", encoding="utf-8"):
            pass
        inventory = llm_adapter.build_inventory(self.site_dir)
        self.assertIn("index.html", inventory["files"])
        self.assertIn("style.css", inventory["files"])
        self.assertNotIn("notes.txt", inventory["files"])
        self.assertTrue(all(os.path.splitext(path)[1].lower() in {".html", ".css", ".js"}
                            for path in inventory["files"]))

    def test_explicit_template_mode_preserves_template_routing(self):
        with self.assertRaises(site_agent.CustomizationError):
            site_agent.apply_instruction(
                self.site_dir,
                'substitua "Old title" por "New title"',
                customization_mode="template",
            )

    def test_rejected_unsafe_edit_rolls_back(self):
        with self.assertRaises(site_agent.CustomizationError) as ctx:
            site_agent.replace_in_uploaded_file(
                self.site_dir,
                "index.html",
                "Old title",
                "<?php echo 1; ?>",
            )
        self.assertIn("validation failed", str(ctx.exception))
        with open(os.path.join(self.site_dir, "index.html"), encoding="utf-8") as fh:
            self.assertIn("Old title", fh.read())


if __name__ == "__main__":
    unittest.main()
