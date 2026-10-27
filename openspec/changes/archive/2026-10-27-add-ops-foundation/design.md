# Design: add-ops-foundation

## Context

O edge host (`edge-host/`, C++23, prefork master+4 workers) serve HTTP na porta 8080 e grava o banco SQLite no diretório de trabalho. O deploy atual é manual via `deploy.sh` (build local + symlink). Os 53 testes E2E (`tests/`, `ai-landing-engine/tests/`) existem mas não rodam automaticamente. Recuperação de senha loga o token em stderr do operador (`routes.h`). Não há TLS, log de acesso, backup nem health check. Restrição explícita desta mudança: **sem Docker** — tudo nativo/systemd. Motivação detalhada: `proposal.md` e `ANALISE_RISCOS_OPORTUNIDADES_MERCADO.md` (P0).

## Goals / Non-Goals

**Goals:**
- CI que compila e roda todos os testes em cada push/PR; releases versionadas por tag.
- HTTPS obrigatório na porta pública com certificados automáticos (ACME).
- Access log JSON por request, `/healthz`, métricas básicas — tudo observável.
- Backup SQLite agendado, com retenção e verificação de restore.
- Reset de senha entregue por e-mail SMTP, sem segredos em logs.

**Non-Goals:**
- Docker/containers (excluído explicitamente pelo usuário).
- Escala horizontal, load balancing, multi-node (análise §5, risco T1 — futuro).
- Modificar o protocolo de deploy assinado existente (apenas consumir artefato versionado).
- Rate limiting global, headers de segurança, hashing mais forte (itens P0 de segurança separados — ver análise; podem vir como change própria).
- Painel web de monitoramento (métricas são expostas para coleta externa).

## Decisions

### D1 — TLS: Caddy nativo como terminador (systemd)
Terminador **Caddy** instalado nativo, unit systemd, `Caddyfile` versionado no repo (`ops/Caddyfile`): porta 443 → proxy para `127.0.0.1:8080`, redirect 80→443, ACME automático com armazenamento de certificados em diretório configurável.
- *Alternativas:* (a) nginx + certbot — mais peças manuais (renew hook, reload); (b) TLS nativo no C++ (OpenSSL/mbedTLS + ACME client) — meses de trabalho, superfície de segurança nova; (c) Cloudflare/Tunnel — dependência de terceiro e perda de controle do caminho.
- *Por que Caddy:* emissão/renovação automática integrada, config de ~15 linhas, zero código C++ alterado. O spec `edge-host` já prevê terminador na frente — a decisão apenas o materializa.
- O edge host passa a bindar somente `127.0.0.1:8080` (requisito do spec `tls-termination`: porta interna não pública). Configurável via `EDGE_BIND`.

### D2 — Access log e métricas implementados no próprio edge host (C++)
Cada worker escreve um registro JSON por request com `write()` único de buffer completo em arquivo aberto com `O_APPEND` (writes ≤ PIPE_BUF são atômicos entre processos; registros de uma requisição cabem em um buffer). Arquivo configurável via `ACCESS_LOG_PATH`; rotação via **logrotate** nativo (signal `USR1` recém-aberto — logrotate `copytruncate` como fallback simples no MVP).
- *Por que no worker e não no Caddy:* o spec exige status de respostas rejeitadas pelo edge (413/408/401) e host casado — visíveis apenas no edge; log no Caddy perderia esses eventos.
- `/healthz` e `/metrics` são rotas novas no roteador interno (`routes.h`), servidas apenas no bind interno; `ops/Caddyfile` **não** as expõe publicamente. `/metrics` devolve JSON com uptime, contadores por classe de status, total e liveness dos workers (master expõe via segmento de memória compartilhada lido pelos workers — padrão já usado pelo rate limiter em `api.h`).

### D3 — Backup: script shell + systemd timer (não cron)
`ops/backup-sqlite.sh` usando `sqlite3 ".backup"` (cópia consistente online), nome `hosting_admin-YYYYmmdd-HHMMSS.sqlite`, diretório e retenção por env (`BACKUP_DIR`, `BACKUP_KEEP`). `ops/superserver-backup.timer` (systemd) dispara diariamente; `superserver-backup-verify.service` semanalmente roda `PRAGMA integrity_check` + restore em `mktemp -d` e registra resultado no log do journal.
- *Por que systemd timer e não cron:* unidades dão journalctl embutido, `OnFailure=` para alerta e configuração versionável no repo.
- Falhas não derrubam o serviço (spec `data-backup`): o script só sinaliza; `OnFailure=` envia o alerta.

