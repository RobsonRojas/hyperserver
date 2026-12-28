## Why

Hoje o fluxo "formulário → procuração em Word → assinatura no provedor → PDF na ficha" existe só como uma página pronta do Desmultado, com o modelo Word embutido no HTML (base64) e o formulário escrito à mão. Outros documentos (contrato de serviços, termo LGPD, autorização de imagem, declaração de hipossuficiência, locação, adesão) exigiriam copiar e editar a página inteira.

Além disso, três lacunas aparecem no uso real:

- Os documentos que o visitante anexa na página (CNH, CRLV, QSA) **não chegam ao CRM**: ficam só no navegador, e a ficha guarda apenas os dados digitados.
- Depois da assinatura nada acontece além de guardar o PDF: ninguém é avisado, a etapa da ficha não muda e não há próximo passo.
- Quem não assina fica `pending` para sempre, sem lembrete.

O webhook do ZapSign nunca foi visto chegando em produção (o PDF voltou pela conferência de 10 minutos), e hoje não há como saber por quê: o servidor não registra as entregas recebidas, o painel mostra só o caminho do endereço (sem o domínio) e nada indica ao dono que ele precisa cadastrá-lo no provedor. Por isso o tratamento dos webhooks entra nesta mudança, e as automações precisam nascer ligadas ao **evento de mudança de estado**, venha ele do webhook ou da conferência.

## Changes

- **Modelos de documento por site**: o dono cadastra um modelo Word com `{{CAMPOS}}` e a lista de campos (nome, rótulo, tipo, máscara, obrigatório, pessoa física ou jurídica). A plataforma serve o modelo e um formulário genérico que se monta a partir dele, e entrega uma biblioteca inicial (procuração PF/PJ, contrato de serviços, termo LGPD, uso de imagem, hipossuficiência, locação, adesão).
- **Anexos do visitante no CRM**: a rota de assinatura da página passa a aceitar arquivos anexos (imagem, PDF, Word), valida pelo conteúdo, grava cifrados na ficha e respeita a cota de armazenamento. Eles nunca saem para o provedor.
- **Automações por evento** (`signed`, `refused`, `expired`, lembrete): e-mail ao cliente e ao escritório, mudança da etapa da ficha, chamada a um endereço do dono para o próximo passo e lembrete a quem não assinou. WhatsApp foi adiado para uma mudança futura (depende da escolha do canal e de credenciais do dono); aqui o aviso é só por e-mail.
- **Tratamento dos webhooks**: cada entrega é registrada (sem corpo nem token), o estado é sempre confirmado no provedor, duplicatas e fora de ordem são seguras, o painel mostra a URL completa a cadastrar, o resultado da última entrega, um "testar webhook" e um aviso quando o webhook parece não estar cadastrado. Recusa e expiração passam pelo mesmo caminho da assinatura.
- O fluxo do documento fixo, o botão `data-esign-trigger` e a página atual do Desmultado continuam funcionando.

## Capabilities

### New Capabilities
- `esign-document-templates`: modelos de documento e de formulário customizáveis por site, com biblioteca inicial.
- `esign-webhooks`: recebimento, registro, confirmação e diagnóstico dos webhooks dos provedores.
- `esign-automations`: ações disparadas pela mudança de estado de um pedido de assinatura, e lembretes.

### Modified Capabilities
- `e-signature-button`: a rota do documento da página recebe anexos e os guarda na ficha.
- `transactional-email`: mensagens de assinatura (assinado, recusado, lembrete) com conteúdo mínimo.

## Impact

`edge-host/src/esign_routes.h` (anexos, gancho de eventos, lembretes na conferência), `esign.h`, `crm.h` e `migrations.h` (tabelas de modelos e automações), novo módulo de envio de e-mail e de chamada de saída, `ai-landing-engine/esign.js` e um script de formulário da plataforma, painel do CRM (cadastro de modelos e automações), `docs/traceability.md`, testes de ponta a ponta com o servidor e navegador.
