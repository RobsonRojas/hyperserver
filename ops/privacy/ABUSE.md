# Denúncias de conteúdo abusivo: fluxo, prazos e apelação

Versão de trabalho: os prazos de retenção e o texto para o denunciante dependem de revisão jurídica.

## Como alguém denuncia

Pelo formulário público em `/abuse/report` ou por `POST /abuse/report` (sem conta), com `category`, `target` (domínio ou nome do site), `description` e `contact` opcional. A resposta traz o código do caso (`AB-…`), que o denunciante deve guardar. Se houver contato, o código também é enviado por e-mail.

Categorias: `illegal`, `fraud`, `impersonation`, `malware`, `copyright`, `harassment`, `other`.

## Prazos e prioridade

- **24 horas:** `illegal`, `fraud`, `malware` (prioridade urgente, aparece primeiro na fila).
- **72 horas:** demais categorias.

O prazo é contado a partir do recebimento e aparece em `due_at`.

## Estados do caso

`open` → `in_review` → `actioned` (com aviso, bloqueio de caminho ou suspensão) ou `dismissed` (não confirmada).

Cada passo fica na linha do tempo do caso (`GET /api/moderation/cases/<código>`). Um caso fechado não aceita novas medidas.

## Papéis

- **Moderador:** fila (`GET /api/moderation/cases`), atribuição, notas, estado em análise, aviso, encerramento, bloqueio de caminho, suspensão, retenção legal e restauração.
- **Admin:** os mesmos direitos de moderação nesta versão.
- **Revisor de apelação:** qualquer moderador diferente de quem aplicou a suspensão.

## Medidas

- **Aviso** (`POST .../warn`): comunicado ao dono; o site continua no ar.
- **Bloqueio de caminho** (`POST .../path-block`): só aquele caminho responde `410 Gone`; o restante do site continua no ar. Liberado com `POST /api/moderation/path-blocks/<id>/lift`.
- **Suspensão** (`POST .../suspend`): o site inteiro responde `410 Gone`, sem detalhes. Os outros sites do mesmo dono continuam no ar. Restaurada com `POST /api/moderation/suspensions/<domínio>/lift`.
- **Encerramento sem violação** (`POST .../dismiss`): o denunciante é avisado quando deixou contato.

Os visitantes podem levar até 1 segundo para ver uma medida nova (cache por processo, `ABUSE_STATUS_CACHE_SECONDS`).

## Apelação

1. O dono do site suspenso envia a apelação com `POST /api/sites/<domínio>/appeal` (uma pendente por vez).
2. Um moderador diferente de quem suspendeu decide com `POST /api/moderation/appeals/<id>/decide`: `restore` (restaura o site) ou `uphold` (mantém a suspensão).
3. A decisão e a nota ficam registradas na auditoria e o dono é avisado.

## Retenção legal e expurgo

- `POST .../hold` (com motivo) impede o expurgo dos dados pessoais daquele caso; `POST .../hold/release` libera.
- Casos fechados perdem a **descrição** e o **contato** do denunciante após `RETENTION_CASE_DAYS` (padrão 90 dias), salvo retenção legal ativa. Código, categoria e datas são mantidos.
- Notificações antigas saem após `RETENTION_NOTIFICATION_DAYS` (padrão 180 dias).
- A trilha de auditoria não é reescrita: a cadeia de hashes depende de todas as linhas.
- `RETENTION_MODE=report` (padrão): o job diário e `POST /api/moderation/retention` só contam o que seria apagado. `RETENTION_MODE=enforce` ativa o expurgo.

## Chaves de reversão

- `ABUSE_ENFORCEMENT=off`: suspensões e bloqueios são registrados, mas o edge serve os sites normalmente. Use para desfazer um efeito em massa sem apagar nada.
- `RETENTION_MODE=report`: volta o expurgo para somente relatório.

## Critérios de urgência

Conteúdo com risco imediato a pessoas (ameaça, exploração infantil, golpe ativo, malware) é tratado como urgente, mesmo quando a categoria escolhida é outra: o moderador reclassifica o caso.

## Incidentes e subprocessadores

- Incidentes de segurança ou de dados: `POST /api/moderation/incidents`, com linha do tempo e ações (`POST .../entries`) e encerramento (`POST .../close`). O procedimento está em `ops/privacy/INCIDENT.md`.
- Provedores que tratam dados em nosso nome: `GET /api/privacy/subprocessors`, a partir de `ops/privacy/subprocessors.yaml`.

## Pendências para revisão jurídica

- Prazo padrão de 90 dias para descrição e contato do denunciante.
- Texto do e-mail de confirmação e do aviso ao dono.
- Prazo da trilha de auditoria (hoje sem expurgo).
