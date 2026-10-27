# Runbook de incidentes de segurança e privacidade

Vale para vazamento, acesso indevido, indisponibilidade que exponha dados, ou erro de tratamento.

## Papéis

- **Operador de plantão:** recebe o alerta, abre o registro e contém o problema.
- **Responsável pela privacidade:** decide sobre a comunicação aos titulares e à ANPD (ver `ropa.yaml`, contato DPO).
- **Moderador ou admin:** registra o incidente na plataforma com `POST /api/moderation/incidents`.

## Passos

1. **Detectar e registrar em até 1 hora.** Abra o incidente com severidade (`low`, `medium`, `high`, `critical`), escopo (quais dados e serviços) e um resumo. Registre o horário de início, mesmo que aproximado.
2. **Conter.** Suspenda o acesso afetado (ex.: `ops/rollback.sh` para uma versão sem o problema, desligar uma flag como `ASYNC_GENERATION=false` ou `LLM_ENABLED=false`, revogar tokens com a troca de `DEPLOY_SECRET` ou senhas). Anote cada ação com horário.
3. **Preservar evidências.** Copie os logs (`/var/log/caddy`, `shared/logs`) e o banco com `ops/backup-sqlite.sh` antes de qualquer limpeza.
4. **Avaliar o impacto.** Quais titulares, quais dados, por quanto tempo. Use o escopo para decidir a severidade final.
5. **Comunicar.** Para incidente com risco relevante aos titulares, comunique a ANPD e os titulares no prazo definido pela revisão jurídica. Registre quem decidiu e quando.
6. **Corrigir e verificar.** Aplique a correção, rode a suíte completa (`tests/` e `ai-landing-engine/tests/`) e confirme o comportamento em produção.
7. **Encerrar.** Feche o incidente com `closed_at`, a linha do tempo e as ações. Faça uma revisão sem culpados em até 5 dias úteis e atualize este runbook se algo faltou.

## Registro

- Todo incidente fica em `incidents` (migração 016). Os campos `timeline` e `actions` são preenchidos durante o tratamento.
- Toda ação administrativa sobre o incidente deve ir para `admin_audit`, que tem verificação de integridade (`GET /api/moderation/audit`).
