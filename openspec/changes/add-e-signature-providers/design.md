## Context

Ver `proposal.md`. O CRM do site já cifra registros e anexos com a DEK do site (`crm.h`), valida upload e tem trilha de auditoria encadeada. O motor de sites (`ai-landing-engine`) gera páginas estáticas, então o botão precisa de uma rota dinâmica no edge para criar solicitações. As APIs dos provedores diferem em autenticação, formato do documento e webhooks.

## Goals / Non-Goals

**Goals:**
- Um contrato único de adaptador, para trocar de provedor sem mudar páginas, botão ou CRM.
- Segredos nunca no navegador, no repositório ou nos logs.
- Seguir o padrão existente de anexos, cota, auditoria e exclusão.

**Non-Goals:**
- Gerar o PDF da procuração (outra change).
- Assinatura qualificada própria ou e-Notariado.
- Cobrança ou contratação de provedores.

## Decisions

1. **Adaptadores em C++, dentro do edge.** Cada adaptador é código C++ (`esign.h`, `esign_http.h`, `core/esign_provider.h`) que chama a API do provedor por HTTPS e devolve o resultado ao código das rotas. O cliente HTTP reaproveita as defesas do `import_fetch.h` (endereço verificado antes de conectar, sem segunda resolução de DNS, certificado verificado) e acrescenta o que uma chamada de provedor precisa: método e corpo, cabeçalho `Authorization`, respostas de até 20 MB e nenhum redirecionamento. As credenciais decifradas nunca saem do processo do edge. Os erros são frases fixas, sem corpo de resposta, cabeçalho ou credencial. Uma primeira versão usou um cliente Python chamado por processo (como o Stripe); foi trocada por C++ para manter o segredo no processo e evitar o custo de abrir um interpretador por chamada. Contrato: `create(pdf, signer) → {external_id, sign_url}`, `status(external_id) → state`, `fetch(external_id) → {pdf}` e `parse-webhook(body) → external_id`, sem rede. Os pontos puros (mapa de estados, leitura do webhook) ficam em `core/esign_provider.h`, com teste unitário.
2. **Autenticidade do webhook.** O corpo do webhook é só uma dica de qual documento mudou (`parse-webhook`); o estado vem sempre de `status`, consultado na API do provedor com as credenciais do site. Onde o provedor também assina o evento, verificar o HMAC antes. Nunca confiar no corpo do webhook sozinho.
3. **Credenciais**: JSON cifrado com a DEK do site (AAD `esign:<site>`), na mesma rotação de chave do CRM. Alternativa: variáveis de ambiente globais, descartada porque cada dono tem a sua conta.
4. **Botão**: HTML estático fixo mais um script pequeno. Ele chama `POST /esign/<domínio>/request` e abre o `sign_url` devolvido. Token de uso único por clique, para impedir duplicidade e abuso; limite de taxa por IP.
5. **Solicitação ligada ao registro do CRM.** Reaproveita `crm_attachments` para o PDF assinado e o relatório (`kind` novo `signed` e `evidence`), então cota, download protegido e exclusão já valem.
6. **gov.br manual**: o adaptador devolve a URL do Assinador gov.br e aceita o PDF de volta por upload. A conferência verifica que o PDF tem assinatura digital (dicionário `/Sig`, `ByteRange`); a verificação criptográfica completa fica para depois, e o estado deixa isso explícito.
7. **Máquina de estados** em uma única função de transição, usada por webhook, polling de reconciliação e upload gov.br. Estados finais não mudam.
8. **Reconciliação**: tarefa periódica consulta solicitações pendentes há mais de N minutos, para cobrir webhook perdido, e baixa anexos pendentes.

9. **Documento fixo por site (opção 1).** O dono envia um PDF; o botão sempre assina esse modelo. O PDF fica cifrado em `esign_documents`. Gerar o PDF a partir dos dados do formulário fica para outra change.
10. **Registro do visitante.** O botão cria um registro no CRM com `form_id` "esign" (nome, e-mail e o consentimento), para que o PDF assinado tenha onde ficar anexado e o dono veja quem pediu. O painel dá a esse registro uma definição de campos própria.
11. **Defesas do endpoint público.** Origem do próprio site, token de uso único (HMAC com `DEPLOY_SECRET`, lembrado em `crm_recent`), limite por IP do roteador e teto por site por hora (`ESIGN_SITE_HOURLY`, padrão 30), porque cada pedido gasta a cota do provedor do dono.

