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

## www automático

Todo domínio próprio vinculado (que não seja subdomínio da plataforma) passa a servir também `www.<domínio>`,
sem novo vínculo: o roteamento, o `tls-ask` do Caddy (certificado sob demanda) e o gate do site seguem o vínculo do
domínio raiz, inclusive a verificação TXT. O dono só precisa criar no DNS um `CNAME www` para `EDGE_PUBLIC_HOST`
(ou um `A` para `EDGE_PUBLIC_IP`). `POST /api/domains/<domínio>/www-check` (botão "Verificar www" no painel) responde
`dns_ok`, `wrong_target`, `missing` ou `unavailable`. Um vínculo explícito de `www.<domínio>` tem prioridade.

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

## Subdomínio grátis da plataforma

Cada site pode ter um subdomínio `<rótulo>.ideiasemacao.com.br` (`PLATFORM_BASE_DOMAIN`), sem TXT nem DNS do
cliente: a plataforma controla a zona.

1. `POST /api/domains` com `{"domain": "loja.ideiasemacao.com.br", "site_domain": "<site>"}`. O vínculo nasce
   `verified` (método `platform`) e não conta no limite de domínios próprios do plano.
2. Respostas: `400` (rótulo inválido, reservado ou aninhado), `403` (site de outro usuário), `409` (rótulo em
   uso, ou o site já tem um subdomínio da plataforma).
3. `DELETE /api/domains/<domínio>` libera o rótulo.

Rótulos reservados: `admin`, `usuario`, `www`, `api`, `mail`, `static`, `app`, `painel`, `dashboard`, `ftp`,
`smtp`, `imap`, `pop`, `ns1`, `ns2`, `cdn`, `assets`, `status`, `webmail` e os de `RESERVED_LABELS`
(lista separada por vírgula).

No boot, vínculos antigos sob o domínio da plataforma são migrados: rótulo válido vira subdomínio da
plataforma; rótulo reservado ou inválido fica `failed` (não é servido) e é listado no log
(`host-routing: binding ...`). Renomeie-os antes de ativar `HOST_ROUTING_ENFORCE`.

## Roteamento por host

| Host | Superfície | O que serve |
| --- | --- | --- |
| `ADMIN_HOST` (`admin.<base>`) | admin | painel e API (inclui `/api/admin/*`) |
| `USER_HOST` (`usuario.<base>`) | usuário | painel e API, exceto `/api/admin/*` |
| qualquer outro | site | conteúdo do site, `/forms/*`, `/privacy`, `/abuse/report` |

A raiz (`/`) de `ADMIN_HOST` e de `USER_HOST` abre o painel, com ou sem `HOST_ROUTING_ENFORCE`. Antes isso só
valia com o enforcement ligado, e sem ele a raiz do host do painel respondia `404` sem corpo. Rotas fora da
superfície respondem `404`; toda resposta de erro gerada pelo edge (404, 410, 400, 401) leva `Content-Type` e um
corpo curto e genérico, igual para qualquer rota, que não revela onde a rota existe. Variáveis: `PLATFORM_BASE_DOMAIN`, `ADMIN_HOST`, `USER_HOST`,
`RESERVED_LABELS`, `HOST_ROUTING_ENFORCE` (padrão `false`: despacho por caminho, como antes) e
`LEGACY_PANEL_HOST` (host antigo cujo `/admin*` redireciona `302` ao painel do usuário).

### DNS

```
admin.ideiasemacao.com.br.    A  <IP do edge>
usuario.ideiasemacao.com.br.  A  <IP do edge>
*.ideiasemacao.com.br.        A  <IP do edge>
```

### Rollout e rollback

1. Publicar o DNS e subir com `HOST_ROUTING_ENFORCE=false`; validar os painéis nos novos hosts.
2. Resolver os avisos `host-routing:` do boot (rótulos reservados).
3. Ativar `HOST_ROUTING_ENFORCE=true` (e `LEGACY_PANEL_HOST` durante a transição).
4. Rollback: `HOST_ROUTING_ENFORCE=false` restaura o despacho por caminho.
