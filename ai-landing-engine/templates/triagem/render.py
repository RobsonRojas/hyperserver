"""Render entry point for the ``triagem`` template (openspec: add-two-screen-intake-template, group 4).

Three static pages: a home with two buttons and one page per button. Each button leads to the page of a CRM form; the
CRM injects its published forms into the page named by ``form.page`` (crm_forms.inject), so the binding between a
button and its form is that page. A button whose screen has no published form (CRM off, form unpublished or removed) is
rendered as an unavailable choice instead of a link to an empty screen.
"""

from site_render import page, esc, attr

MAX_SCREENS = 2


def screens_of(site: dict) -> list[dict]:
    out = []
    for raw in (site.get("screens") or [])[:MAX_SCREENS]:
        if isinstance(raw, dict) and raw.get("page"):
            out.append(raw)
    return out


def published_pages(site: dict) -> set[str]:
    """Pages that hold at least one published form while the CRM is on."""
    crm = site.get("crm") or {}
    if not crm.get("enabled"):
        return set()
    return {f.get("page") or "index.html" for f in crm.get("forms", []) if f.get("published")}


def render(domain, data, tdir):
    site = data["site"]
    texts = site.get("texts", {}) or {}
    screens = screens_of(site)
    live = published_pages(site)

    buttons = []
    for screen in screens:
        label = esc(screen.get("button", screen.get("title", "")))
        if screen["page"] in live:
            buttons.append(f'<a class="intake-button" href="/{attr(screen["page"])}" data-intake-screen="{attr(screen.get("id", ""))}">{label}</a>')
        else:
            buttons.append(f'<span class="intake-button intake-button--off" role="link" aria-disabled="true">{label}'
                           f'<small>Indisponível no momento</small></span>')
    home = f"""<section class="hero">
  <h2>{esc(texts.get("hero_title", ""))}</h2>
  <p class="lead">{esc(texts.get("hero_subtitle", ""))}</p>
</section>
<section class="intake-choices" aria-label="Opções">
{chr(10).join(buttons)}
</section>
"""
    pages = {"index.html": page(domain, site, site.get("title", domain), home, template="triagem")}

    back = esc(texts.get("back_label", "Voltar"))
    for screen in screens:
        body = f"""<p class="intake-back"><a href="/index.html" data-intake-back>&larr; {back}</a></p>
<section class="intake-screen" data-intake-page="{attr(screen["page"])}">
  <h2>{esc(screen.get("title", ""))}</h2>
  <p class="lead">{esc(screen.get("intro", ""))}</p>
</section>
"""
        pages[screen["page"]] = page(domain, site, f'{screen.get("title", "")} - {site.get("title", domain)}', body, template="triagem")
    return pages
