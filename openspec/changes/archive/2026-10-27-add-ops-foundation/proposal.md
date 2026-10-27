# Proposal: add-ops-foundation

## Why

O Superserver é um MVP técnico sólido mas operacionalmente amador: não existe CI/CD (os 53 testes E2E nunca rodam automaticamente), o servidor expõe HTTP puro em claro (senhas e tokens trafegam sem TLS), não há access log, backup do SQLite, entrega de e-mail (o token de reset vai para stderr do operador) nem monitoramento — falhar em produção é operar às cegas e viola a LGPD na prática. Esta mudança fecha a fundação operacional (itens P0 da análise `ANALISE_RISCOS_OPORTUNIDADES_MERCADO.md`) antes de investir em novas funcionalidades.

## What Changes

- **CI/CD**: pipeline no GitHub Actions que compila o `edge-host` (Release) e roda todos os testes (Python E2E, migrações, engine) em cada push/PR; releases versionadas por tag com artefatos publicados. Deploy de produção continua manual, mas agora usa artefato versionado assinado.
- **TLS**: terminação TLS com Caddy (nativo, sem Docker) na frente do edge-host na porta 8080, com emissão/renovação automática de certificados via ACME (Let's Encrypt) e HTTP→HTTPS redirect.
- **Access logs**: log de acesso estruturado (JSON por request: timestamp, método, path, status, bytes, latência, host) em arquivo rotacionável, emitido pelo edge-host.
- **Monitoramento**: endpoint `/healthz` no edge-host e exportação de métricas básicas (contadores por worker: requests, status, uptime) no mesmo arquivo de log para coleta.
- **Backup de banco**: script de backup incremental do SQLite via `sqlite3 .backup` com retenção configurável, agendado via systemd timer; verificação periódica de integridade (`PRAGMA integrity_check` + restore em diretório temporário).
- **Entrega de e-mail**: sub-sistema de e-mail transacional via SMTP (config por `.env`) usado para o reset de senha; em modo dev (sem SMTP configurado) mantém o comportamento atual de fallback.
- **BREAKING (menor)**: a resposta de recuperação de senha em produção passa a depender do envio de e-mail; operações de reset sem SMTP configurado fora de dev passam a registrar erro claro em vez de logar token em stderr.

## Capabilities

### New Capabilities

- `tls-termination`: terminação TLS na frente do edge-host com certificados ACME automáticos, redirect HTTP→HTTPS e serving HTTPS dos sites multi-tenant por SNI.
- `observability`: access log estruturado por request, endpoint de health check e métricas básicas por worker para monitoramento.
- `data-backup`: backup agendado e verificado do banco SQLite com retenção configurável e restauração comprovada.
- `transactional-email`: envio de e-mails transacionais via SMTP com configuração por ambiente, retry e tratamento de falha auditável.
- `continuous-delivery`: pipeline de CI que compila e testa cada change, e pipeline de release versionada por tag com artefatos publicados.

### Modified Capabilities

- `user-auth`: o requisito "Out-of-Band Password Reset Delivery" passa a especificar que o canal fora de banda é o e-mail transacional (com fallback dev), em vez do canônico stderr do operador.

## Impact

- **Código C++** (`edge-host/src/main.cpp`, novos headers): access log, `/healthz`, métricas por worker; ajuste em `routes.h` (reset de senha → mailer).
- **Novos arquivos de infra** (sem Docker, instalação nativa/systemd): unit/timer de backup, config do Caddyfile, script de backup.
- **CI**: `.github/workflows/ci.yml` e `.github/workflows/release.yml`.
- **Configuração**: novas variáveis no `.env` (SMTP_*, BACKUP_*, CADDY_*); `.env.example` atualizado; chaves nunca commitadas.
- **Dependências de runtime**: Caddy e sqlite3 CLI no host; Python `aiodespatcher`? Não — mailer será cliente SMTP mínimo em C++ ou wrapper Python, decidido no design.
- **Especificações**: 5 novas capabilities + delta em `user-auth`.
