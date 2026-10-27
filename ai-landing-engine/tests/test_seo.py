"""Tests for seo.py and its use in site_render (openspec: add-growth-features, 3.1-3.4 and 3.6)."""

import copy
import json
import os
import re
import sys
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

ENGINE = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ENGINE)
import seo  # noqa: E402
import site_render  # noqa: E402

NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"


def render(data, domain="imob.example", name="real-estate"):
    return site_render.render_site(name, domain, data)


def sitemap_locs(pages):
    return [loc.text for loc in ET.fromstring(pages["sitemap.xml"]).iter(NS + "loc")]


def page_key_for(url, domain="imob.example"):
    path = url.split(domain, 1)[1].lstrip("/")
    return "index.html" if path == "" else path


class SitemapTests(unittest.TestCase):
    def test_sitemap_lists_home_and_every_item_page(self):
        data = site_render.load_default_data("real-estate")
        pages = render(data)
        locs = sitemap_locs(pages)
        self.assertIn("https://imob.example/", locs)
        for item in data["items"]:
            self.assertIn(f"https://imob.example/imovel/{item['id']}", locs)

    def test_every_sitemap_entry_points_to_a_rendered_page(self):
        pages = render(site_render.load_default_data("real-estate"))
        for url in sitemap_locs(pages):
            self.assertIn(page_key_for(url), pages, url)

    def test_removed_item_leaves_the_sitemap_after_rerender(self):
        data = site_render.load_default_data("real-estate")
        removed = data["items"][0]["id"]
        smaller = copy.deepcopy(data)
        smaller["items"] = smaller["items"][1:]
        locs = sitemap_locs(render(smaller))
        self.assertNotIn(f"https://imob.example/imovel/{removed}", locs)

    def test_sitemap_is_valid_xml_with_the_sitemap_namespace(self):
        root = ET.fromstring(render(site_render.load_default_data("salon"))["sitemap.xml"])
        self.assertEqual(root.tag, NS + "urlset")


class RobotsTests(unittest.TestCase):
    def test_robots_allows_public_disallows_admin_and_points_to_sitemap(self):
        robots = render(site_render.load_default_data("salon"))["robots.txt"]
        self.assertIn("Allow: /", robots)
        self.assertIn("Disallow: /admin", robots)
        self.assertIn("Sitemap: https://imob.example/sitemap.xml", robots)

    def test_owner_robots_text_is_kept_as_written(self):
        data = site_render.load_default_data("salon")
        custom = "User-agent: *\nDisallow: /privado/\n"
        data["site"]["seo"] = {"robots": custom}
        self.assertEqual(render(data)["robots.txt"], custom)


class MetadataTests(unittest.TestCase):
    def test_every_html_page_has_canonical_description_and_social_tags(self):
        pages = render(site_render.load_default_data("real-estate"))
        for key, content in pages.items():
            if not content.lstrip().lower().startswith("<!doctype html"):
                continue
            self.assertRegex(content, r'<link rel="canonical" href="https://imob\.example/[^"]*">', key)
            self.assertIn('<meta name="description"', content, key)
            self.assertIn('property="og:title"', content, key)
            self.assertIn('name="twitter:card"', content, key)

    def test_json_ld_is_parseable_on_every_page(self):
        pages = render(site_render.load_default_data("salon"))
        for key, content in pages.items():
            for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', content, re.S):
                parsed = json.loads(block)
                self.assertEqual(parsed["@type"], "WebPage", key)

    def test_social_image_comes_from_an_item_image_when_present(self):
        data = site_render.load_default_data("real-estate")
        data["items"][0]["image"] = "https://cdn.example/ap-001.jpg"
        pages = render(data)
        self.assertIn('property="og:image" content="https://cdn.example/ap-001.jpg"', pages["imovel/ap-001"])

    def test_text_is_escaped_in_meta_values(self):
        data = site_render.load_default_data("salon")
        data["site"]["texts"]["hero_subtitle"] = 'Corte "rápido" & <bem>'
        page = render(data)["index.html"]
        self.assertIn("Corte &quot;rápido&quot; &amp; &lt;bem&gt;", page)
        ld = re.search(r'<script type="application/ld\+json">(.*?)</script>', page, re.S).group(1)
        self.assertNotIn("<bem>", ld)
        self.assertNotIn("&", ld.replace("\\u0026", ""))


class CanonicalBaseTests(unittest.TestCase):
    def test_default_base_is_the_platform_address(self):
        self.assertEqual(seo.canonical_base("abc.example", {"site": {}}), "https://abc.example")

    def test_verified_custom_domain_becomes_the_base(self):
        data = {"site": {"seo": {"canonical": "https://www.cliente.com.br/"}}}
        self.assertEqual(seo.canonical_base("abc.example", data), "https://www.cliente.com.br")

    def test_unsafe_canonical_is_ignored(self):
        for bad in ["javascript:alert(1)", "ftp://x.example", "https://x.example/?q=1", "https://"]:
            data = {"site": {"seo": {"canonical": bad}}}
            self.assertEqual(seo.canonical_base("abc.example", data), "https://abc.example", bad)


class VerificationTests(unittest.TestCase):
    def test_valid_token_is_served_on_the_home_page(self):
        data = site_render.load_default_data("salon")
        data["site"]["seo"] = {"verification": "abcDEF123_-.token"}
        home = render(data)["index.html"]
        self.assertIn('<meta name="google-site-verification" content="abcDEF123_-.token">', home)

    def test_malformed_token_is_not_served(self):
        data = site_render.load_default_data("salon")
        data["site"]["seo"] = {"verification": '"><script>x</script>'}
        self.assertNotIn("google-site-verification", render(data)["index.html"])


class NonHtmlTests(unittest.TestCase):
    def test_assets_are_passed_through_unchanged(self):
        pages = render(site_render.load_default_data("salon"))
        self.assertNotIn("canonical", pages["style.css"])
        self.assertNotIn("canonical", pages["app.js"])


if __name__ == "__main__":
    unittest.main()


class SeoSettingsTests(unittest.TestCase):
    def test_settings_are_validated(self):
        self.assertEqual(seo.normalize_settings({"verification": "abcdefgh12"})["verification"], "abcdefgh12")
        for bad in [{"verification": "x"}, {"canonical": "ftp://a.example"}, {"canonical": "https://a.example/?q=1"},
                    {"robots": "<script>"}, {"robots": "x" * 5000}]:
            with self.assertRaises(ValueError, msg=str(bad)):
                seo.normalize_settings(bad)

    def test_flag_off_skips_seo_artifacts(self):
        data = site_render.load_default_data("salon")
        with mock.patch.dict(os.environ, {"SEO_GENERATION_ENABLED": "false"}):
            pages = render(data)
        self.assertNotIn("sitemap.xml", pages)
        self.assertNotIn("canonical", pages["index.html"])
