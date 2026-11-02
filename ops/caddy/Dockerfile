# Caddy with a DNS-provider module, needed for the wildcard certificate of the platform domain
# (ACME DNS-01). openspec: add-host-based-routing, 5.3.
# Pick the module that matches the DNS provider of PLATFORM_BASE_DOMAIN (build arg DNS_MODULE):
#   github.com/caddy-dns/godaddy (default: GoDaddy, the DNS provider of ideiasemacao.com.br), or another caddy-dns module
# The matching `dns <provider>` line in ops/Caddyfile.compose must use the same provider name.
FROM caddy:2.8.4-builder AS builder
ARG DNS_MODULE=github.com/caddy-dns/godaddy
RUN xcaddy build --with ${DNS_MODULE}

FROM caddy:2.8.4
COPY --from=builder /usr/bin/caddy /usr/bin/caddy
