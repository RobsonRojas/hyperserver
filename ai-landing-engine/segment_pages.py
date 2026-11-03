"""Public marketing pages (openspec: add-segment-seo-pages): one page per template segment, practical guides for
business owners, and an opt-in gallery of published sites.

``python3 segment_pages.py build --output DIR`` reads ``{"gallery": [{"domain", "title", "template"}]}`` on stdin
(already filtered by the edge: opted in, published, not suspended) and writes plain HTML files under DIR:

    segmentos/index.html, segmentos/<template>/index.html   guias/index.html, guias/<slug>/index.html
    galeria/index.html                                       sitemap-marketing.xml

Segments come from templates/catalog.json, so a new template gets its page automatically. PLATFORM_URL is the
canonical base and where the call to action points.
"""

from __future__ import annotations

import html
import json
import os
import shutil
import sys
import tempfile

ENGINE_DIR = os.path.dirname(os.path.abspath(__file__))

# Marketing copy per segment; a segment missing here still gets a page built from its catalog description.
SEGMENT_COPY = {
    "real-estate": {
        "headline": "Site para imobiliária com catálogo de imóveis",
        "points": ["Uma página de detalhe para cada imóvel, pronta para ser compartilhada no WhatsApp",
                   "Fotos, preço, quartos e área organizados sem precisar de designer",
                   "Fale com o interessado direto pelo formulário de contato"],
        "example": "Exemplo: apartamento de 2 quartos com fotos, valor, bairro e botão de contato.",
    },
    "salon": {
        "headline": "Site para salão de beleza que atrai clientes",
        "points": ["Lista de serviços e preços sempre atualizada",
                   "Endereço, horários e contato num só lugar para quem busca no Google",
                   "Pronto para divulgar no Instagram e no WhatsApp"],
        "example": "Exemplo: corte, coloração e manicure com preços e botão de agendamento por mensagem.",
    },
    "landing-page": {
        "headline": "Página de apresentação para o seu negócio",
        "points": ["Apresente o que você faz em uma página limpa e rápida",
                   "Destaques, contato e menu prontos para editar",
                   "No ar em minutos, com endereço próprio"],
        "example": "Exemplo: profissional autônomo com apresentação, diferenciais e contato.",
    },
}

GUIDES = [
    {"slug": "google-meu-negocio", "title": "Como aparecer no Google com o Perfil da Empresa (Google Meu Negócio)",
     "intro": "O Perfil da Empresa coloca o seu negócio no mapa e na busca local, de graça.",
     "steps": ["Acesse o Perfil da Empresa do Google e entre com a sua conta.",
               "Cadastre o nome, a categoria e o endereço do negócio.",
               "Adicione o endereço do seu site no campo de site e confirme a propriedade pelo código que o Google envia.",
               "Inclua fotos, horário de funcionamento e telefone.",
               "Peça avaliações aos clientes satisfeitos e responda a todas."]},
    {"slug": "whatsapp-business", "title": "Como usar o WhatsApp Business para vender mais",
     "intro": "No Brasil, o WhatsApp é onde o cliente prefere falar com o negócio.",
     "steps": ["Instale o WhatsApp Business e crie o perfil da empresa com endereço, horário e site.",
               "Monte o catálogo com os principais produtos ou serviços.",
               "Configure mensagem de saudação e de ausência.",
               "Coloque o link do WhatsApp no seu site e nas redes sociais.",
               "Use etiquetas para organizar clientes novos, em negociação e atendidos."]},
    {"slug": "instagram-para-pequenos-negocios", "title": "Como usar o Instagram para divulgar o seu negócio",
     "intro": "Um perfil bem montado leva o cliente do Instagram direto para o seu site.",
     "steps": ["Troque para conta profissional e escolha a categoria do negócio.",
               "Escreva uma bio clara e coloque o endereço do seu site no link da bio.",
               "Publique fotos reais do que você vende, com regularidade.",
               "Use os stories para mostrar bastidores e promoções.",
               "Responda mensagens e comentários no mesmo dia."]},
]

CSS = ("body{font:16px/1.6 system-ui,sans-serif;margin:0;color:#222}main{max-width:760px;margin:0 auto;padding:24px 16px}"
       "a{color:#2563eb}.cta{display:inline-block;background:#2563eb;color:#fff;padding:10px 18px;border-radius:6px;"
       "text-decoration:none;margin:16px 0}nav a{margin-right:12px}li{margin:6px 0}footer{padding:16px;text-align:center;color:#666}")


def platform_url() -> str:
    base = (os.environ.get("PLATFORM_URL") or "https://ideiasemacao.com.br").strip().rstrip("/")
    return base if base.startswith(("http://", "https://")) else "https://ideiasemacao.com.br"


def _e(text: str) -> str:
    return html.escape(str(text), quote=True)


