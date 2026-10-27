# Tasks: add-billing-and-reseller

## 1. Modelo de planos e assinaturas

- [x] 1.1 Migrações: `plans`, `plan_versions`, `subscriptions`, `invoices`, `payments`, `billing_events`, `usage_counters`, `entitlements_snapshot` e hierarquia de contas (`type`, `parent_account_id`)
- [x] 1.2 Backfill de contas existentes como `direct` no plano interno `legacy` sem cobrança
- [ ] 1.3 Implementar catálogo de planos versionados e API administrativa de publicação
- [ ] 1.4 Implementar máquina de estados da assinatura (`trialing|active|past_due|suspended|canceled`) com períodos, pró-rata e carência
- [ ] 1.5 Testes de ciclo de vida: trial→active, upgrade/downgrade, falha→past_due→suspended, regularização e cancelamento

## 2. Pagamentos e webhooks

- [ ] 2.1 Definir interface `PaymentProvider` e implementar adaptador Stripe (checkout de cartão e cobrança Pix)
- [ ] 2.2 Implementar criação de cobrança/checkout server-side, sem receber ou armazenar dados de cartão
- [ ] 2.3 Implementar endpoint de webhook com verificação de assinatura, gravação idempotente por `provider_event_id` e processamento transacional
- [ ] 2.4 Implementar convergência por estado autoritativo do PSP e job de reconciliação periódico
- [ ] 2.5 Tratar Pix expirado, estorno e pagamento duplicado sem cobrar duas vezes o mesmo período
- [ ] 2.6 Testes com eventos duplicados, fora de ordem, assinatura inválida e PSP indisponível

## 3. Entitlements e uso

- [ ] 3.1 Calcular `entitlements_snapshot` por conta e cachear com invalidação por evento/versão
- [ ] 3.2 Implementar verificação server-side de limites em criação de site, domínio, customização de IA e formulários, com `403 plan_limit_reached` e `402` para conta suspensa
- [ ] 3.3 Implementar contadores de uso por ciclo e reset no início do ciclo
- [ ] 3.4 Implementar aviso ao cruzar o limiar e modo observação (`BILLING_ENFORCEMENT=observe`)
- [ ] 3.5 Testes: limite bloqueia, aviso antecede bloqueio, reset de ciclo, feature desabilitada e conta `legacy`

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

