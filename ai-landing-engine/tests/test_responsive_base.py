"""Responsive base (openspec: add-native-responsive-layouts, 5.2)."""

from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
import unittest

ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)

import site_render  # noqa: E402


class ResponsiveBaseTests(unittest.TestCase):
    def render(self, template):
        tmp = tempfile.mkdtemp(prefix="resp-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        site_render.instantiate(template, "resp-demo.test", tmp)
        return os.path.join(tmp, "resp-demo.test")

    def test_every_template_gets_the_base_and_loads_it_before_its_own_style(self):
        for template in site_render.list_templates() if hasattr(site_render, "list_templates") else ("landing-page", "real-estate", "salon"):
            name = template["name"] if isinstance(template, dict) else template
            out = self.render(name)
            self.assertTrue(os.path.isfile(os.path.join(out, "base.css")), name)
            html = open(os.path.join(out, "index.html"), encoding="utf-8").read()
            self.assertLess(html.index('href="base.css"'), html.index('href="style.css"'), name)
            self.assertRegex(html, r'<meta name="viewport" content="width=device-width, initial-scale=1">')

    def test_item_pages_reach_the_base_relatively(self):
        out = self.render("real-estate")
        html = open(os.path.join(out, "imovel", "ap-001"), encoding="utf-8").read()
        self.assertIn('href="../base.css"', html)

    def test_menu_is_a_script_free_toggle_with_labels(self):
        html = open(os.path.join(self.render("salon"), "index.html"), encoding="utf-8").read()
        self.assertIn('class="menu-check"', html)
        self.assertIn('for="menu-toggle"', html)
        self.assertIn('aria-label="Menu principal"', html)
        self.assertIn("site-menu", html)

    def test_base_css_contract(self):
        css = open(os.path.join(ENGINE_DIR, "base.css"), encoding="utf-8").read()
        for needle in ("max-width: 100%", "--ss-touch: 44px", "min-width: 720px", "prefers-reduced-motion", "safe-area-inset"):
            self.assertIn(needle, css)

    def test_injected_pieces_use_classes_not_fixed_inline_layout(self):
        import badge, share, tracking
        self.assertIn('class="ss-badge"', badge.fragment("abc123"))
        pages = share.apply("x.test", {"site": {"share": {"whatsapp": True}}}, {"index.html": "<!DOCTYPE html><html><body></body></html>"})
        self.assertIn('class="ss-share"', pages["index.html"])
        self.assertNotIn("position:fixed", tracking._notice())
        self.assertIn('class="ss-consent"', tracking._notice())

    def test_template_grids_cannot_overflow_a_narrow_screen(self):
        for template in ("real-estate", "salon"):
            css = open(os.path.join(ENGINE_DIR, "templates", template, "style.css"), encoding="utf-8").read()
            self.assertRegex(css, r"minmax\(min\(100%, \d+px\), 1fr\)", template)


if __name__ == "__main__":
    unittest.main()
