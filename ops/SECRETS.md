# Secrets: injection and rotation

Secrets never live in the repository. `.env` is git-ignored and `.env.example`
holds placeholders only. The edge host reads configuration from the process
environment; `.env` is a development convenience.

## Required for the edge host

| Variable | Purpose |
| --- | --- |
| `ADMIN_USERNAME` | Super user login, seeded on boot (3–32 chars). |
| `ADMIN_PASSWORD` | Super user password, seeded on boot (at least 8 chars). |
| `DEPLOY_SECRET` | HMAC key for signed deploys. |

If `ADMIN_USERNAME` or `ADMIN_PASSWORD` is missing or too weak, the edge host
logs `super user not seeded` and creates no admin. There is no default password.

## Injection

Production: load the values from a file outside the repository.

- **systemd:** `EnvironmentFile=/etc/superserver/edge.env` (mode `0600`, owned by
  the service user), then restart the edge host service.
- **Docker:** pass them as secrets or `--env-file` from a path outside the repo.

Development: copy `.env.example` to `.env` and fill in local values. Do not
commit `.env`.

## Rotation

1. Generate a new value: `openssl rand -base64 32` (deploy secret) or a
   password manager entry (admin password).
2. Update the environment file on the host.
3. Restart the edge host.
4. For `ADMIN_PASSWORD`, the seed only creates the account when it is missing.
   To change the existing super user's password, use the admin panel's
   password change flow, then update the environment value to match.
5. For `DEPLOY_SECRET`, update the deploy client at the same time. Signatures
   made with the old key are rejected after the restart.

## Checks

- `git ls-files | xargs grep -l "ADMIN_PASSWORD="` must return nothing other
  than `.env.example`.
- `git check-ignore -v .env` must print a match.

## DNS API token (wildcard certificate)

`DNS_API_TOKEN` is read by Caddy only (never by the edge) for the ACME DNS-01 challenge of
`*.PLATFORM_BASE_DOMAIN` (openspec: add-host-based-routing). Scope it to the single DNS zone with
edit-records permission only, keep it outside the repository like the other secrets, and rotate it by
updating the value and restarting the `caddy` service.
