"""Render entry point for the ``real-estate`` template.

Produces the catalog page (header, menu and a listing of properties) plus one
dedicated detail page per property at ``/imovel/<id>``. Every page is rendered
server-side; the catalog page embeds all items and each detail page embeds only
its own item, so a change to one item only rewrites the pages that show it.
"""

from site_render import page, esc, attr


def _card(item):
    return f"""<article class="card">
  <a class="card-link" href="/imovel/{attr(item["id"])}">
    <img class="card-image" src="{attr(item.get("image", ""))}" alt="{attr(item.get("title", ""))}">
    <h3 class="card-title">{esc(item.get("title", ""))}</h3>
    <p class="card-price">{esc(item.get("price", ""))}</p>
    <p class="card-address">{esc(item.get("address", ""))}</p>
  </a>
</article>"""


def _detail(item):
    return f"""<article class="detail">
  <h2 class="detail-title">{esc(item.get("title", ""))}</h2>
  <img class="detail-image" src="{attr(item.get("image", ""))}" alt="{attr(item.get("title", ""))}">
  <p class="detail-price">{esc(item.get("price", ""))}</p>
  <p class="detail-address">{esc(item.get("address", ""))}</p>
  <p class="detail-description">{esc(item.get("description", ""))}</p>
</article>"""


def render(domain, data, tdir):
    site = data["site"]
    items = data.get("items", []) or []
    texts = site.get("texts", {}) or {}

    cards = "\n".join(_card(item) for item in items)
    catalog_body = f"""<section class="hero">
  <h2>{esc(texts.get("hero_title", ""))}</h2>
  <p class="lead">{esc(texts.get("hero_subtitle", ""))}</p>
</section>
<section id="catalogo" class="catalog">
  <h3>{esc(texts.get("catalog_title", "Imóveis disponíveis"))}</h3>
  <div class="grid">
{cards}
  </div>
</section>
<section id="contato" class="contact">
  <h3>{esc(texts.get("contact_title", "Contato"))}</h3>
  <p>{esc(texts.get("contact_text", ""))}</p>
</section>
"""

    pages = {
        "index.html": page(
            domain,
            site,
            site.get("title", domain),
            catalog_body,
            template="real-estate",
            items=items,
        )
    }

    for item in items:
        body = (
            f'<a class="back" href="/index.html">&larr; Voltar ao catálogo</a>\n' + _detail(item)
        )
        pages[f"imovel/{item['id']}"] = page(
            domain,
            site,
            item.get("title", domain),
            body,
            template="real-estate",
            items=[item],
        )

    return pages
