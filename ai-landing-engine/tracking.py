"""Google Tag Manager and Meta Pixel for generated sites (openspec: add-tracking-integrations-and-seo).

The owner enters only identifiers (``site.tracking = {"gtm": "GTM-XXXXXXX", "pixel": "1234567890"}``). The engine writes
a small static loader (``tracking.js``) and a consent notice into every page. Nothing from the owner is copied into the
HTML except the validated identifiers, passed as data attributes. The loader contacts the providers only after the
visitor accepts; the choice is kept in the visitor's browser. TRACKING_ENABLED=false removes everything.
"""

from __future__ import annotations

import html
import re

from lead_form import flag_enabled
from seo import _is_html

GTM_RE = re.compile(r"^GTM-[A-Z0-9]{6,10}$")
PIXEL_RE = re.compile(r"^[0-9]{8,20}$")
MARKER = "data-site-consent"
LOADER = "tracking.js"

LOADER_JS = r"""// Loader for Google Tag Manager and the Meta Pixel. Runs only after the visitor accepts.
(function () {
  var me = document.currentScript;
  if (!me) return;
  var gtm = me.getAttribute('data-gtm') || '', px = me.getAttribute('data-pixel') || '', KEY = 'ss_consent';
  function read() { try { return window.localStorage.getItem(KEY); } catch (e) { return null; } }
  function save(v) { try { window.localStorage.setItem(KEY, v); } catch (e) {} }
  var started = false;
  function loadGtm() {
    window.dataLayer = window.dataLayer || [];
    (function (w, d, s, l, i) {
      w[l] = w[l] || []; w[l].push({ 'gtm.start': new Date().getTime(), event: 'gtm.js' });
      var f = d.getElementsByTagName(s)[0], j = d.createElement(s);
      j.async = true; j.src = 'https://www.googletagmanager.com/gtm.js?id=' + i; f.parentNode.insertBefore(j, f);
    })(window, document, 'script', 'dataLayer', gtm);
  }
  function loadPixel() {
    (function (f, b, e, v, n, t, s) {
      if (f.fbq) return;
      n = f.fbq = function () { n.callMethod ? n.callMethod.apply(n, arguments) : n.queue.push(arguments); };
      if (!f._fbq) f._fbq = n; n.push = n; n.loaded = true; n.version = '2.0'; n.queue = [];
      t = b.createElement(e); t.async = true; t.src = v; s = b.getElementsByTagName(e)[0]; s.parentNode.insertBefore(t, s);
    })(window, document, 'script', 'https://connect.facebook.net/en_US/fbevents.js');
    window.fbq('init', px);
    window.fbq('track', 'PageView');
  }
  // With tracking on, the contact form is sent in the page so the lead event fires only when it was received.
  function hookForm() {
    var form = document.querySelector('.lead-form form');
    if (!form || form.getAttribute('data-ss-hooked')) return;
    form.setAttribute('data-ss-hooked', '1');
    form.addEventListener('submit', function (ev) {
      if (!window.fetch || !window.URLSearchParams || !window.FormData) return;
      if (form.checkValidity && !form.checkValidity()) return;
      ev.preventDefault();
      var button = form.querySelector('button[type=submit]'); if (button) button.disabled = true;
      fetch(form.action, { method: 'POST', body: new URLSearchParams(new FormData(form)) }).then(function (res) {
        var note = document.createElement('p'); note.setAttribute('role', 'status');
        if (res.status === 202) {
          if (gtm) { window.dataLayer = window.dataLayer || []; window.dataLayer.push({ event: 'generate_lead' }); }
          if (px && window.fbq) window.fbq('track', 'Lead');
          note.textContent = 'Mensagem enviada. Obrigado pelo contato!';
          form.replaceWith(note);
        } else {
          if (button) button.disabled = false;
          note.textContent = 'Não foi possível enviar agora. Confira os campos e tente de novo.';
          form.appendChild(note);
        }
      }).catch(function () { if (button) button.disabled = false; });
    });
  }
  function start() {
    if (started) return; started = true;
    if (gtm) loadGtm();
    if (px) loadPixel();
    hookForm();
  }
  var box = document.querySelector('[' + 'data-site-consent' + ']');
  function hide() { if (box) box.hidden = true; }
  var choice = read();
  if (choice === 'granted') { hide(); start(); }
  else if (choice === 'denied') { hide(); }
  else if (box) {
    box.hidden = false;
    box.addEventListener('click', function (ev) {
      var t = ev.target && ev.target.getAttribute && ev.target.getAttribute('data-choice');
      if (t === 'accept') { save('granted'); hide(); start(); }
      else if (t === 'decline') { save('denied'); hide(); }
    });
  }
})();
"""


def normalize(settings: dict) -> dict:
    """Validates the identifiers. Raises ValueError with the reasons."""
    errors: list[str] = []
    gtm = str(settings.get("gtm", "") or "").strip().upper()
    pixel = str(settings.get("pixel", "") or "").strip()
    if gtm and not GTM_RE.fullmatch(gtm):
        errors.append("gtm: use the container ID, like GTM-ABC1234")
    if pixel and not PIXEL_RE.fullmatch(pixel):
        errors.append("pixel: use the numeric Pixel ID (8 to 20 digits)")
    if errors:
        raise ValueError("; ".join(errors))
    return {"gtm": gtm, "pixel": pixel}


def _notice() -> str:
    return (f'<div {MARKER} role="dialog" aria-label="Aviso de cookies" hidden '
            'style="position:fixed;left:0;right:0;bottom:0;z-index:9999;background:#111;color:#fff;padding:12px 16px;'
            'font:14px/1.4 system-ui,sans-serif;display:flex;flex-wrap:wrap;gap:12px;align-items:center;justify-content:center">'
            '<span>Usamos cookies e ferramentas de medição para entender o uso do site. Você aceita?</span>'
            '<button type="button" data-choice="accept" style="padding:6px 14px;border:0;border-radius:4px;background:#fff;color:#111;cursor:pointer">Aceitar</button>'
            '<button type="button" data-choice="decline" style="padding:6px 14px;border:1px solid #fff;border-radius:4px;background:transparent;color:#fff;cursor:pointer">Recusar</button>'
            '</div>\n')


def apply(domain: str, data: dict, pages: dict[str, str]) -> dict[str, str]:
    """Adds the consent notice and loader to every HTML page when the owner set an identifier."""
    settings = ((data.get("site", {}) or {}).get("tracking", {}) or {})
    gtm, pixel = str(settings.get("gtm", "") or ""), str(settings.get("pixel", "") or "")
    if not flag_enabled("TRACKING_ENABLED") or not ((gtm and GTM_RE.fullmatch(gtm)) or (pixel and PIXEL_RE.fullmatch(pixel))):
        return pages
    if not (GTM_RE.fullmatch(gtm) if gtm else True) or not (PIXEL_RE.fullmatch(pixel) if pixel else True):
        return pages  # stored data that does not validate is never rendered
    out: dict[str, str] = {}
    for rel, content in pages.items():
        if not _is_html(content) or MARKER in content:
            out[rel] = content
            continue
        prefix = "../" * rel.strip("/").count("/")
        attrs = (f' data-gtm="{html.escape(gtm, quote=True)}"' if gtm else "") + (f' data-pixel="{html.escape(pixel, quote=True)}"' if pixel else "")
        piece = _notice() + f'<script src="{prefix}{LOADER}"{attrs} defer></script>\n'
        out[rel] = content.replace("</body>", piece + "</body>", 1) if "</body>" in content else content + piece
    out[LOADER] = LOADER_JS
    return out