### D4 — E-mail: wrapper Python stdlib invocado pelo edge host
`ai-landing-engine/mailer.py` (smtplib + email da stdlib, zero dependências novas): `send --to --subject --body` lê SMTP_* do ambiente. `routes.h` (recuperação de senha) o invoca pelo mesmo padrão `popen()` já usado para `site_render.py`/`site_agent.py`.
- *Alternativas:* (a) cliente SMTP em C++ — centenas de linhas com TLS para manter, contrariando a arquitetura engine-Python do projeto; (b) maildir/MTA local — entrega não-garantida e sem retry real (spec exige retry limitado).
- O mailer **nunca** imprime o corpo/token no stdout/stderr; exit code + erro genérico são o contrato. Sem SMTP_* configurado: falha explícita `not configured` (spec `transactional-email`), e a rota de reset em produção responde sem token.
- Entregabilidade (SPF/DKIM/DMARC do domínio remetente) é configuração de DNS documentada em `ops/EMAIL.md` — fica fora do código.

### D5 — CI/CD: GitHub Actions, dois workflows
- `.github/workflows/ci.yml` — em push/PR: ubuntu-latest, instala g++/cmake/sqlite3/python3, `cmake -DCMAKE_BUILD_TYPE=Release && make`, roda `tests/` e `ai-landing-engine/tests/` (o mesmo comando do README — paridade de toolchain, spec `continuous-delivery`).
- `.github/workflows/release.yml` — em tag `v*`: mesmo build + empacota `edge_host` + `ai-landing-engine/` + `ops/` em `superserver-<tag>.tar.gz` com `sha256sum`, publica a release. O deploy em produção passa a baixar o artefato da release e assinar/entregar pelo protocolo HMAC existente (`deploy.py`).
- *Por que GitHub Actions:* o README já aponta o repositório para github.com/robson/superserver; zero infra nova.

### D6 — Ordem de implementação e flags
CI (risco zero) → access log/health/metrics (aditivo) → backup (independente) → mailer (aditivo) → Caddy TLS (último, único com mudança de superfície pública; `EDGE_BIND` permite rollback ao bind público sem recompilar).

## Risks / Trade-offs

- [Escrita concorrente de log por 4 workers pode intercalar registros] → buffer de registro em um `write()` único com `O_APPEND`; registros > limite truncados com marcador em vez de particionados.
- [Caddy vira ponto único de falha à frente do edge] → units systemd com `Restart=on-failure` e `After=`; health check do supervisor externo aponta para `127.0.0.1:8080/healthz` (não para 443), distinguindo falha do terminator vs. do edge.
- [`popen()` do mailer pode bloquear worker (mesmo risco T7 conhecido)] → mailer com timeout externo (`timeout 10s python3 mailer.py ...`); a migração assíncrona (P1.5) fica para change futura.
- [Retry de e-mail pode duplicar mensagens] → retries apenas para falhas de conexão, nunca após aceitação pelo servidor SMTP.
- [Logrotate `copytruncate` tem janela de perda de registros] → aceito no MVP; se perdidos, switches para signal reopen.
- [Release manual ainda depende de máquina do operador] → artefato versionado + checksum reduz "works on my machine"; automação de deploy é futuro.
- [Tokens deixam de ir para stderr do operador — mudança de hábito] → documentada no proposto; dev mode mantém comportamento de teste local.

## Migration Plan

1. CI e release workflows — aditivos, sem impacto em runtime.
2. Deploy de edge host novo com `ACCESS_LOG_PATH`, `/healthz`, `/metrics` e `EDGE_BIND=127.0.0.1` default **mantendo bind público por configuração de transição** (`EDGE_BIND=0.0.0.0` no servidor até o Caddy estar de pé).
3. Instalar Caddy + `ops/Caddyfile`, apontar DNS/HTTPS, então trocar `EDGE_BIND` para loopback.
4. Instalar units de backup; validar primeiro backup + verificação.
5. Configurar SMTP_* em produção; testar reset de senha E2E; remover fallback de stderr.
- **Rollback:** cada etapa é aditiva ou revertível por config (Caddy removido e `EDGE_BIND` volta a `0.0.0.0`; SMTP_* removido → erro explícito, não vazamento).

## Open Questions

- Provedor SMTP (Resend/Mailgun/SES/SMTP próprio) — decisão de operação, neutralizada pelo contrato SMTP por env (D4). Definir no rollout, sem impacto em specs/tasks.
- Domínio usado nos certificados ACME de produção e política de rate limit do Let's Encrypt — depende do DNS real do projeto; o design de renovação automática independe disso.
