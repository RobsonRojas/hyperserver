## 1. Banco de dados e modelo

- [x] 1.1 Criar `edge-host/migrations/036_site_transfers.sql` (tabela `site_transfers` + índices em `site_id` e `token_hash`)
- [x] 1.2 Adicionar `SiteTransfer` em `edge-host/src/models.h` e registrar no storage/migrations

## 2. Backend

- [x] 2.1 `POST /api/sites/:domain/transfer`: validar dono, e-mail do destinatário (formato, usuário existente, diferente do dono) e e-mail do dono; superseder pendentes; gerar token e gravar hash
- [x] 2.2 Enviar o token por e-mail ao dono via `mailer.py` (sem logar token; descartar transferência se o envio falhar; token na resposta só em `dev_mode`)
- [x] 2.3 `POST /api/sites/:domain/transfer/confirm`: validar token, contar tentativas (bloqueio em 5), expiração, e transferir propriedade em transação; resposta uniforme de rejeição
- [x] 2.4 `DELETE /api/sites/:domain/transfer`: cancelar pendente
- [x] 2.5 E-mail de conclusão ao destinatário (sem token)
- [x] 2.6 Registrar rotas e aplicar rate limit
- [x] 2.7 Revisar checks de dono (editor, domínios, leads, IA) para que o novo dono passe e o antigo não

## 3. Frontend (`admin-panel/index.html`)

- [x] 3.1 Botão "Transferir site" na visualização do site e na edição de conteúdo (somente dono)
- [x] 3.2 Formulário em duas etapas: e-mail do destinatário → campo de token (aviso de expiração 15 min, reenviar/cancelar)
- [x] 3.3 Tratar sucesso (recarregar lista, voltar a "Meus sites") e erros

## 4. Testes e documentação

- [x] 4.1 Testes: solicitar, não-dono 404, destinatário inválido/igual, token inválido/expirado/usado/cancelado/substituído, bloqueio após 5 tentativas, confirmação move a propriedade
- [x] 4.2 Teste de e-mail com stub (`NOTIFY_MAILER`): token só no e-mail ao dono; aviso ao destinatário sem token
- [x] 4.3 Documentar o fluxo e a dependência de SMTP
