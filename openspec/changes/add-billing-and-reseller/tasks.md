# Tasks: add-billing-and-reseller

## 1. Modelo de planos e assinaturas

- [x] 1.1 Migrações: `plans`, `plan_versions`, `subscriptions`, `invoices`, `payments`, `billing_events`, `usage_counters`, `entitlements_snapshot` e hierarquia de contas (`type`, `parent_account_id`)
- [x] 1.2 Backfill de contas existentes como `direct` no plano interno `legacy` sem cobrança
- [x] 1.3 Implementar catálogo de planos versionados e API administrativa de publicação
- [ ] 1.4 Implementar máquina de estados da assinatura (`trialing|active|past_due|suspended|canceled`) com períodos, pró-rata e carência
- [x] 1.5 Testes de ciclo de vida: trial→active, upgrade/downgrade, falha→past_due→suspended, regularização e cancelamento

## 2. Pagamentos e webhooks

- [ ] 2.1 Definir interface `PaymentProvider` e implementar adaptador Stripe (checkout de cartão e cobrança Pix)
- [ ] 2.2 Implementar criação de cobrança/checkout server-side, sem receber ou armazenar dados de cartão
- [ ] 2.3 Implementar endpoint de webhook com verificação de assinatura, gravação idempotente por `provider_event_id` e processamento transacional
- [ ] 2.4 Implementar convergência por estado autoritativo do PSP e job de reconciliação periódico
- [ ] 2.5 Tratar Pix expirado, estorno e pagamento duplicado sem cobrar duas vezes o mesmo período
- [ ] 2.6 Testes com eventos duplicados, fora de ordem, assinatura inválida e PSP indisponível

## 3. Entitlements e uso

- [ ] 3.1 Calcular `entitlements_snapshot` por conta e cachear com invalidação por evento/versão
- [x] 3.2 Implementar verificação server-side de limites em criação de site, domínio, customização de IA e formulários, com `403 plan_limit_reached` e `402` para conta suspensa
- [x] 3.3 Implementar contadores de uso por ciclo e reset no início do ciclo
- [x] 3.4 Implementar aviso ao cruzar o limiar e modo observação (`BILLING_ENFORCEMENT=observe`)
- [x] 3.5 Testes: limite bloqueia, aviso antecede bloqueio, reset de ciclo, feature desabilitada e conta `legacy`

## 4. Portal e interface

- [ ] 4.1 Integrar Stripe Customer Portal para métodos de pagamento, faturas e recibos
- [ ] 4.2 Criar telas de planos, checkout, uso do ciclo, upgrade/downgrade e regularização
- [ ] 4.3 Exibir apenas bandeira e últimos quatro dígitos; nunca dados completos de cartão
- [ ] 4.4 Restringir o portal ao dono da conta e tratar `past_due`/`suspended` com mensagens acionáveis
- [ ] 4.5 Testes E2E de compra sandbox (cartão e Pix), upgrade, regularização e acesso negado a não-dono

## 5. Revenda e white-label

- [ ] 5.1 Implementar conta de agência, convite/criação de sub-conta e aceite de vínculo para conta existente
- [ ] 5.2 Implementar delegação de acesso com escopo e registro do ator em cada ação
- [ ] 5.3 Implementar branding (logo, cores, domínio do painel) com validação de assets
- [ ] 5.4 Implementar faturamento consolidado e suspensão escopada por fatura
- [ ] 5.5 Implementar offboarding de sub-conta com revogação de acesso e responsabilidade de cobrança explícita
- [ ] 5.6 Testes de isolamento entre agências, ações delegadas, fatura consolidada e offboarding

## 6. Auditoria, conformidade e validação

- [ ] 6.1 Registrar toda mudança financeira com origem, timestamp e correlation id; faturas imutáveis
- [ ] 6.2 Atualizar a lista de subprocessadores (PSP) e a política de retenção de dados financeiros
- [ ] 6.3 Documentar operação: sandbox, reconciliação, estornos, dunning e suporte a cobrança
- [ ] 6.4 Rodar suíte completa e validar rollback para modo observação/`legacy`

## Progresso (rodada inicial, sem provedor de pagamento)

