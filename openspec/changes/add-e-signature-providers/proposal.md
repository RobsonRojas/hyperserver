## Why

Clientes da plataforma precisam colher assinaturas com validade jurídica (por exemplo, procurações) a partir dos seus sites. Cada cliente já tem ou prefere um provedor diferente (ZapSign, Clicksign, D4Sign, Autentique, DocuSign, gov.br), e implementar assinatura própria não teria validade jurídica. A plataforma já guarda registros e anexos cifrados no CRM (`add-two-screen-intake-template`), então falta ligar esses registros a um provedor de assinatura.

## Changes

- **Módulo de provedores de assinatura**: interface única com adaptadores para ZapSign, Clicksign, D4Sign, Autentique, DocuSign e gov.br. Cada adaptador cria o documento, devolve o link de assinatura e traduz o estado do provedor.
- **Escolha pelo dono do site**: o dono seleciona o provedor do site no painel e informa as credenciais (token de API, ambiente sandbox ou produção). As credenciais ficam cifradas com a chave do site e nunca voltam para o navegador.
- **Botão padronizado "Assinar documento"**: um componente único, igual para todos os provedores, que abre o assinador do provedor escolhido (link ou janela). Pode ser inserido em páginas dos sites, em especial nas do template `triagem`.
- **Ciclo de assinatura no CRM**: cada solicitação vira um registro com estado (pendente, assinado, recusado, expirado, erro). O webhook do provedor atualiza o estado; ao concluir, o PDF assinado e o relatório de evidências são baixados e guardados como anexos cifrados, com hash e entrada na auditoria.
- **gov.br em modo manual**: a API de assinatura do gov.br é restrita a convênio. O adaptador gov.br abre o Assinador gov.br (ITI) e recebe o PDF assinado de volta por upload, com conferência de assinatura. Não há webhook nesse modo.
- Fora do escopo: geração do PDF da procuração a partir de modelo, assinatura qualificada própria, e-Notariado.

## Capabilities

### New Capabilities
- `e-signature-providers`: configuração de provedor por site, adaptadores, solicitações de assinatura, webhook, estados e guarda do documento assinado.
- `e-signature-button`: botão padronizado que abre o assinador do provedor escolhido.

### Modified Capabilities
<!-- Nenhuma: os specs do CRM ainda estão em changes não sincronizadas. -->

## Impact

- `edge-host`: nova migração (provedor por site, solicitações de assinatura), rotas de solicitação e de webhook em `crm_routes.h` ou arquivo novo, cifra de credenciais em `crm.h`.
- `ai-landing-engine`: componente do botão e inserção em `site_render` e no template `triagem`; cliente HTTP dos provedores.
- `admin-panel`: tela de configuração do provedor e lista de solicitações dentro de `#/crm`.
- `.env.example`, `ops/DEPLOY.md`: URL pública do webhook.
- Dependências externas pagas (exceto gov.br manual). Nenhuma contratação é feita pelo projeto; cada dono usa a própria conta.
- Superfície nova: webhooks anônimos (exigem verificação de autenticidade) e credenciais de terceiros guardadas.
