# Custom domains: ownership verification

A custom domain is served only after its owner proves control of it. The owner
publishes a DNS TXT record, and the edge host checks that record before it
routes the domain to the site.

## Owner flow

1. Bind the domain to one of your sites (`POST /api/domains`). The domain starts
   `pending` and is not served.
2. The response includes the record to publish:
   - name: `_superserver.<domain>`
   - type: `TXT`
   - value: a random token, unique to that domain
3. Publish the record at your DNS provider.
4. Ask for a check (`POST /api/domains/<domain>/verify`). The answer is `202`,
   with `result` set to `published`, `missing` or `unavailable`.

A domain that was verified and later loses its record is re-checked
automatically and becomes `failed`. It stops being served until it is verified
again.

## Operator flow

- **Administrative override:** `POST /api/admin/domains/<domain>/verify` or
  `.../revoke`, with a required `reason`. Every override is written to the
  `domain_audit` table.
- **Legacy bindings:** domains that existed before verification keep being
  served for `DOMAIN_VERIFICATION_GRACE_DAYS` (default 7) after the deploy that
  introduced it. The deadline is set on the first boot after that deploy.

## Rollout and rollback

| Step | Setting | Effect |
| --- | --- | --- |
| Deploy | `DOMAIN_VERIFICATION_ENFORCE=false` | New bindings need the TXT record. Legacy bindings keep being served. |
| Grace ends | `DOMAIN_VERIFICATION_ENFORCE=true` | Legacy bindings that are still unverified stop being served. |
| Rollback | `DOMAIN_VERIFICATION_ENFORCE=false` | Legacy bindings are served again. New bindings still need the record. |

The check uses `DOMAIN_VERIFY_NAMESERVER` only in tests. In production it uses the
system resolver. The timeout is short and each lookup makes at most two attempts.
