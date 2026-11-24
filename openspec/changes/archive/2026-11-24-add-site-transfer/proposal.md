## Why

Hoje um site pertence a um único usuário para sempre (`user_sites.user_id`). Agências, freelancers e clientes precisam entregar um site pronto a outro usuário da plataforma (fim de contrato, venda do negócio) sem recriá-lo. Como a ação é irreversível e sensível, deve exigir confirmação por um token enviado ao e-mail do dono.

## Changes

- Botão "Transferir site" na visualização e na edição de conteúdo do site (somente dono).
- O formulário de transferência pede o e-mail do usuário destinatário. Ao enviar, o sistema gera um token e o envia por e-mail ao dono que está realizando a transferência.
- O formulário passa a exibir o campo de token; o dono informa o token recebido por e-mail e confirma. Só então o site passa ao destinatário.
- Token: aleatório, guardado apenas como hash SHA-256, expira (15 min), uso único, limitado a poucas tentativas; nova solicitação invalida a anterior. O dono pode cancelar.
- Domínios personalizados, conteúdo e leads acompanham o site; o antigo dono perde acesso.

## Capabilities

### New Capabilities

- `site-transfer`: solicitar transferência, confirmar por token enviado por e-mail e cancelar.

### Modified Capabilities

- `sites-management`: botão "Transferir site" na visualização e na edição de conteúdo, com o formulário de transferência.

## Impact

- Backend `edge-host` (C++): migração `036_site_transfers.sql`, modelo `SiteTransfer`, rotas `POST /api/sites/:domain/transfer` (solicita), `POST /api/sites/:domain/transfer/confirm` (confirma), `DELETE /api/sites/:domain/transfer` (cancela) em `routes.h`/`models.h`; reutiliza `api::random_token`, `hash_reset_token` e `ai-landing-engine/mailer.py`.
- Frontend `admin-panel/index.html`: botão e formulário em duas etapas.
- Depende de SMTP configurado (`transactional-email`); em `dev_mode` o token também vem na resposta, como na recuperação de senha.
- Sem dependências novas.
