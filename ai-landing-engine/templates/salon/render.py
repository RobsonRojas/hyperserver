"""Render entry point for the ``salon`` template.

Produces the home page (header, menu, hero, services and contact sections)
fully rendered server-side from the embedded site data. Templates without a
catalog do not generate detail pages.
"""

from site_render import page, esc


def render(domain, data, tdir):
    site = data["site"]
    texts = site.get("texts", {}) or {}
    services = texts.get("services", []) or []

    service_items = "\n".join(f"    <li>{esc(service)}</li>" for service in services)

    body = f"""<section class="hero">
  <h2>{esc(texts.get("hero_title", ""))}</h2>
  <p class="lead">{esc(texts.get("hero_subtitle", ""))}</p>
</section>
<section id="servicos" class="services">
  <h3>{esc(texts.get("services_title", "Serviços"))}</h3>
  <ul class="services-list">
{service_items}
  </ul>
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
            template="salon",
        )
    }
