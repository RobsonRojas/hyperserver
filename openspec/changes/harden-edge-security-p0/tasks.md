# Tasks: harden-edge-security-p0

## 1. Verificação de posse de domínio

- [x] 1.1 Migração aditiva em `custom_domains`: `verification_status` (`pending|verified|failed`), `verification_token`, `verified_at`, `last_checked_at`, `verification_method` (`dns_txt|admin`) e índices; backfill dos domínios existentes como `pending`
- [x] 1.2 Implementar geração de token CSPRNG e instruções do registro TXT `_superserver.<domínio>` na API/painel de domínios
- [x] 1.3 Implementar resolução TXT com `res_query`/`ns_initparse`, timeout curto e comparação exata do nome e do valor; marcar `verified`/`failed` e persistir `last_checked_at`
- [x] 1.4 Endpoint autenticado de re-verificação (`202` + estado) com rate limit por domínio e resposta sem revelar detalhes de DNS de terceiros
- [x] 1.5 Rechecagem periódica no master (6h + jitter) para domínios `verified`, com detecção de perda de posse
- [x] 1.6 Roteamento por `Host` passa a servir apenas domínios `verified`; `pending|failed` respondem `404` neutro; carência configurável (`DOMAIN_VERIFICATION_GRACE_DAYS`) e flag `DOMAIN_VERIFICATION_ENFORCE`
- [x] 1.7 Override administrativo (verificar/revogar) com motivo e registro de auditoria (ator, ação, timestamp)
- [x] 1.8 Testes: E2E de domínio sem TXT não servido, verificação positiva, token errado, DNS indisponível preservando estado, perda de posse e override de admin

## 2. Hashing de senha e tokens de reset

- [x] 2.1 Criar `password_hash.h` com formato versionado `$6$rounds=<n>$...`, `hash()` e `verify_and_needs_rehash()`, piso de rounds imposto em código (`>= 12000`, default 20000)
- [x] 2.2 Integrar re-hash transparente no login bem-sucedido e manter verificação de hashes legados
- [x] 2.3 Migração/ajuste do armazenamento de reset: `token_hash` (SHA-256 hex), `expires_at` (15 min), `used_at`; invalidar tokens anteriores ao emitir novo
- [x] 2.4 Remover log do token em `stderr`; garantir resposta de ack uniforme e modo dev explícito
- [x] 2.5 Aplicar uso único no reset e rejeitar token expirado/usado com resposta indistinguível
- [x] 2.6 Testes: login com hash legado sofre upgrade, token expirado/usado é rejeitado, novo pedido invalida o anterior, nenhum log contém token e o store contém apenas hash

## 3. Headers de segurança

- [x] 3.1 Criar helper único de headers aplicado a todos os caminhos de resposta (HTML, API, 404, 413/408)
- [x] 3.2 Definir CSP compatível com o painel e o viewer em iframe (frame-ancestors `'self'`) e adicionar `nosniff`, `Referrer-Policy` e `Permissions-Policy`
- [x] 3.3 Emitir HSTS somente quando a requisição for HTTPS (`X-Forwarded-Proto` confiável ou `TLS_TERMINATED=true`)
- [x] 3.4 Rollout em `Report-Only` com flag de configuração; validar painel, sites e iframe; então habilitar enforce
- [x] 3.5 Testes: headers presentes em 200/401/404/413, HSTS ausente em HTTP dev, iframe same-origin funciona e origem externa é bloqueada

## 4. Parser HTTP e deploy

- [x] 4.1 Normalizar nomes de header para minúsculas e aceitar CRLF e LF
- [x] 4.2 Tratar OWS, headers duplicados (regra determinística) e `Host` conflitante; request line malformada → `400` sem derrubar o worker
- [x] 4.3 Rejeitar timestamp de deploy no futuro além de `DEPLOY_MAX_FUTURE_SKEW` (default 60 s) mantendo a janela de passado
- [x] 4.4 Extrair o parser para módulo puro testável (sem socket) e adicionar testes unitários de casos compatíveis e malformados
- [x] 4.5 Testes E2E: roteamento com `host:` minúsculo, request só com LF, request malformada e deploy com timestamp futuro rejeitado

## 5. Execução sem shell

- [x] 5.1 Implementar helper de subprocesso com `fork`/`execv` (ou `posix_spawn`), argv explícito, timeout, limite de saída e fechamento de FDs
- [x] 5.2 Migrar a invocação da engine (geração/render/customização) para o helper, com caminho absoluto configurável e whitelist de argumentos
- [x] 5.3 Migrar a invocação do mailer para o mesmo helper
- [x] 5.4 Testes: domínio com metacaracteres não executa comando, engine com exit != 0 retorna erro controlado e a linha de comando não aparece na resposta nem no log

## 6. Higiene de segredos e validação final

- [x] 6.1 Remover `.env` do versionamento, adicionar ao `.gitignore` e deixar apenas `.env.example` com placeholders
- [x] 6.2 Seeding falha fechado sem `ADMIN_EMAIL`/`ADMIN_PASSWORD` válidos, sem senha default; documentar injeção e rotação em `ops/SECRETS.md`
- [x] 6.3 Rodar a suíte completa (`tests/` + `ai-landing-engine/tests/`) e adicionar os casos E2E desta mudança
- [x] 6.4 Atualizar `.env.example`, README e a documentação de domínios com o fluxo TXT e as flags de rollout/rollback
- [x] 6.5 Verificar que nenhum segredo real está no working tree e que o histórico recente não introduziu credenciais novas