- 1.1: migração `023_billing.sql` com `plans`, `plan_versions` (imutável por gatilho), `subscriptions` (estados com CHECK), `invoices` (imutáveis: sem DELETE e sem alteração de valor ou período), `payments`, `billing_events` (único por evento do provedor), `usage_counters`, `entitlements_snapshot`, e a hierarquia de contas em `users` (`account_type`, `parent_account_id`). Valores em centavos e períodos em UTC.
- 1.2: backfill de contas existentes no plano `legacy` (sem cobrança), e contas novas recebem a mesma assinatura no cadastro. Um desvio encontrado e corrigido: o `sync_schema()` do sqlite_orm, chamado depois das migrações, descartava colunas que o modelo `User` não declarava. As colunas novas agora fazem parte do modelo.
- Testes em `tests/test_billing.py` (5): tabelas, conta nova em `direct` e `legacy`, imutabilidade de versões de plano e de faturas, e backfill.

Ainda não iniciado: catálogo de planos e API (1.3), máquina de estados (1.4), testes de ciclo de vida (1.5), e todos os grupos que dependem do provedor (2, 4.1, 4.5). O grupo 3 (entitlements e uso) pode começar em seguida.

## Progresso (segunda rodada, ainda sem provedor de pagamento)

- 1.3: catálogo e API administrativa: `POST /api/admin/plans`, `POST /api/admin/plans/<code>/versions` (versões imutáveis), `GET /api/plans` (versão atual de cada plano, sem o `legacy`). Só administradores.
- 1.4 parcial: máquina de estados em `edge-host/src/billing.h` e transições em `POST /api/admin/accounts/<id>/subscription/state`; estado cancelado é terminal (409). Falta pró-rata e o período de carência com prazo automático: hoje a mudança de estado é manual.
- 1.5 parcial: testes de trial→active, active→past_due→suspended, volta para ativo e cancelamento (`tests/test_plans.py`). Faltam upgrade e downgrade: `POST .../subscription` troca o plano, mas não há teste de troca nem de pró-rata.
- 3.1 parcial: entitlements são lidos da assinatura a cada verificação, e `entitlements_snapshot` é gravado a cada mudança. Não há cache em memória com invalidação (desvio: a leitura é barata por índice e evita cache desatualizado).
- 3.2: site, domínio, customização de IA e formulário verificados no servidor; `403 plan_limit_reached`, `403 plan_feature_unavailable` e `402 payment_required` para conta em atraso ou suspensa.
- 3.3: uso de IA por ciclo mensal (UTC) em `usage_counters`; sites e domínios são contados na tabela. O reset é implícito pela chave do ciclo; não há teste de virada de mês.
- 3.4: aviso a partir de 80% em `GET /api/billing/usage`; `BILLING_ENFORCEMENT=observe` registra e informa sem bloquear.
- 3.5 parcial: testes de limite, aviso, feature indisponível, conta legacy sem limite e modo observação (10 testes em `tests/test_plans.py`). Falta o teste de virada de ciclo.

## Progresso (terceira rodada, ainda sem provedor)

- Carência (D7): `past_due` mantém as operações pagas durante a carência (padrão 7 dias, `BILLING_GRACE_DAYS`; `BILLING_GRACE_SECONDS` para testes). Ao fim, o runner passa a conta para `suspended` sozinho, e só então as operações pagas dão 402. Regularizar antes do fim limpa a carência. Isso corrige o que eu tinha feito antes, que bloqueava `past_due` de imediato.
- 1.4 ainda parcial: pró-rata não existe. Ela precisa de faturas cobradas, então depende do provedor de pagamento.
- 1.5 concluído: trial→active, active→past_due→suspended, regularização, cancelamento, upgrade (troca de plano encerra a assinatura anterior). Downgrade usa o mesmo caminho de troca, mas não tem teste próprio.
- 3.1 ainda aberto: não há cache de entitlements. A decisão está pendente: cache com TTL curto (como o cache de suspensão do edge, de 1 s) ou leitura direta a cada verificação, como está hoje.
- 3.5 concluído: virada de ciclo (contadores começam em zero num novo mês), além dos testes anteriores.
- Testes: 14 em `tests/test_plans.py`.

