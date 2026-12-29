"""The standard signature button (openspec: add-e-signature-providers, 4.1 and 4.2)."""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import esign_button  # noqa: E402
import site_render  # noqa: E402

PAGE = "<!DOCTYPE html><html><body><main><h1>Oi</h1></main></body></html>"


def data(available=True, pages=("index.html",)):
    return {"site": {"esign": {"available": available, "pages": list(pages)}}}


class Button(unittest.TestCase):
    def test_no_state_means_no_button(self):
        self.assertEqual(esign_button.inject("a.example", {"site": {}}, {"index.html": PAGE}), {"index.html": PAGE})

    def test_same_html_for_every_provider(self):
        # The provider never reaches the page: the state has no provider field, and the output has none of the names.
        out = esign_button.inject("a.example", data(), {"index.html": PAGE})
        text = out["index.html"].lower()
        for name in ("zapsign", "clicksign", "d4sign", "autentique", "docusign", "gov.br", "govbr"):
            self.assertNotIn(name, text)
        self.assertEqual(out["index.html"], esign_button.inject("a.example", data(), {"index.html": PAGE})["index.html"])

    def test_button_form_and_script(self):
        out = esign_button.inject("a.example", data(), {"index.html": PAGE, "x/y.html": PAGE})
        self.assertIn('data-esign-open', out["index.html"])
        self.assertIn('data-esign-domain="a.example"', out["index.html"])
        self.assertIn('<script src="esign.js" defer>', out["index.html"])
        self.assertNotIn("x/y.html", [k for k in out if "esign" in out[k] and k != "index.html"])  # only configured pages
        self.assertIn("exige JavaScript", out["index.html"])
        self.assertIn("esign.js", out)
        self.assertNotIn("token", out["index.html"].lower().replace("data-esign", ""))  # no secret in the markup

    def test_nested_page_uses_a_relative_script_path(self):
        out = esign_button.inject("a.example", data(pages=("x/y.html",)), {"x/y.html": PAGE})
        self.assertIn('src="../esign.js"', out["x/y.html"])

    def test_unavailable_is_disabled_with_a_reason_and_no_script(self):
        out = esign_button.inject("a.example", data(available=False), {"index.html": PAGE})
        self.assertIn("disabled", out["index.html"])
        self.assertIn("ainda não está disponível", out["index.html"])
        self.assertNotIn("<script", out["index.html"])
        self.assertNotIn("esign.js", out)

    def test_slot_marker_decides_the_position(self):
        page = "<!DOCTYPE html><html><body><main><p>a</p><div data-esign-slot></div><p>b</p></main></body></html>"
        html = esign_button.inject("a.example", data(), {"index.html": page})["index.html"]
        self.assertLess(html.index("<p>a</p>"), html.index("data-esign-open"))
        self.assertLess(html.index("data-esign-open"), html.index("<p>b</p>"))
        self.assertNotIn("data-esign-slot", html)

    def test_page_without_main_or_missing_is_left_alone(self):
        out = esign_button.inject("a.example", data(pages=("a.html", "missing.html")), {"a.html": "<html><body>x</body></html>"})
        self.assertNotIn("esign", out["a.html"])
        self.assertNotIn("esign.js", out)

    def test_domain_is_escaped(self):
        html = esign_button.render_button('a"><script>x</script>', True)
        self.assertNotIn("<script>x", html)

    def test_state_validation(self):
        self.assertEqual(esign_button.normalize_state({"available": 1}), {"available": True, "provider_ready": True, "pages": ["index.html"]})
        self.assertEqual(esign_button.normalize_state({"provider_ready": 1}), {"available": False, "provider_ready": True, "pages": ["index.html"]})
        self.assertEqual(esign_button.normalize_state({}), {"available": False, "provider_ready": False, "pages": ["index.html"]})
        for bad in ({"pages": []}, {"pages": ["../x.html"]}, {"pages": ["a.txt"]}, {"pages": "index.html"}, {"pages": [1]}, []):
            with self.assertRaises(ValueError):
                esign_button.normalize_state(bad)

    def test_script_has_no_provider_and_uses_textcontent_only(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "esign.js"), encoding="utf-8") as fh:
            js = fh.read()
        # Only an embedded-widget provider is named, and only through its fixed hosts: any other provider signs through a
        # link the server returns, so the script knows nothing about it.
        self.assertNotRegex(js.lower(), r"zapsign|autentique|docusign")
        self.assertEqual(sorted(set(re.findall(r"https://[a-z0-9.-]+", js))), ["https://app.clicksign.com", "https://assinador.iti.br", "https://cdn-public-library.clicksign.com", "https://sandbox.clicksign.com", "https://sandbox.d4sign.com.br", "https://secure.d4sign.com.br"])
        self.assertIn('var CLICKSIGN_SCRIPT = "https://cdn-public-library.clicksign.com/', js)
        self.assertNotIn("innerHTML", js)
        self.assertIn('indexOf("https://") !== 0', js)  # only https links are opened

    def test_render_site_includes_the_button(self):
        d = {"site": {"esign": {"available": True, "pages": ["index.html"]}}}
        pages = site_render.render_site("salon", "a.example", {**d, "site": {**d["site"]}})
        # Templates differ; whichever has a <main> on index.html gets it.
        if "</main>" in pages.get("index.html", ""):
            self.assertIn("data-esign-open", pages["index.html"])
            self.assertIn("esign.js", pages)


