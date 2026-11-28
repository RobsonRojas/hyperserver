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
        self.assertEqual(esign_button.normalize_state({"available": 1}), {"available": True, "pages": ["index.html"]})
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


if __name__ == "__main__":
    unittest.main()