12. **Clicksign (API v3): assinador embutido e só webhook.** A API não devolve link de assinatura (fatos lidos em developers.clicksign.com): o signatário assina no *widget embutido*, que precisa só do id do signatário, com o requisito de autenticação `embedded_signature`. A resposta de `create` ganha `embed` (`provider`, `signer_id`, `endpoint`) no lugar de `sign_url`; o `esign.js` valida o provedor, o formato do id e o host contra uma lista fixa e carrega o script de um endereço **fixo no código**, nunca vindo da resposta. A CSP das páginas de site passa a permitir o CDN do widget (`script-src`) e os hosts do app (`frame-src`); a política é por plataforma, não por site, então o alargamento vale para todos os sites (só esses dois hosts, e só são usados onde o dono escolheu o Clicksign). O webhook cita o *documento* (`document.key`), não o envelope, e o estado está no envelope: a solicitação guarda `<documento>.<envelope>` e o webhook acha a linha por prefixo (`LIKE`, só com UUID validado). A documentação **proíbe consultar documentos periodicamente sem permissão do suporte**: a reconciliação ignora solicitações pendentes do Clicksign (só webhook), e o painel orienta cadastrar o webhook com todos os eventos (os nomes dos eventos não estão na documentação lida, e o estado é sempre relido). Um envelope também fecha no prazo com as assinaturas coletadas (talvez nenhuma), então "closed" só vale como assinado quando existe arquivo assinado. O nome do signatário precisa ter ao menos duas palavras (regra do Clicksign). Hipóteses a validar no sandbox (6.5): host de produção (`app.clicksign.com`), se o link do arquivo assinado exige credencial, a conta ter a API de Envelopes liberada (senão 503) e `embedded_signature` disponível na conta.
13. **D4Sign (API v1): quadro embutido, credenciais na URL, webhook em form-data.** O D4Sign autentica com `tokenAPI` (e `cryptKey`, se a conta exigir) **na query string**: a URL com credenciais nunca vai para erro ou log (os erros do adaptador são frases fixas) e o teste procura as duas credenciais no log do edge. O PDF vai para um *cofre* que o dono informa (`safe_uuid`, validado como UUID e guardado cifrado junto do token; credenciais desconhecidas são recusadas). O fluxo é `uploadbinary` → `createlist` (autenticação `embed_methodauth: email`, `skipemail`, `foreign: "1"` para não pedir CPF, porque o botão coleta só nome e e-mail) → `sendtosigner` (`skip_email`), e o visitante assina no quadro `host/embed/viewblob/<documento>?email=..&display_name=..`, que a página monta sozinha (host de uma lista fixa, UUID validado, nome e e-mail vêm do formulário, não do servidor) e que avisa o fim por `postMessage` (`signed` / `wrong-data`; só se aceita a origem do quadro, e a mensagem é conveniência, não prova). A CSP ganha só `frame-src` dos dois hosts. O webhook chega em **form-data** (`uuid`, `type_post`); a rota deixou de exigir JSON nesse caminho e `webhook_fields` lê JSON, urlencoded ou multipart. Não há HMAC documentado: vale o segredo no caminho, e o estado vem sempre de `GET /documents/<uuid>` (`statusId` 4 = finalizado, 6 = cancelado; o resto fica pendente). O D4Sign **não proíbe** consulta, então a reconciliação o consulta normalmente. Hipóteses a validar no sandbox (6.5): o host do quadro no sandbox (`sandbox.d4sign.com.br`), se o quadro funciona com `foreign: "1"` e sem CPF, se `Permissions-Policy: geolocation=()` das páginas atrapalha o quadro (ele pede `geolocation`), e se o link do `download` vale sem credencial.

## Risks / Trade-offs

- [APIs mudam ou divergem da documentação] → Adaptadores isolados, com cliente HTTP simulado nos testes e sandbox de cada provedor na validação manual.
- [Webhook forjado] → Decisão 2.
- [Vazamento de credencial] → Cifra, ausência em respostas e logs, teste que procura o segredo nas saídas.
- [Dados pessoais no PDF (CPF, RG)] → Mesmo tratamento cifrado dos anexos; sem cópia em logs; retenção do registro.
- [Seis adaptadores é muito para uma entrega] → Entregar ZapSign primeiro e o contrato validado por ele; os demais seguem o mesmo contrato, um por vez.
- [Chamada ao provedor bloqueia o edge] → Tempo limite curto e execução fora da thread principal de requisições.

## Migration Plan

Nova migração só adiciona tabelas. Sem provedor configurado nada muda nos sites existentes. Reverter é desligar o provedor e remover o botão das páginas.

## Open Questions

- Qual formato o DocuSign aceita para documentos sem conta de empresa (OAuth JWT ou código de autorização)? Pode ser decidido ao implementar esse adaptador, sem mudar o contrato.
