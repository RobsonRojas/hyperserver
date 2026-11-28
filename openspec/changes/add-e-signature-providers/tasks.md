## 1. Base

- [x] 1.1 Migração: tabelas `esign_providers` (site, provedor, ambiente, credenciais cifradas) e `esign_requests` (site, registro, provedor, external_id, estado, datas)
- [x] 1.2 Cifra das credenciais com a DEK do site, incluindo rotação e apagar o site
- [x] 1.3 Máquina de estados com transições válidas e testes
- [x] 1.4 Contrato de adaptador e cliente HTTPS de saída em C++ (`esign_http.h`) com tempo limite, e simulação para testes

## 2. API

- [x] 2.1 `GET/PUT/DELETE /api/sites/<domínio>/crm/esign`: configuração do provedor (só dono; sem devolver segredo; devolve o caminho secreto do webhook)
- [x] 2.2 Solicitação pelo dono: `POST /api/sites/<domínio>/crm/records/<id>/esign` com PDF em base64 validado (o endpoint público do botão, com token de uso único e limite de taxa, é a 4.0)
- [x] 2.3 Webhook público `POST /api/esign/webhook/<domínio>/<token>`: token secreto por site, estado lido de volta da API do provedor, idempotente
- [x] 2.4 Download do PDF assinado e do relatório como anexos do CRM, com hash e auditoria
- [x] 2.5 Tarefa de reconciliação de pendentes e de anexos que falharam
- [x] 2.6 Exclusão das solicitações junto com o registro (retenção, lote, apagar site)

## 3. Provedores

- [x] 3.1 Adaptador ZapSign (conferido com a documentação oficial e testado contra stub local; falta o sandbox real, na 6.5, e confirmar o host do sandbox, que a documentação não cita)
- [x] 3.2 Adaptador Clicksign (assinador embutido e só webhook; conferido com a documentação e testado contra stub local; falta o sandbox real, na 6.5)
- [x] 3.3 Adaptador D4Sign (quadro embutido; conferido com a documentação e testado contra stub local; falta o sandbox real, na 6.5)
- [x] 3.4 Adaptador Autentique (GraphQL multipart, link de assinatura; conferido com a documentação e testado contra stub local; falta o sandbox real, na 6.5)
- [x] 3.5 Adaptador DocuSign (JWT por dono, assinatura embutida; pergunta aberta resolvida na decisão 15; testado contra stub local; falta o sandbox real, na 6.5)
- [x] 3.6 Adaptador gov.br manual com upload e checagem de assinatura digital (conferência estrutural, decisão 16; testado ponta a ponta no navegador)

## 4. Botão

- [x] 4.0 Endpoint público do botão (`GET .../token`, `POST /api/esign/<domínio>/request`): token de uso único, limite por IP e por site, consentimento, registro "esign" no CRM; o PDF é o documento fixo do site, enviado pelo dono (`PUT /crm/esign/document`)
- [x] 4.1 Componente HTML/JS padronizado em `site_render`, com estados de carregamento, erro e indisponível
- [x] 4.2 Inserção em páginas e no template `triagem`
- [x] 4.3 Teste em navegador real: clique, duplo clique, falha e sem JavaScript

## 5. Painel

- [x] 5.1 Tela de escolha do provedor e das credenciais em `#/crm`
- [x] 5.2 Lista de solicitações com estado e anexos assinados

## 6. Fechamento

- [x] 6.1 Testes de integração com provedor simulado (criação, webhook válido e forjado, repetido, falha), cobrindo o ZapSign; cada provedor novo repete a bateria
- [x] 6.2 Teste de que nenhum segredo aparece em respostas, logs ou auditoria
- [x] 6.3 Documentar em `.env.example`, `ops/DEPLOY.md` e `README.md` (URL pública do webhook)
- [x] 6.4 Linhas em `docs/traceability.md` (requisitos implementados; o do gov.br manual entra com a 3.6)
- [ ] 6.5 Validar com sandbox real de cada provedor
