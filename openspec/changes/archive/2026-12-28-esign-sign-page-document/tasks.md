## 1. Verificação com o provedor real

- [x] 1.1 No sandbox do ZapSign, criar um documento com `base64_docx` e com `base64_pdf`; resultado registrado no `design.md` (docx direto funciona; docx em `base64_pdf` fica quebrado)
- [x] 1.2 Caminho do Word decidido: direto ao ZapSign por `base64_docx`

## 2. Rota e validações

- [x] 2.1 `esign_routes.h`: ação `document` tratada antes da checagem do documento fixo; origem, limite por IP, teto por hora por site, token opcional de uso único
- [x] 2.2 Corpo `{signer, consent, document, dados?, t?}`; limite de corpo e de tamanho; tipo pelos primeiros bytes (PDF e Word sem descompactar)
- [x] 2.3 Registro no CRM (`dados` cifrado, consentimento, origem) e `esign_start` com o documento da página; resposta `{sign_url, state}` ou `embed`
- [x] 2.4 `esign.h`: tipo do documento por provedor (`base64_docx` ou `pdf`); `esign_document_type_unsupported` onde não houver suporte, e para o gov.br manual

## 3. Agente de IA

- [x] 3.1 Inventário: `esign.document_endpoint` e `esign.page_posts_document`
- [x] 3.2 Prompt: explicar o marcador `data-esign-trigger` e apontar `WEBHOOK_URL` para o endereço, em vez de "já possui o atributo"
- [x] 3.3 Testes do motor para o inventário e para a mensagem

## 4. Testes

- [x] 4.1 Ponta a ponta com o ZapSign simulado: documento recebido igual ao enviado, `dados` fora do corpo ao provedor, anexo do PDF assinado
- [x] 4.2 Abuso: tamanho, tipo errado, consentimento, origem, teto por hora, token reutilizado, provedor ausente, gov.br
- [x] 4.3 Navegador com a página real do Desmultado e o endereço novo: o botão mostra "Assinar agora" com o link
- [x] 4.4 Higiene de portas e suíte completa (motor 463, assinatura 112, API 109); CI a confirmar

## 5. Produção

- [ ] 5.1 (feito por put-file, não pela IA) Com o dono, no `desmultado-teste-u2`: pedir à IA que aponte `WEBHOOK_URL` para o endereço e acrescente `signer` e `consent` ao envio; preencher a ficha e clicar em "Assinar procuração"
- [ ] 5.2 Conferir no painel do ZapSign sandbox o documento criado e, depois de assinar, o PDF assinado no registro do CRM