def page(rel: str, title: str, description: str, body: str) -> str:
    base = platform_url()
    url = f"{base}/{rel}".rstrip("/") + ("/" if rel else "")
    ld = json.dumps({"@context": "https://schema.org", "@type": "WebPage", "name": title, "url": url,
                     "description": description}, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return (f'<!DOCTYPE html>\n<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{_e(title)}</title><meta name=\"description\" content=\"{_e(description)}\">"
            f'<link rel="canonical" href="{_e(url)}"><meta property="og:type" content="website">'
            f'<meta property="og:title" content="{_e(title)}"><meta property="og:description" content="{_e(description)}">'
            f'<meta property="og:url" content="{_e(url)}"><meta name="twitter:card" content="summary">'
            f'<script type="application/ld+json">{ld}</script><style>{CSS}</style></head><body>'
            f'<main><nav><a href="/segmentos/">Segmentos</a><a href="/guias/">Guias</a><a href="/galeria/">Galeria</a></nav>'
            f"{body}</main><footer>SuperServer — sites para pequenos negócios</footer></body></html>\n")


def cta(label: str = "Criar meu site grátis") -> str:
    return f'<a class="cta" href="{_e(platform_url())}/admin/#/register">{_e(label)}</a>'


def load_catalog() -> list[dict]:
    with open(os.path.join(ENGINE_DIR, "templates", "catalog.json"), encoding="utf-8") as fh:
        return json.load(fh).get("templates", [])


def build_pages(gallery: list[dict]) -> dict[str, str]:
    pages: dict[str, str] = {}
    segments = load_catalog()
    items = "".join(f'<li><a href="/segmentos/{_e(s["name"])}/">{_e(s["title"])}</a> — {_e(s.get("description", ""))}</li>' for s in segments)
    pages["segmentos/index.html"] = page("segmentos", "Sites por segmento de negócio",
                                         "Escolha o modelo de site ideal para o seu tipo de negócio.",
                                         f"<h1>Sites por segmento</h1><ul>{items}</ul>{cta()}")
    guide_links = "".join(f'<li><a href="/guias/{_e(g["slug"])}/">{_e(g["title"])}</a></li>' for g in GUIDES)
    for seg in segments:
        copy = SEGMENT_COPY.get(seg["name"], {"headline": seg["title"], "points": [seg.get("description", "")], "example": ""})
        points = "".join(f"<li>{_e(p)}</li>" for p in copy["points"])
        body = (f'<h1>{_e(copy["headline"])}</h1><p>{_e(seg.get("description", ""))}</p><ul>{points}</ul>'
                f'<p>{_e(copy["example"])}</p>{cta()}<h2>Guias para o seu negócio</h2><ul>{guide_links}</ul>')
        pages[f"segmentos/{seg['name']}/index.html"] = page(f"segmentos/{seg['name']}", copy["headline"],
                                                           seg.get("description", copy["headline"]), body)
    pages["guias/index.html"] = page("guias", "Guias para donos de pequenos negócios",
                                     "Passo a passo para divulgar o seu negócio no Google, WhatsApp e Instagram.",
                                     f"<h1>Guias para o seu negócio</h1><ul>{guide_links}</ul>{cta()}")
    for g in GUIDES:
        steps = "".join(f"<li>{_e(s)}</li>" for s in g["steps"])
        pages[f"guias/{g['slug']}/index.html"] = page(f"guias/{g['slug']}", g["title"], g["intro"],
                                                      f'<h1>{_e(g["title"])}</h1><p>{_e(g["intro"])}</p><ol>{steps}</ol>'
                                                      f'<p>Com um site próprio fica mais fácil ser encontrado.</p>{cta()}')
    if gallery:
        cards = "".join(f'<li><a href="{_e(platform_url())}/site/{_e(s["domain"])}/index.html" rel="noopener">{_e(s.get("title") or s["domain"])}</a>'
                        f' <small style="font-size:.875rem">({_e(s.get("template", ""))})</small></li>' for s in gallery)
    else:
        cards = "<li>Em breve, sites de clientes que autorizaram a divulgação.</li>"
    pages["galeria/index.html"] = page("galeria", "Galeria de sites publicados",
                                       "Sites reais publicados na plataforma por donos de negócios que autorizaram a divulgação.",
                                       f"<h1>Galeria de sites</h1><ul>{cards}</ul>{cta()}")
    base = platform_url()
    urls = "\n".join(f"  <url><loc>{html.escape(base + '/' + rel[:-len('index.html')])}</loc></url>" for rel in sorted(pages))
    pages["sitemap-marketing.xml"] = ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                                      f"{urls}\n</urlset>\n")
    return pages


def build(output: str, gallery: list[dict]) -> list[str]:
    """Writes every page into OUTPUT, replacing the previous build atomically (a staging directory, then a rename)."""
    pages = build_pages(gallery)
    parent = os.path.dirname(os.path.abspath(output))
    os.makedirs(parent, exist_ok=True)
    staging = tempfile.mkdtemp(prefix=".marketing-", dir=parent)
    try:
        for rel, content in pages.items():
            path = os.path.join(staging, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(content)
        old = output + ".old"
        if os.path.isdir(output):
            shutil.rmtree(old, ignore_errors=True)
            os.rename(output, old)
        os.rename(staging, output)
        shutil.rmtree(old, ignore_errors=True)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return sorted(pages)


def main(argv: list[str]) -> int:
    if len(argv) < 4 or argv[1] != "build" or argv[2] != "--output":
        print("usage: segment_pages.py build --output DIR  (JSON on stdin)", file=sys.stderr)
        return 2
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        gallery = [s for s in payload.get("gallery", []) if isinstance(s, dict) and s.get("domain")]
        written = build(argv[3], gallery)
    except Exception as exc:
        print(json.dumps({"error": str(exc)[:200]}))
        return 1
    print(json.dumps({"pages": len(written)}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
