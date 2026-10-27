# Proposal: add-compliance-and-abuse

## Why

A plataforma hospeda domínios de terceiros e passou a enviar dados de clientes a um provedor de LLM. Isso exige dois controles que hoje não existem: um fluxo de denúncia/takedown de conteúdo abusivo (§5.4) e governança de privacidade além do export/delete já implementado — registro das operações de tratamento, base legal por finalidade, DPA com subprocessadores (incluindo o LLM), notificação de incidente e trilha de auditoria de acesso administrativo (B6). São requisitos de entrada para vender para clientes com mínimo de governança.

## What Changes

- **Denúncia e takedown**: canal público de denúncia (formulário + e-mail), categorias (phishing, malware, conteúdo ilegal, violação de marca, spam), protocolo com prazo, triagem, suspensão/takedown com notificação ao dono, direito de resposta e registro imutável de cada ação.
- **Suspensão técnica**: site/domínio suspenso deixa de ser servido e retorna página neutra, sem expor dados do cliente; reativação auditada.
- **Governança de privacidade**: registro das operações de tratamento (ROPA) por finalidade, base legal documentada, catálogo de subprocessadores (LLM, e-mail, pagamentos, hospedagem), DPA aceito por tenant e versão pública da política.
- **Incidentes**: procedimento documentado, classificação de severidade, notificação a titulares/ANPD dentro do prazo e registro do incidente.
- **Auditoria de acesso**: log imutável de ações administrativas (quem acessou/alterou o quê e quando), consultável pelo operador.
- **Retenção configurável**: prazos por categoria de dado aplicados por job, com relatório de expurgo.

## Capabilities

### New Capabilities

- `abuse-handling`: canal de denúncia, triagem com prazo, suspensão/takedown, notificação, defesa e trilha de auditoria.

### Modified Capabilities

- `gdpr-compliance`: passam a ser exigidos registro de operações de tratamento, base legal por finalidade, DPA/subprocessadores, notificação de incidente e auditoria de acesso, além do export/delete já existentes.

## Impact

- **API/UI**: endpoints e telas de denúncia pública, fila de triagem administrativa, suspensão/reativação com motivo e anexos; página de política e catálogo de subprocessadores.
- **Banco**: tabelas de denúncias, ações de moderação, aceite de DPA, ROPA, incidentes e auditoria de acesso; retenção por categoria.
- **Edge**: estado de suspensão por site/domínio consultado no roteamento; resposta neutra para conteúdo suspenso.
- **Operação**: runbook de incidente, prazos e responsáveis; política de privacidade versionada.
- **Conformidade**: nenhum dado de denunciante exposto ao denunciado; PII tratada com base legal e retenção definidas.
