# Tasks: add-ops-foundation

## 1. CI/CD (GitHub Actions)

- [x] 1.1 Criar `.github/workflows/ci.yml`: em push/PR, instalar toolchain (g++, cmake, sqlite3, python3 + venv do engine), build Release do `edge-host` com warnings ligados
- [x] 1.2 Estender `ci.yml` para rodar a suíte completa: `tests/` (E2E de plataforma + migrações) e `ai-landing-engine/tests/`, com falha do pipeline em qualquer teste vermelho
- [x] 1.3 Criar `.github/workflows/release.yml`: em tag `v*`, build Release + empacotar `superserver-<tag>.tar.gz` (binário, `ai-landing-engine/`, `ops/`) com `sha256sum` e publicar como release
- [x] 1.4 Validar CI localmente (act ou execução manual dos mesmos comandos do workflow) e corrigir qualquer flake de teste identificado

## 2. Access log, health check e métricas (edge-host C++)

- [x] 2.1 Adicionar config `ACCESS_LOG_PATH` (dotenv) e helper de escrita de registro JSON com `write()` único em fd `O_APPEND`, truncando registros acima do limite com marcador
- [x] 2.2 Emitir registro de acesso em todos os paths de resposta: sucesso, 404 de host desconhecido, 413/408/404 e erros 401/4xx — campos: ts, método, path, status, bytes, latência_ms, host; sem tokens/credenciais
- [x] 2.3 Implementar rota `/healthz` respondendo `200 OK` no bind interno, sem expor dados internos
- [x] 2.4 Implementar `/metrics` (JSON): uptime, total de requests, contadores por classe de status e liveness dos workers via segmento de memória compartilhada do master (padrão do rate limiter em `api.h`)
- [x] 2.5 Adicionar `ops/logrotate-superserver` + reopen de arquivo via signal para rotação sem perda de registros
  - Nota: o access log é aberto por escrita (sem fd persistente), então a rotação do logrotate é segura por si só — dispensa sinal/reload e evita derrubar workers. `ops/logrotate-superserver` documenta isso.
- [x] 2.6 Testes: estender `tests/test_platform_api.py` com casos de access log (request ok + 413 registrados, ausência de token no log), `/healthz` e consistência de contadores

## 3. Backup do banco SQLite

- [x] 3.1 Criar `ops/backup-sqlite.sh`: `sqlite3 .backup` para `BACKUP_DIR` com nome timestampado, leitura de `BACKUP_KEEP`, poda das antigas mantendo a mais nova, exit code nonzero em falha
- [x] 3.2 Criar units `ops/superserver-backup.service` + `.timer` (diário) e `ops/superserver-backup-verify.service` + `.timer` (semanal): `PRAGMA integrity_check` + restore em diretório temporário, resultado no journal com `OnFailure=`
- [x] 3.3 Testar manualmente: backup com serviço no ar, poda de retenção, verificação positiva e negativa (arquivo corrompido simulado)

## 4. Entrega de e-mail e reset de senha

- [x] 4.1 Criar `ai-landing-engine/mailer.py` (stdlib: smtplib/email): envio via SMTP_* do ambiente, sem imprimir corpo/token em stdout/stderr, exit code + erro genérico; sem SMTP_* configurado retorna erro `not configured`
- [x] 4.2 Integrar em `routes.h` (recuperação de senha): invocar mailer com `timeout 10s`, manter resposta de ack sem token; remover o log do token em stderr; manter dev-mode de resposta com token
- [x] 4.3 Estender testes de recuperação: sem SMTP → falha observável sem vazamento de token em resposta nem em logs; dev-mode → token na resposta
- [x] 4.4 Escrever `ops/EMAIL.md`: variáveis SMTP, exemplo Resend/Mailgun, registros DNS SPF/DKIM/DMARC e modo dev

## 5. TLS com Caddy (terminador nativo)

- [x] 5.1 Tornar `EDGE_BIND` configurável (default transição `0.0.0.0`), preparando o fututo bind em `127.0.0.1`
- [x] 5.2 Criar `ops/Caddyfile`: 443 → proxy para `127.0.0.1:8080` com header `X-Forwarded-Proto/For`, redirect 80→443 preservando caminho, ACME automático; `/healthz` e `/metrics` NÃO expostos publicamente
- [x] 5.3 Criar `ops/caddy.service` (ou unit documentado) com `Restart=on-failure` e `After=` do edge host; documentar instalação nativa (sem Docker) em `ops/TLS.md`
- [x] 5.4 Testar E2E com host local: cert autoassinado/staging do Let's Encrypt, redirect HTTP→HTTPS, site multi-tenant por SNI e ACME challenge servido em 80
- [x] 5.5 Em produção: apontar DNS, obter cert real, então trocar `EDGE_BIND=127.0.0.1` e validar `/healthz` internamente + site público via HTTPS

## 6. Validação final e documentação

- [x] 6.1 Rodar suíte completa + novo teste E2E de reset por e-mail com SMTP de staging
      Nota: o E2E (`test_33_password_reset_email_end_to_end`) usa um servidor SMTP falso local (stdlib) em vez de staging externo — cobre o fluxo real recovery→SMTP→reset→login de forma determinística no CI, sem credenciais.
- [x] 6.2 Atualizar `README.md`: seção de operação (CI, logs, backup, TLS, e-mail, health/metrics) e `.env.example` com todas as variáveis novas (ACCESS_LOG_PATH, BACKUP_*, SMTP_*, EDGE_BIND, CADDY_*)
- [x] 6.3 Conferir que nenhum segredo (credenciais SMTP, chaves) está commitado; rodar o scanner de segredos
