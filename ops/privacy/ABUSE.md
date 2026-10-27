# Denúncias de conteúdo abusivo: fluxo, prazos e apelação

## Como alguém denuncia

`POST /abuse/report` (público, sem conta) com `category`, `target` (domínio ou nome do site), `description` e `contact` opcional. A resposta traz o código do caso, que o denunciante deve guardar.

Categorias: `illegal`, `fraud`, `impersonation`, `malware`, `copyright`, `harassment`, `other`.

## Prazos e prioridade

- **24 horas:** `illegal`, `fraud`, `malware` (prioridade urgente, aparece primeiro na fila).
- **72 horas:** demais categorias.

O prazo é contado a partir do recebimento e aparece em `due_at`.

## Papéis

- **Moderador:** triagem da fila (`GET /api/moderation/cases`), suspensão (`POST .../suspend`) e dispensa (`POST /api/moderation/suspensions/<domínio>/lift`).
- **Admin:** os mesmos direitos de moderação nesta versão.
- **Revisor de apelação:** qualquer moderador diferente de quem aplicou a suspensão.

## Suspensão

Suspender um domínio faz os visitantes receberem `410 Gone`, sem detalhes. Os outros sites do mesmo dono continuam no ar. A ação fica registrada na auditoria com o código do caso e o motivo.

## Apelação

1. O dono do site suspenso envia a apelação com `POST /api/sites/<domínio>/appeal` (uma pendente por vez).
2. Um moderador diferente de quem suspendeu decide com `POST /api/moderation/appeals/<id>/decide`: `restore` (restaura o site) ou `uphold` (mantém a suspensão).
3. A decisão e a nota ficam registradas na auditoria.

## Critérios de urgência

Conteúdo com risco imediato a pessoas (ameaça, exploração infantil, golpe ativo, malware) é tratado como urgente, mesmo quando a categoria escolhida é outra: o moderador reclassifica o caso.

## Pendências

- Encaminhamento do código do caso por e-mail ao denunciante (tarefa 1.3).
- Notificação ao dono com motivo e apelação (tarefa 2.3).
- Retenção dos casos fechados e remoção do contato do denunciante (grupo 4).
