# Proposal: add-billing-and-reseller

## Why

A plataforma não tem como faturar: não existe plano, cobrança, limite por plano nem portal do cliente (risco B1, oportunidade O4). Sem isso, qualquer tração de vendas vira operação manual e o produto não se paga. Ao mesmo tempo, o multi-tenant e o RBAC já prontos permitem o modelo de revenda para agências (O3), que é o caminho de distribuição com melhor margem para um player pequeno. Billing e revenda compartilham o mesmo modelo de conta/limites, por isso entram juntos.

## What Changes

- **Planos e entitlements**: catálogo de planos com limites (sites, domínios customizados, bandwidth mensal, storage, customizações por IA, formulários/leads) e flags de feature; aplicação de limite soft (aviso) e hard (bloqueio) com mensagens claras.
- **Assinaturas**: trial, ativa, inadimplente (`past_due`), suspensa e cancelada; upgrade/downgrade com pró-rata; período de carência; cancelamento ao fim do ciclo.
- **Pagamentos**: Stripe para cartão e Pix para o mercado brasileiro, com webhooks idempotentes, conciliação, estorno e recibos; dados de cartão nunca tocam o servidor (tokenização no PSP).
- **Portal do cliente**: faturas, método de pagamento, uso do ciclo, mudança de plano e regularização de pagamento.
- **Revenda/white-label**: conta de agência com sub-contas, convite e gestão delegada de sites, marca própria (logo/cores/domínio do painel) e faturamento consolidado das sub-contas.
- **Cobrança e limites auditáveis**: toda mudança de estado financeiro é registrada; limites são verificados no servidor, não só na UI.

## Capabilities

### New Capabilities

- `billing`: planos, assinaturas, cobrança Stripe/Pix, webhooks idempotentes, entitlements/limites, portal do cliente e histórico financeiro.
- `reseller-accounts`: conta de agência, sub-contas, gestão delegada, marca white-label e faturamento consolidado.

### Modified Capabilities

- `sites-management`: criação e manutenção de sites passam a respeitar os limites e entitlements do plano vigente.

## Impact

- **API**: novos endpoints de planos, assinatura, portal, webhooks e administração de sub-contas; verificação de entitlement nas rotas existentes de sites/domínios/IA.
- **Banco**: tabelas de planos, assinaturas, eventos de cobrança, faturas, uso e vínculo agência→sub-conta.
- **UI**: telas de planos/checkout, portal de cobrança, painel da agência e indicadores de uso.
- **Dependências**: SDK/API do Stripe e provedor Pix (ex.: Stripe BR ou PSP local), configuração por ambiente; modo sandbox para desenvolvimento.
- **Conformidade**: trilha de auditoria financeira, retenção de dados de cobrança e lista de subprocessadores atualizada.
- **Fora de escopo**: e-commerce dos sites dos clientes, nota fiscal eletrônica e revenue share complexo entre agência e plataforma.
