## Context

`handle_report_unsubscribe` writes `site_report_optout` on GET. The mailer takes only --to, --subject and --body.

## Goals / Non-Goals

**Goals:**
- No accidental opt-outs.

**Non-Goals:**
- A preference centre for all sites at once.

## Decisions

### D1 — GET shows, POST acts
Same signed token, two verbs. The POST also serves RFC 8058 one-click.

### D2 — Extra headers through the mailer
Add optional `--header` pairs to mailer.py, limited to List-Unsubscribe and List-Unsubscribe-Post.

## Risks / Trade-offs

- [Old e-mails link to GET] → the old URL keeps working as the confirmation page.

## Migration Plan

No data change. Rollback: revert.
