## Context

`handle_site_tracking`, `handle_site_share` and `handle_seo_pages` call `site_render.py` for reads; the panel makes about eight requests when a site opens.

## Goals / Non-Goals

**Goals:**
- Reads are cheap.
- Single source of truth stays the site data.

**Non-Goals:**
- Moving rendering out of the engine.

## Decisions

### D1 — Read-through cache table
A `site_settings_cache(site_domain, data_mtime, json)` table filled on a miss. It is valid only while the mtime of the site's index page (where the data lives) is unchanged, so every publication invalidates it by construction, with no write-through and no invalidation hooks scattered over the handlers.

### D2 — Page list from data
The page list depends on the template, so the summary still renders once, on the first read after a change, and is cached. Reading it from the data alone would duplicate each template's routing.

## Risks / Trade-offs

- [Cache and site data diverge after a manual edit] → rebuild on `rerender` and expose a refresh in the admin.

## Migration Plan

Additive table; panel switches to the combined endpoint, old routes stay for compatibility.