class StaticSite(unittest.TestCase):
    """An uploaded static site: the owner's own HTML is edited in place and must survive repeated saves."""
    STATE = {"available": True, "pages": ["index.html"]}

    def run_twice(self, page):
        once = esign_button.inject_static("a.example", self.STATE, {"index.html": page})
        twice = esign_button.inject_static("a.example", self.STATE, {"index.html": once["index.html"]})
        return once, twice

    def test_repeated_saves_leave_one_button_and_one_script(self):
        once, twice = self.run_twice(PAGE)
        self.assertEqual(once["index.html"], twice["index.html"])
        self.assertEqual(twice["index.html"].count("data-esign-open"), 1)
        self.assertEqual(twice["index.html"].count('src="esign.js"'), 1)
        self.assertIn("esign.js", twice)

    def test_it_goes_before_main_ends_or_in_the_owners_slot_or_before_body(self):
        self.assertIn("</section></main>", esign_button.inject_static("a.example", self.STATE, {"index.html": PAGE})["index.html"])
        slot = "<html><body><p>a</p><div data-esign-slot></div><p>b</p></body></html>"
        out = esign_button.inject_static("a.example", self.STATE, {"index.html": slot})["index.html"]
        self.assertTrue(out.index("<p>a</p>") < out.index("data-esign-open") < out.index("<p>b</p>"))
        self.assertNotIn("data-esign-slot", out)
        bare = "<html><body><p>só isto</p></body></html>"
        self.assertIn("data-esign-open", esign_button.inject_static("a.example", self.STATE, {"index.html": bare})["index.html"])
        self.assertEqual(esign_button.inject_static("a.example", self.STATE, {"index.html": "<p>fragment</p>"})["index.html"], "<p>fragment</p>")

    def test_a_button_already_there_is_replaced_where_it_stands(self):
        once = esign_button.inject_static("a.example", self.STATE, {"index.html": "<html><body><div data-esign-slot></div><footer>f</footer></body></html>"})
        off = esign_button.inject_static("a.example", {"available": False, "pages": ["index.html"]}, {"index.html": once["index.html"]})
        html = off["index.html"]
        self.assertIn("data-esign-unavailable", html)
        self.assertNotIn("data-esign-open", html)
        self.assertNotIn("esign.js", html)                       # no script for a disabled button
        self.assertTrue(html.index("data-esign-unavailable") < html.index("<footer>"))
        self.assertNotIn("esign.js", off)

    def test_missing_pages_are_skipped_and_the_script_only_comes_with_a_usable_button(self):
        out = esign_button.inject_static("a.example", {"available": True, "pages": ["nope.html"]}, {})
        self.assertEqual(out, {})
        off = esign_button.inject_static("a.example", {"available": False, "pages": ["index.html"]}, {"index.html": PAGE})
        self.assertNotIn("esign.js", off)

    def test_set_esign_edits_the_files_of_an_uploaded_site_and_is_repeatable(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as root:
            site = os.path.join(root, "meu-site-u1")
            os.makedirs(site)
            with open(os.path.join(site, "index.html"), "w", encoding="utf-8") as fh:
                fh.write("<!doctype html><html><body><main><h1>Olá, procuração</h1></main></body></html>")
            first = site_render.set_esign(site, {"available": True, "pages": ["index.html", "outra.html"]})
            self.assertEqual((first["static"], first["written"], first["missing"]), (True, ["esign-form.js", "esign.js", "index.html"], ["outra.html"]))
            html = open(os.path.join(site, "index.html"), encoding="utf-8").read()
            self.assertIn('data-esign-domain="meu-site-u1"', html)
            self.assertIn("Olá, procuração", html)
            second = site_render.set_esign(site, {"available": True, "pages": ["index.html"]})
            self.assertEqual(second["written"], [])                      # nothing changed: nothing rewritten
            site_render.set_esign(site, {"available": False, "pages": ["index.html"]})
            self.assertIn("data-esign-unavailable", open(os.path.join(site, "index.html"), encoding="utf-8").read())
            self.assertEqual([n for n in os.listdir(site) if n.endswith(".tmp")], [])

    def test_set_crm_on_an_uploaded_site_validates_and_changes_no_page(self):
        import tempfile
        with tempfile.TemporaryDirectory() as root:
            site = os.path.join(root, "meu-site-u1")
            os.makedirs(site)
            page = "<!doctype html><html><body><main>x</main></body></html>"
            with open(os.path.join(site, "index.html"), "w", encoding="utf-8") as fh:
                fh.write(page)
            result = site_render.set_crm(site, {"enabled": True, "forms": []})
            self.assertEqual((result["static"], result["crm"]["enabled"]), (True, True))
            self.assertEqual(open(os.path.join(site, "index.html"), encoding="utf-8").read(), page)
            with self.assertRaises(ValueError):
                site_render.set_crm(site, {"forms": "not a list"})          # still validated


class OwnerTrigger(unittest.TestCase):
    """openspec: esign-trigger-on-existing-button"""
    STATE = {"available": True, "pages": ["index.html"]}
    MINE = '<!DOCTYPE html><html><body><main><button id="sign" data-esign-trigger>Assinar procuração</button></main></body></html>'
    PLAIN = '<!DOCTYPE html><html><body><main><button id="sign">Assinar procuração</button></main></body></html>'

    def run_static(self, html):
        return esign_button.inject_static("a.example", self.STATE, {"index.html": html})["index.html"]

    def test_without_marker_the_platform_button_stays(self):
        self.assertIn("data-esign-open", self.run_static(self.PLAIN))

    def test_with_marker_there_is_no_platform_button_but_the_form_stays(self):
        out = self.run_static(self.MINE)
        self.assertNotIn("data-esign-open", out)
        self.assertNotIn("Assinar documento", out)
        self.assertIn("data-esign-form", out)
        self.assertIn("Assinar procuração", out)

    def test_marker_added_after_the_block_exists_and_repeating_is_stable(self):
        first = self.run_static(self.PLAIN)
        self.assertIn("Assinar documento", first)
        marked = first.replace('<button id="sign">', '<button id="sign" data-esign-trigger>')
        second = self.run_static(marked)
        self.assertNotIn("Assinar documento", second)
        self.assertEqual(second.count("data-esign-button"), 1)
        self.assertEqual(self.run_static(second), second)

    def test_the_marker_inside_the_platform_block_does_not_count(self):
        self.assertTrue(esign_button._has_trigger(self.MINE))
        self.assertFalse(esign_button._has_trigger('<section class="esign" data-esign-button>data-esign-trigger</section>'))


class PageReadyBlock(unittest.TestCase):
    """openspec: esign-sign-page-document. A provider without a fixed document can still receive the page's own document."""
    PAGE_HTML = "<!DOCTYPE html><html><body><main><h1>Oi</h1></main></body></html>"

    def run_static(self, **state):
        return esign_button.inject_static("a.example", {"pages": ["index.html"], **state}, {"index.html": self.PAGE_HTML})["index.html"]

    def test_provider_ready_without_a_fixed_document_leaves_a_hidden_marker_and_no_visible_button(self):
        out = self.run_static(available=False, provider_ready=True)
        self.assertIn('data-esign-domain="a.example" data-esign-unavailable data-esign-page-ready hidden', out)
        self.assertNotIn("Assinar documento", out)
        self.assertNotIn("ainda não está disponível", out)
        self.assertNotIn("esign.js", out)                      # nothing to run: the page does its own thing

    def test_no_provider_keeps_the_visible_disabled_button_and_note(self):
        out = self.run_static(available=False, provider_ready=False)
        self.assertIn("data-esign-unavailable", out)
        self.assertNotIn("data-esign-page-ready", out)
        self.assertIn("ainda não está disponível", out)

    def test_an_active_block_is_ready_by_definition(self):
        self.assertIn("data-esign-page-ready", self.run_static(available=True, provider_ready=False))

    def test_the_marker_is_repeatable_and_replaced_when_the_state_changes(self):
        first = self.run_static(available=False, provider_ready=True)
        again = esign_button.inject_static("a.example", {"pages": ["index.html"], "available": False, "provider_ready": True}, {"index.html": first})["index.html"]
        self.assertEqual(first, again)
        active = esign_button.inject_static("a.example", {"pages": ["index.html"], "available": True}, {"index.html": first})["index.html"]
        self.assertEqual(active.count("data-esign-button"), 1)
        self.assertIn("Assinar documento", active)



class WiringScript(unittest.TestCase):
    """The script that acts on data-esign-bind/attach/send is added only to a page that declares a send button."""
    STATE = {"pages": ["index.html"], "available": False, "provider_ready": True}
    WIRED = '<!DOCTYPE html><html><body><main><button id="go" data-esign-send="' + "a" * 32 + '">Assinar</button></main></body></html>'

    def test_a_page_with_a_send_button_gets_one_script_tag_and_the_file(self):
        out = esign_button.inject_static("a.example", self.STATE, {"index.html": self.WIRED})
        self.assertEqual(out["index.html"].count('<script src="esign-wire.js" defer></script>'), 1)
        self.assertIn("data-esign-send", out["esign-wire.js"])
        again = esign_button.inject_static("a.example", self.STATE, {"index.html": out["index.html"]})
        self.assertEqual(again["index.html"], out["index.html"])                      # repeatable on its own output

    def test_a_nested_page_uses_a_relative_path(self):
        out = esign_button.inject_static("a.example", {**self.STATE, "pages": ["a/b.html"]}, {"a/b.html": self.WIRED})
        self.assertIn('<script src="../esign-wire.js" defer>', out["a/b.html"])

    def test_a_page_without_one_gets_nothing_and_a_removed_button_takes_the_tag_with_it(self):
        plain = esign_button.inject_static("a.example", self.STATE, {"index.html": PAGE})
        self.assertNotIn("esign-wire.js", plain)
        self.assertNotIn("esign-wire", plain["index.html"])
        wired = esign_button.inject_static("a.example", self.STATE, {"index.html": self.WIRED})["index.html"]
        without = esign_button.inject_static("a.example", self.STATE, {"index.html": wired.replace(' data-esign-send="' + "a" * 32 + '"', "")})
        self.assertNotIn("esign-wire", without["index.html"])
        self.assertNotIn("esign-wire.js", without)

    def test_without_a_provider_nothing_is_added(self):
        out = esign_button.inject_static("a.example", {"pages": ["index.html"], "available": False, "provider_ready": False}, {"index.html": self.WIRED})
        self.assertNotIn("esign-wire.js", out)

    def test_the_script_never_contains_the_marker_sequence_the_upload_validator_refuses(self):
        with open(os.path.join(os.path.dirname(esign_button.__file__), "esign-wire.js"), encoding="utf-8") as fh:
            source = fh.read()
        self.assertNotIn("{" + "{", source)

if __name__ == "__main__":
    unittest.main()