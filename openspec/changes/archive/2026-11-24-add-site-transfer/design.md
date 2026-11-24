## Context

Sites ficam em `user_sites` (`user_id`, `domain` único). Recuperação de senha já implementa o padrão de token: `api::random_token`, `hash_reset_token`, TTL, uso único e envio via `mailer.py` (`handle_password_recovery` em `edge-host/src/routes.h`). Há helper de e-mail best-effort (~linha 1709 de `routes.h`).

## Goals / Non-Goals

**Goals:** confirmação segura da transferência por token enviado ao e-mail do dono, botão na visualização/edição.
**Non-Goals:** aceite pelo destinatário, transferência de cobrança/assinatura, lote, desfazer após conclusão.

## Decisions

1. **Tabela `site_transfers`** (`id, site_id, from_user_id, to_user_id, token_hash, expires_at, attempts, status[pending|completed|cancelled|superseded|locked], created_at, completed_at`). Coluna em `user_sites` rejeitada: perde histórico e dificulta invalidação.
2. **Token** `stf_` + `api::random_token`, hash com a mesma função do reset. TTL 15 min (como reset), pois é lido do e-mail na hora.
3. **Solicitar** `POST /api/sites/:domain/transfer {recipient_email}`: valida dono (404 caso contrário), normaliza o e-mail e resolve o destinatário em `users.email` (único, migração 034), rejeita o próprio dono, exige e-mail do dono, supersede pendentes, grava hash e envia o token ao dono via `mailer.py`. Resposta não traz o token, exceto `dev_mode` (igual à recuperação de senha). Falha de SMTP → erro claro e transferência descartada, para não deixar token inacessível.
4. **Confirmar** `POST /api/sites/:domain/transfer/confirm {token}`: busca a pendente do site, incrementa `attempts` (5 → `locked`), compara hash, checa expiração e, numa transação, faz `UPDATE user_sites SET user_id = to_user_id` e marca `completed`. Rejeições têm resposta uniforme.
5. **Cancelar** `DELETE /api/sites/:domain/transfer`.
6. **Notificação** ao destinatário (best effort, sem token) usando o helper existente.
7. **UI** em `admin-panel/index.html`: botão "Transferir site" ao lado de "Editar conteúdo" (lista, visualização `currentSite`, editor); modal com etapa 1 (e-mail do destinatário) e etapa 2 (token). Após sucesso, recarrega a lista e volta a "Meus sites".
8. **Efeitos colaterais**: revisar checks de dono (editor, domínios, leads, gerações de IA) para usarem `user_sites.user_id` atual.

## Risks / Trade-offs

- Sessão do dono sequestrada + acesso ao e-mail → TTL curto, limite de tentativas e e-mail de conclusão ao destinatário.
- SMTP não configurado → transferência indisponível fora de `dev_mode` (falha explícita).
- Enumeração de e-mails de usuários pelo campo destinatário → aceitável por ser fluxo autenticado; mensagens de erro sem detalhes extras.
- Rollback: descartar a tabela `site_transfers`.
