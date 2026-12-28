## 1. Preparação

- [x] 1.1 Medir o que a página do Desmultado envia hoje e quais limites de corpo a rota `/document` aplica (8 MB), para fixar os novos limites de anexo (resultado: o corpo global de 8 MB não cabe Word + fotos; a rota `/document` passa a aceitar até 32 MB, as demais seguem em 8 MB; anexos: até 5, 8 MB cada, 20 MB no total; a página reduz fotos a JPEG de no máximo 1600 px antes de enviar)
- [x] 1.2 Confirmar como o `status` da ficha é validado e listado no CRM, e como representar a ordem das etapas (o `status` da ficha é uma lista fixa (new, contacted, qualified, won, lost, archived); "procuração assinada" é a etiqueta, não uma etapa nova)
- [x] 1.3 Extrair o envio de SMTP da recuperação de conta para um módulo `mailer` reutilizável, sem mudar o comportamento atual (teste de regressão) (o envio por SMTP já era o `mailer.py` do motor, chamado como processo; não foi preciso extrair nada, só reaproveitá-lo)

## 2. Anexos do visitante no CRM

- [x] 2.1 Aceitar `attachments` em `esign_page_document`: quantidade, tamanho, tipo por bytes, cota do site
- [x] 2.2 Gravar ficha e anexos na mesma transação; recusar o pedido inteiro se um anexo falhar
- [x] 2.3 Garantir que nenhum anexo vai ao provedor e que aparecem no CRM para download
- [x] 2.4 Ajustar o `esign.js`/Desmultado-assinatura.html para enviar CNH, CRLV e QSA; testes de ponta a ponta (anexo falso, cota, desistência)

## 3. Modelos de documento

- [x] 3.1 Migração e tabela `esign_templates`; cadastro, listagem, edição e remoção só pelo dono, com audit
- [x] 3.2 Validar o Word do modelo (zip válido, sem macros, sem zip bomb) e cruzar os marcadores com a lista de campos (feito no motor Python: o servidor C++ não tem zlib; também acha marcadores que o Word partiu em vários trechos)
- [x] 3.3 Rota pública `GET /api/esign/<domínio>/template/<id>` com a regra de origem e limites
- [x] 3.4 `esign-form.js`: formulário genérico (campos, máscaras, PF/PJ, prévia, envio, mensagens em destaque) e inclusão no inventário/`PLATFORM_FILES`
- [x] 3.5 Biblioteca inicial: procuração PF/PJ, contrato de serviços, LGPD, uso de imagem, hipossuficiência, locação, adesão; cópia independente para o site
- [x] 3.6 Painel do CRM: cadastro de modelos (envio do Word, campos, prévia)
- [x] 3.7 Teste de ponta a ponta com navegador: um modelo novo vira página que assina (feito com o ZapSign simulado dos testes; o teste no ZapSign real fica para 8.2)

## 4. Automações: base

- [x] 4.1 Tabelas `esign_automations` e `esign_automation_runs` (execução única por pedido, ação e evento)
- [x] 4.2 Gancho após `Move::Changed` (webhook e conferência), com as ações na fila de tarefas e falha isolada (depois da resposta ao provedor no webhook, e dentro da conferência periódica; falha de uma ação não para as outras)
- [x] 4.3 Painel: configurar automações por evento e ver o histórico por pedido

- [x] 4.4 Verificar na documentação e no sandbox do ZapSign: como cadastrar o webhook, se há assinatura ou segredo no aviso, quais eventos existem (assinado, recusado) e se o corpo traz o identificador do documento
- [ ] 4.5 Diagnosticar por que o webhook do `desmultado-teste-u2` não chegou (cadastro no painel do ZapSign, URL alcançável de fora, resposta do servidor) com o registro novo das entregas

## 5. Webhooks

- [x] 5.1 Registrar toda entrega no audit com o resultado (sem corpo nem token), com contagem acima do limite por minuto
- [x] 5.2 Tabela `esign_webhook_stats` e atualização a cada entrega
- [x] 5.3a Responder `200` (e não `404`) a aviso de documento desconhecido ou evento sem efeito, para o ZapSign não repetir (só ZapSign: os outros provedores não foram verificados); manter `401` só para token errado
- [x] 5.3 Manter a confirmação com o provedor na própria entrega e responder `200` (não `202`: o ZapSign repete tudo que não for `200`); se o provedor não responde, a entrega recebe `502` e o ZapSign repete; a conferência periódica segue como rede de segurança
- [x] 5.4 Garantir idempotência e ordem: duplicata responde `200` sem repetir coleta ou automações; `pending` atrasado não desfaz `signed`
- [x] 5.5 Tratar `refused` e `expired` como `signed`: confirmação, audit, automações e parada dos lembretes
- [x] 5.6 Assinatura do aviso: o ZapSign não assina os avisos (conferido na documentação); a proteção é o caminho secreto do endereço mais a confirmação no provedor. Os outros provedores não foram verificados nesta mudança
- [x] 5.7 Painel: último aviso recebido e seu resultado, aviso de webhook ausente (pedidos pendentes há mais de uma hora e nenhum aviso) e cadastro do webhook no ZapSign pela API (só aceita o endereço secreto do próprio site). O botão "testar webhook" foi **retirado**: uma simulação feita pelo próprio servidor não provaria que o ZapSign alcança a URL; o sinal real é o último aviso recebido
- [x] 5.7b Instruções por provedor no painel (hoje só Autentique e Clicksign têm texto; falta ZapSign, D4Sign e DocuSign)
- [x] 5.8 Testes: token errado, aviso falso confirmado como `pending`, duplicata, fora de ordem, provedor fora do ar, inundação de entregas inválidas

## 6. Automações: ações

- [x] 6.1 E-mail ao assinante e ao escritório (assinado e recusado), com conteúdo mínimo e audit do resultado
- [x] 6.2 Mudança de etapa da ficha, sem voltar atrás, com audit da etapa anterior e nova (a etapa só avança entre contatado, qualificado e ganho; perdido e arquivado nunca mudam; mais uma etiqueta livre)
- [x] 6.3 Chamada de saída assinada (HMAC) com validação anti-SSRF na gravação e no envio, sem redirecionamento, com repetições limitadas (três tentativas, e sem repetir quando o receptor responde 4xx)
- [x] 6.4 Guardar o `sign_url` cifrado; lembretes na conferência (intervalo, máximo, parada, descadastro)
- [x] 6.5 Testes: execução única com webhook e conferência juntos, falha de uma ação, nenhum dado pessoal em e-mail ou chamada, IPs privados recusados (o bloqueio de endereços de rede interna usa a mesma checagem do importador de sites; ela fica desligada nos testes locais (modo de laboratório), então a recusa de IP privado não é exercida pelos testes de ponta a ponta)

## 7. WhatsApp (adiado: fora desta mudança, sem implementação; a spec não o promete)

- [ ] 7.1 Definir o canal com o dono e a interface de canal; adaptador com credenciais cifradas e desligado por padrão
- [ ] 7.2 Painel recusa configuração sem credenciais; teste com servidor falso

## 8. Fechamento

- [x] 8.1 Linhas em `docs/traceability.md` e atualização de `ops/DEPLOY.md`
- [ ] 8.2 Teste real no `desmultado-teste-u2`: anexos na ficha, e-mail ao assinar, etapa mudada, chamada de saída, lembrete e entrega de webhook registrada
- [ ] 8.3 Deploy (manual enquanto o CI estiver bloqueado) e verificação em produção
