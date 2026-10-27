# Design: harden-edge-security-p0

## Context

O edge host é C++23, prefork (master + 4 workers), com parser HTTP próprio em `main.cpp`, roteamento em `routes.h` (~835 linhas), rate limit em `api.h`, HMAC em `deploy.h`, hashing em `auth.h`/`api.h` (`rounds=5000`) e tokens de reset em `models.h`/`routes.h` (plaintext + `stderr`). Não há biblioteca de DNS no processo, nem headers de segurança centrais. A motivação está em `proposal.md`; a base operacional (CI/TLS/logs) já foi entregue em `add-ops-foundation`, e esta mudança fecha os riscos de segurança S2–S10 da análise.

## Goals / Non-Goals

**Goals:**
- Impedir sequestro de domínio por quem não controla o DNS.
- Elevar o custo de quebra de senha e remover tokens de reset sensíveis do disco e dos logs.
- Tornar o parser compatível com clientes reais e imune a entradas malformadas.
- Fechar a janela de replay futura e eliminar interpolação de shell.
- Aplicar headers de segurança de forma uniforme e auditável.

**Non-Goals:**
- Argon2id obrigatório nesta fase (a interface permite trocar sem migração de dados).
- TLS nativo no C++ (já resolvido por terminador, ver `tls-termination`).
- WAF, bot detection ou CAPTCHA (pertencem a `lead-capture`).
- Rotação automática de credenciais por cofre (Vault/KMS); o runbook cobre a rotação manual.

## Decisions

### D1 — Verificação de domínio por TXT com `res_query` (glibc)
Token de 32 bytes CSPRNG em hex, publicado em `_superserver.<domínio>`. Estados `pending|verified|failed`, com `verified_at`, `last_checked_at`, `method` (`dns_txt|admin`) e `token`. Verificação sob demanda (botão "verificar agora") e periódica no master (a cada 6h, com jitter), fora do request path. Consulta via `res_query`/`ns_initparse` (libresolv, já disponível no glibc), com timeout curto e no máximo 2 tentativas.
- *Alternativas:* (a) HTTP-01 — exige que o domínio já aponte para a plataforma, criando dependência circular e exigindo tráfego antes da verificação; (b) CNAME para nome controlado pela plataforma — funciona, mas é mais frágil com proxies/CDNs do cliente; (c) whois — sem garantia e com rate limit.
- Roteamento consulta `status`; `pending`/`failed` respondem `404` neutro (não revela que existe site). Domínios legados recebem carência configurável (`DOMAIN_VERIFICATION_GRACE_DAYS`, default 7) antes de serem bloqueados; `DOMAIN_VERIFICATION_ENFORCE=false` serve como rollback operacional.
- Override administrativo grava `method=admin`, ator e motivo em tabela de auditoria.

### D2 — Hash de senha versionado com re-hash no login
Abstrair em `password_hash.h`: `hash(password)` produz `$6$rounds=<n>$<salt>$<hash>` (SHA-512-crypt, `n=20000`, acima do mínimo da análise) e `verify_and_needs_rehash`. No login bem-sucedido, se o parâmetro prefixado for inferior ao atual, regrava o hash. `crypt(3)` não é memory-hard, mas é iterado e não adiciona dependência; o prefixo permite migrar para Argon2id depois sem tocar no banco.
- *Alternativas:* (a) Argon2id via libargon2 — melhor, porém nova dependência de build e cross-compile; fica como evolução com o mesmo formato versionado; (b) bcrypt — exige troca de biblioteca e tem limite de 72 bytes; (c) PBKDF2 — mais lento em C++ sem biblioteca dedicada.
- Configurável por `PASSWORD_HASH_ROUNDS` (mínimo imposto em código, não apenas por env).

### D3 — Token de reset: hash em repouso, TTL curto, uso único
Gerar 32 bytes aleatórios (base64url) e persistir apenas `sha256(token)` em hex, com `expires_at = now + 15 min`, `used_at` e `user_id`. Ao emitir novo token, invalidar os anteriores do usuário. Comparação em tempo constante. Remover o `fprintf(stderr, ...)` do caminho de produção; o modo dev (já especificado em `add-ops-foundation`) continua devolvendo o token na resposta para testes locais.
- *Por que SHA-256 e não HMAC:* o token tem 256 bits de entropia; não há ataque de dicionário possível, e SHA-256 evita acoplar a rotação de um segredo do servidor.

