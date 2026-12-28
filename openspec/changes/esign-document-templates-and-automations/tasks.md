## 1. Preparação

- [ ] 1.1 Medir o que a página do Desmultado envia hoje e quais limites de corpo a rota `/document` aplica (8 MB), para fixar os novos limites de anexo
- [ ] 1.2 Confirmar como o `status` da ficha é validado e listado no CRM, e como representar a ordem das etapas
- [ ] 1.3 Extrair o envio de SMTP da recuperação de conta para um módulo `mailer` reutilizável, sem mudar o comportamento atual (teste de regressão)

## 2. Anexos do visitante no CRM

- [ ] 2.1 Aceitar `attachments` em `esign_page_document`: quantidade, tamanho, tipo por bytes, cota do site
- [ ] 2.2 Gravar ficha e anexos na mesma transação; recusar o pedido inteiro se um anexo falhar
- [ ] 2.3 Garantir que nenhum anexo vai ao provedor e que aparecem no CRM para download
- [ ] 2.4 Ajustar o `esign.js`/Desmultado-assinatura.html para enviar CNH, CRLV e QSA; testes de ponta a ponta (anexo falso, cota, desistência)

## 3. Modelos de documento

- [ ] 3.1 Migração e tabela `esign_templates`; cadastro, listagem, edição e remoção só pelo dono, com audit
- [ ] 3.2 Validar o Word do modelo (zip válido, sem macros) e cruzar `{{CHAVES}}` com a lista de campos
- [ ] 3.3 Rota pública `GET /api/esign/<domínio>/template/<id>` com a regra de origem e limites
- [ ] 3.4 `esign-form.js`: formulário genérico (campos, máscaras, PF/PJ, prévia, envio, mensagens em destaque) e inclusão no inventário/`PLATFORM_FILES`
- [ ] 3.5 Biblioteca inicial: procuração PF/PJ, contrato de serviços, LGPD, uso de imagem, hipossuficiência, locação, adesão; cópia independente para o site
- [ ] 3.6 Painel do CRM: cadastro de modelos (envio do Word, campos, prévia)
- [ ] 3.7 Teste de ponta a ponta com navegador: um modelo novo vira página que assina (ZapSign sandbox)

## 4. Automações: base

- [ ] 4.1 Tabelas `esign_automations` e `esign_automation_runs` (execução única por pedido, ação e evento)
- [ ] 4.2 Gancho após `Move::Changed` (webhook e conferência), com as ações na fila de tarefas e falha isolada
- [ ] 4.3 Painel: configurar automações por evento e ver o histórico por pedido

## 5. Automações: ações

- [ ] 5.1 E-mail ao assinante e ao escritório (assinado e recusado), com conteúdo mínimo e audit do resultado
- [ ] 5.2 Mudança de etapa da ficha, sem voltar atrás, com audit da etapa anterior e nova
- [ ] 5.3 Chamada de saída assinada (HMAC) com validação anti-SSRF na gravação e no envio, sem redirecionamento, com repetições limitadas
- [ ] 5.4 Guardar o `sign_url` cifrado; lembretes na conferência (intervalo, máximo, parada, descadastro)
- [ ] 5.5 Testes: execução única com webhook e conferência juntos, falha de uma ação, nenhum dado pessoal em e-mail ou chamada, IPs privados recusados

## 6. WhatsApp (opcional)

- [ ] 6.1 Definir o canal com o dono e a interface de canal; adaptador com credenciais cifradas e desligado por padrão
- [ ] 6.2 Painel recusa configuração sem credenciais; teste com servidor falso

## 7. Fechamento

- [ ] 7.1 Linhas em `docs/traceability.md` e atualização de `ops/DEPLOY.md`
- [ ] 7.2 Teste real no `desmultado-teste-u2`: anexos na ficha, e-mail ao assinar, etapa mudada, chamada de saída e lembrete
- [ ] 7.3 Deploy (manual enquanto o CI estiver bloqueado) e verificação em produção
