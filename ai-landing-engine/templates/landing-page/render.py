"""Render entry point for the ``landing-page`` template.

Produces the home page (header, menu, hero and contact sections) fully
rendered server-side from the embedded site data.
"""

from site_render import page, esc


def render(domain, data, tdir):
    site = data["site"]
    texts = site.get("texts", {}) or {}

    body = f"""<section class="hero">
  <h2>{esc(texts.get("hero_title", ""))}</h2>
  <p class="lead">{esc(texts.get("hero_subtitle", ""))}</p>
  <a class="cta" href="#contato">{esc(texts.get("cta", "Fale conosco"))}</a>
</section>
<section id="contato" class="contact">
  <h3>{esc(texts.get("contact_title", "Contato"))}</h3>
  <p>{esc(texts.get("contact_text", ""))}</p>
</section>
"""

    return {
        "index.html": page(
            domain,
            site,
            site.get("title", domain),
            body,
            template="landing-page",
        )
    }