### D4 — Headers de segurança em um único ponto do writer
Helper `apply_security_headers(...)` chamado por todos os caminhos de resposta (HTML, API, 404, 413/408). Valores iniciais:
- `X-Content-Type-Options: nosniff`
- `X-Frame-Options: SAMEORIGIN` + CSP `frame-ancestors 'self'` (o dashboard embute `/site/` em iframe same-origin)
- `Referrer-Policy: strict-origin-when-cross-origin`
- `Permissions-Policy: camera=(), microphone=(), geolocation=()`
- CSP: `default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'self'; form-action 'self'`
- `Strict-Transport-Security: max-age=15552000` somente quando a requisição chega por HTTPS (`X-Forwarded-Proto: https` confiável ou `TLS_TERMINATED=true`), sem `preload`.
- *Trade-off:* o painel usa scripts inline; apertar o CSP exige nonce/hash e fica para depois. CSP em `Report-Only` por uma janela de rollout antes de enforce.

### D5 — Parser: normalização na entrada, rejeição cedo
Converter nomes de header para minúsculas ao parsear; aceitar `\r\n` e `\n`; remover OWS; rejeitar caracteres de controle; combinar headers repetidos com vírgula, exceto `Host` (primeiro vence, e `Host` conflitante é rejeitado com 400); request line com método/target/versão explícitos e limites de tamanho já existentes. Extrair o parser para um módulo puro (ver `engineering-quality`) para testar sem socket.

### D6 — Deploy: rejeitar timestamp futuro
Além da janela de passado (300 s), rejeitar `ts > now + DEPLOY_MAX_FUTURE_SKEW` (default 60 s), comparando em inteiro de 64 bits. A verificação HMAC continua em tempo constante e cobre `ts.body`.

### D7 — Execução sem shell
Trocar `popen("python3 ...")` por `posix_spawn`/`fork+execv` com argv montado em `std::vector<char*>`; domínio passa por whitelist `[a-z0-9.-]` antes de virar argumento; `execv` de caminho absoluto configurado (`ENGINE_PYTHON`, `ENGINE_SCRIPT`); `stdout`/`stderr` capturados com limite e timeout, sem repassar a linha de comando ao cliente. Aplicar também ao mailer (mesmo padrão).

### D8 — Segredos fora do repositório, sem default
Remover `.env` do working tree (entra no `.gitignore`), manter apenas `.env.example` com placeholders. Seeding exige `ADMIN_EMAIL` e `ADMIN_PASSWORD` com comprimento mínimo; ausência → log de erro claro e nenhum admin criado. `ops/SECRETS.md` documenta injeção (systemd `EnvironmentFile` fora do repo ou `docker secret`) e rotação. O scanner de segredos no CI entra em `productionize-runtime-p1` (`engineering-quality`).

## Risks / Trade-offs

- [Consulta DNS bloqueia worker] → verificação periódica e sob demanda rodam no master/fora do request path, com timeout curto e limite de tentativas; a rota de verificação responde `202` e o painel consulta o estado.
- [Bloqueio em massa de domínios legados] → carência de 7 dias + flag de enforce + override administrativo auditado.
- [CSP quebra o painel ou sites existentes] → janela em `Report-Only`, allowlist explícita para inline e teste E2E do viewer em iframe antes de enforce.
- [Re-hash no login aumenta latência] → ocorre uma vez por conta, após verificação bem-sucedida; medir p99 e manter `rounds` configurável com piso.
- [Mudança de parser gera regressão sutil] → testes unitários do parser + E2E com clientes reais (curl, browsers) e headers minúsculos/CRLF.
- [TXT wildcard do cliente pode validar subdomínios não intencionais] → token por domínio exato e comparação exata do nome `_superserver.<domínio>`.

## Migration Plan

1. Migração aditiva: colunas de verificação em `custom_domains` e `token_hash/expires_at/used_at` em reset tokens.
2. Deploy com `DOMAIN_VERIFICATION_ENFORCE=false`: domínios existentes ficam `pending` com carência; novos já exigem TXT.
3. Ativar enforce após a carência; comunicar aos usuários com domínios pendentes.
4. Re-hash de senhas ocorre sob demanda no login; opcionalmente job de re-hash em lote com rate limit.
5. Headers em `Report-Only` por uma janela; depois enforce.
- **Rollback:** `DOMAIN_VERIFICATION_ENFORCE=false`, `SECURITY_HEADERS_ENABLED=false`, `PASSWORD_HASH_ROUNDS` anterior (hashes antigos continuam verificáveis) e reversão do binário. Nenhuma migração destrutiva.
