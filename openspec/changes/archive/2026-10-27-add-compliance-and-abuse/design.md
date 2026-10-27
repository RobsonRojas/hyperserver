# Design: add-compliance-and-abuse

## Context

A plataforma hospeda conteúdo de terceiros e envia dados a um provedor de LLM; o `gdpr-compliance` cobre consentimento, export e delete, mas não ROPA, base legal, DPA/subprocessadores, incidentes nem auditoria de acesso. Não existe canal de denúncia/takedown; o admin panel tem apenas papéis admin/user. O edge resolve site por `Host` e pode aplicar bloqueio no roteamento. Ver `proposal.md` (§5.4 e B6).

## Goals / Non-Goals

**Goals:**
- Receber e resolver denúncias com prazo, devido processo e trilha imutável.
- Suspender conteúdo abusivo de forma imediata quando necessário, sem expor detalhes.
- Formalizar governança de privacidade e subprocessadores, incluindo o LLM.
- Manter evidências e PII com acesso restrito e retenção definida.

**Non-Goals:**
- Assessoria jurídica automatizada ou decisão legal final.
- Scanner automático de conteúdo em massa (pode vir depois).
- Portal do denunciante com acompanhamento em tempo real.
- Certificação ISO/SOC 2.
- Substituir o processo legal de requisições de autoridades (apenas registrar e encaminhar).

## Decisions

### D1 — Canal público de denúncia com caso identificável
Página e endpoint `POST /abuse/report` (sem autenticação) com categoria enumerada, URL/domínio alvo, descrição, evidências textuais/links e contato opcional; rate limit por IP e por alvo; retorno de ID `AB-YYYY-NNNN`. Um alias `abuse@` encaminha para o mesmo intake (parser de e-mail em job), sem depender dele para o fluxo principal.
- *Alternativas:* (a) e-mail apenas — sem estrutura, prazos e auditoria; (b) formulário autenticado — inibe denúncia de terceiros; (c) integração com provedores de threat intelligence — custo e escopo.
- A identidade do denunciante é opcional e tratada como confidencial.

### D2 — Máquina de estados com SLA e separação de funções
Estados `new → triaged → actioned|dismissed`, com prioridade derivada da categoria, prazos de acknowledgment (24 h) e decisão (24 h para ilegal/phishing; 72 h para as demais), responsável e notas. Papéis `moderator` e `admin`; apelação só pode ser revisada por quem não aplicou a ação (verificação server-side).
- *Alternativas:* (a) fila única sem SLA — perde prazo e rastreabilidade; (b) ticket externo — fragmenta a auditoria e a suspensão automática.

### D3 — Suspensão no roteamento com resposta neutra
`site_suspensions` (site/domínio, motivo codificado, ator, início/fim, caso) e `path_blocks` para remoção pontual. O edge consulta um cache de status (TTL curto, invalidado por evento) e, para conteúdo suspenso, responde `410 Gone` com página neutra sem nome do dono, motivo ou denúncia. Domínios e sites não suspensos seguem normais. Reativação limpa o estado e registra evento.
- *Alternativas:* (a) remover o diretório do site — destrói evidência e dificulta reversão; (b) bloquear no Caddy — não cobre bind interno nem paths; (c) responder 404 — ambíguo para buscadores, 410 comunica remoção.

### D4 — Auditoria append-only com encadeamento
`moderation_events` e `admin_audit` são append-only (sem UPDATE/DELETE para a aplicação), com `prev_hash`/`hash` para detectar adulteração. Cada ação registra ator, ação, alvo, motivo, timestamp e origem. Consulta somente leitura no painel.
- *Alternativas:* (a) log em arquivo — fácil de perder/editar; (b) tabela mutável — não serve como evidência; (c) blockchain — overkill.

### D5 — Governança de privacidade versionada em arquivo + estado no banco
ROPA (`ops/privacy/ropa.yaml`) e catálogo de subprocessadores (`ops/privacy/subprocessors.yaml`) versionados no repositório e renderizados no painel; toda mudança de finalidade exige atualização no mesmo change (checklist de DoD). Aceite de DPA por tenant em `dpa_acceptances` (versão, timestamp, IP, usuário). Incidentes em `incidents` com severidade, escopo, linha do tempo e ações; runbook em `ops/privacy/INCIDENT.md`. Auditoria de acesso administrativo reaproveita `admin_audit`.
- *Alternativas:* (a) planilha externa — dessincroniza; (b) ferramenta de GRC dedicada — custo desproporcional ao estágio.

### D6 — Retenção e expurgo por categoria
Job diário aplica prazos por categoria (denúncias fechadas, evidências, leads, analytics, logs de auditoria, dados financeiros), com relatório de contagens e sem apagar registros sob legal hold. Prazos configuráveis com piso legal.

### D7 — Notificação e apelação
Notificação ao dono via e-mail transacional com motivo e canal de apelação; confirmação ao denunciante quando houver contato. Prazos e resultados registrados no caso.

## Risks / Trade-offs

- [Denúncia falsa/retaliátória] → janela de resposta, apelação com revisor independente e registro de todas as ações.
- [Suspensão imediata de conteúdo legítimo] → critérios restritos a ilegal/phishing, reversão rápida e registro de impacto.
- [Vazamento da identidade do denunciante] → acesso restrito, campo separado e revisão de logs; nunca exibir ao denunciado.
- [Prazos legais não cumpridos] → SLA visível, alerta de atraso e relatório periódico.
- [ROPA/DPA desatualizados] → artefatos versionados, checklist no DoD e aceite por versão com aviso prévio.
- [Acúmulo de evidências sensíveis] → retenção curta, acesso mínimo e legal hold explícito.
- [Suspensão afeta domínio compartilhado] → granularidade por site/path; suspensão de domínio só quando necessário.

## Migration Plan

1. Migrações aditivas: casos, eventos de moderação, bloqueios, suspensões, aceites de DPA, incidentes e auditoria administrativa.
2. Publicar canal de denúncia e fila de triagem; treinar operação no runbook.
3. Integrar suspensão ao roteamento com cache e feature flag (`ABUSE_ENFORCEMENT`).
4. Publicar ROPA, lista de subprocessadores e política; coletar aceite de DPA dos tenants existentes com aviso prévio.
5. Ativar job de retenção em modo relatório antes de apagar.
- **Rollback:** desligar a flag de suspensão (conteúdo volta a ser servido), manter casos/auditoria; reverter política versionada para a anterior.
