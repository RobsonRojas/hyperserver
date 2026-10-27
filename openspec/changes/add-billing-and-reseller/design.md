# Design: add-billing-and-reseller

## Context

O edge é C++/SQLite, multi-tenant, com RBAC admin/user e sem qualquer entidade financeira. O mercado-alvo é brasileiro (Pix é obrigatório na prática) e o produto precisa cobrar sem aumentar o escopo PCI. A análise pede billing antes de vendas sérias (B1/O4) e o modelo de revenda como canal (O3). Ver `proposal.md`.

## Goals / Non-Goals

**Goals:**
- Cobrar por assinatura com cartão e Pix, com estado financeiro consistente e auditável.
- Aplicar limites de plano no servidor, com aviso antes do bloqueio.
- Permitir que agências gerenciem e paguem sub-contas com marca própria.
- Reduzir o escopo PCI usando fluxo hospedado pelo provedor.

**Non-Goals:**
- Motor fiscal/nota fiscal eletrônica e cálculo de impostos.
- Multimoeda (BRL inicialmente) e múltiplos PSPs simultâneos.
- Revenue share/split automático entre agência e plataforma.
- E-commerce dos sites dos clientes.
- Cobrança por uso pós-pago complexa (overage é política simples por plano).

## Decisions

### D1 — Um PSP (Stripe) atrás de uma interface de provedor
`PaymentProvider` com operações de checkout, assinatura, cobrança Pix, estorno e verificação de webhook. Cartão via Checkout hospedado; Pix via `PaymentIntent` com método Pix (QR/copia-e-cola com expiração). A interface isola o PSP para permitir troca/segundo provedor sem tocar no domínio.
- *Alternativas:* (a) Stripe + PSP local (Pagar.me/Mercado Pago) — mais cobertura, duas conciliações e dois webhooks no MVP; (b) apenas PSP local — pior cartão internacional e assinatura recorrente; (c) checkout próprio — aumenta drasticamente o escopo PCI.
- O PSP é a fonte da verdade do pagamento; o banco local guarda o espelho necessário para entitlements e auditoria.

### D2 — Modelo de dados com valores em unidade mínima e planos versionados
Tabelas: `plans`, `plan_versions` (limites e features imutáveis após publicação), `subscriptions` (conta, plano/versão, estado, período, `provider_subscription_id`), `invoices`, `payments`, `billing_events` (evento bruto + `provider_event_id` único), `usage_counters` (conta, métrica, ciclo) e `entitlements_snapshot`. Dinheiro em inteiro (centavos) + moeda; períodos em UTC.
- *Por que versão imutável:* mudar limites de um plano não pode alterar retroativamente o que um assinante comprou; upgrades criam nova assinatura de versão.

### D3 — Webhooks idempotentes e convergência por estado autoritativo
Verificar assinatura do PSP, gravar o evento bruto com `provider_event_id` único **antes** de processar, processar em transação e marcar como aplicado. Eventos duplicados são descartados. Em conflito/ordem invertida, o handler busca o estado atual da assinatura no PSP e converge para ele, em vez de aplicar deltas cegos. Job de reconciliação periódico compara assinaturas ativas com o PSP e corrige divergências.
- *Alternativas:* (a) aplicar eventos na ordem de chegada — quebra com reentrega; (b) confiar só no retorno síncrono do checkout — perde Pix e renovações.

### D4 — Entitlements no servidor com cache invalidável
`entitlements_snapshot` é calculado a partir da assinatura ativa + overrides administrativos; o edge mantém cache em memória por conta, invalidado por webhook/versão. Cada operação limitada (criar site, domínio, customização de IA, formulário) consulta o snapshot e os contadores do ciclo; ao ultrapassar o hard limit, responde `403` com `code=plan_limit_reached` e link de upgrade; conta `past_due/suspended` recebe `402` nas operações pagas. A UI apenas reflete o que o servidor decide.
- *Alternativas:* (a) checar no frontend — trivialmente burlável; (b) consultar o PSP por request — latência e indisponibilidade; (c) sem cache — custo desnecessário.

### D5 — Agência como conta pai com escopo de acesso
`accounts` ganha `type` (`direct|agency|sub`) e `parent_account_id`; papéis `agency_admin` e `agency_member`; tabela `delegations` (usuário da agência → sub-conta, escopo). Toda consulta aplica o escopo da conta; a agência só vê suas sub-contas. Branding em `agency_branding` (logo, cores, domínio do painel) com validação de tipo/tamanho. Faturamento consolidado usa `billing_account_id` apontando para a agência; a suspensão por inadimplência atinge apenas as sub-contas cobertas pela fatura.
- *Alternativas:* (a) sub-contas como usuários do mesmo tenant — perde isolamento e limite por cliente; (b) organizações genéricas — mais flexível, porém mais complexo do que o canal de agência exige.

### D6 — Portal: Stripe Customer Portal + telas próprias
Métodos de pagamento, faturas e recibos usam o Customer Portal hospedado (fora do escopo PCI); planos, uso, upgrade/downgrade e regularização entram nas telas da plataforma, chamando a API e refletindo o estado do PSP. Nenhum dado de cartão transita ou é armazenado; exibimos apenas bandeira e últimos quatro dígitos fornecidos pelo PSP.

### D7 — Inadimplência e carência
Renovação falha → `past_due` com carência configurável (default 7 dias) e notificações; ao fim da carência → `suspended` (operações pagas bloqueadas, sites continuam no ar por um período de tolerância configurável antes de suspensão de serving). Pagamento regulariza e reativa automaticamente. Cancelamento mantém acesso até o fim do período pago.

## Risks / Trade-offs

- [Webhook perdido deixa estado divergente] → reconciliação periódica com o PSP e processamento idempotente.
- [Pix expira antes do pagamento] → nova cobrança gerada com novo QR; estado permanece `past_due` até confirmação.
- [Cache de entitlements desatualizado] → invalidação por evento + TTL curto; operações críticas releem o snapshot se o cache estiver marcado stale.
- [Migração de plano/versão afeta assinantes] → versões imutáveis; upgrades explícitos com pró-rata.
- [Agência inadimplente suspende clientes indevidamente] → suspensão escopada à fatura e aviso prévio; offboarding transfere responsabilidade.
- [Escopo fiscal ausente] → documentar que emissão de nota fiscal é processo externo nesta fase.
- [Dados financeiros e LGPD] → retenção definida, acesso restrito, PII mínima e subprocessador (PSP) na lista pública.

## Migration Plan

1. Migrações aditivas de planos/assinaturas/uso/eventos e `account` hierárquico; backfill de contas existentes como `direct` em um plano interno `legacy` sem cobrança.
2. Integrar PSP em sandbox; validar cartão, Pix, webhooks duplicados/fora de ordem e reconciliação.
3. Ativar entitlements em modo observação (só mede e avisa) por um ciclo; depois enforce.
4. Liberar portal e checkout; migrar contas internas para o plano real.
5. Habilitar agências após validar isolamento e faturamento consolidado.
- **Rollback:** flag `BILLING_ENFORCEMENT=observe`; contas `legacy` sem cobrança; nenhuma migração destrutiva.
