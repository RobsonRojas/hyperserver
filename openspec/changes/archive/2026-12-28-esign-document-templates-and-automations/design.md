## Context

- O fluxo da página já funciona em produção só no `desmultado-teste-u2` (rota `POST /api/esign/<domínio>/document`, ZapSign com `base64_docx`). O modelo Word e o formulário estão **dentro do HTML** do Desmultado.
- Os anexos da página (CNH, CRLV, QSA) são lidos no navegador e não vão ao servidor. A ficha já aceita anexos cifrados (`crm::insert_attachment`, `crm_attachments`, cota `site_storage_limit`), usados hoje pelo formulário de leads e pelo PDF assinado.
- Mudança de estado passa por `esign::set_state`, que devolve `Move::Changed` só na primeira vez. Isso vale para o webhook e para `esign_reconcile`, então é o ponto certo para disparar automações sem repetição.
- O link de assinatura (`sign_url`) **não é guardado** em `esign_requests`: só vai na resposta ao visitante. Um lembrete precisa dele.
- O envio de e-mail por SMTP existe só na recuperação de conta (`routes.h`), sem módulo reutilizável. Não existe envio de WhatsApp (`whatsapp-share` é só um link `wa.me`).
- O webhook do ZapSign nunca foi visto chegar em produção; a conferência de 10 minutos é o que fecha o ciclo.

- O manipulador atual (`handle_esign_webhook`) valida o token do caminho, lê o documento do corpo, **consulta o provedor** para confirmar e chama `set_state`. Só registra no audit a entrega negada ou a mudança de estado: uma entrega aceita sem mudança, ou para documento desconhecido (404), não deixa rastro. A plataforma não cadastra o webhook no provedor; o dono precisa fazê-lo, e o painel mostra só `webhook_path`.

## Goals / Non-Goals

**Goals:**
- Criar um novo documento assinável sem editar HTML: modelo Word + lista de campos.
- Os anexos do visitante chegam ao CRM, cifrados, atomicamente com a ficha.
- Automações idempotentes por mudança de estado, com histórico.

**Non-Goals:**
- Preencher o Word no servidor (exigiria descompactar e recompactar o zip em C++; fica no navegador, como hoje).
- Validar outros provedores além do ZapSign, ou suportar Word neles.
- Editor visual de documentos; o dono edita o Word no Word.
- OCR ou leitura dos anexos pela plataforma.
- Gerir contas de WhatsApp Business para o dono.

## Decisions

1. **Preenchimento no navegador, modelo servido pela plataforma.** A página busca `GET /api/esign/<domínio>/template/<id>` e preenche com JSZip como o Desmultado já faz. Alternativa recusada: preencher no servidor, por custo de zip/deflate em C++ e por duplicar a prévia. Contra: o servidor não vê o texto pré-preenchido; por isso continua só validando o arquivo (tipo, tamanho, estrutura) e nunca decidindo permissão pelo conteúdo.
2. **Modelos em tabela própria** `esign_templates (site_domain, id, name, fields_json, docx BLOB, updated_epoch)`, com limite de tamanho por modelo e por site. Biblioteca inicial como arquivos do repositório, copiados para o site (cópia independente).
3. **Formulário genérico como arquivo da plataforma** (`esign-form.js`, ao lado de `esign.js`), excluído do contexto da IA como `esign.js` (`PLATFORM_FILES`). A página do dono só tem um contêiner com `data-esign-template="<id>"`. O Desmultado continua com a página atual; migrá-lo é opcional.
4. **Anexos na mesma requisição** (`attachments` em `/document`), dentro da transação que cria a ficha. Alternativa recusada: envio em duas etapas, que deixaria fichas sem anexo. Limites novos para a rota: no máximo 5 anexos, 8 MB cada e 20 MB no total, tipo conferido por bytes iniciais (JPEG, PNG, PDF, zip do Word). O limite atual de 8 MB do corpo sobe só para essa rota, e continua valendo o limite por IP e por hora.
5. **Automações em tabela** `esign_automations (site_domain, id, event, action, params_json, enabled)` e histórico `esign_automation_runs (request_id, automation_id, ts, outcome)` com chave única `(request_id, automation_id, event)` para garantir execução única. O gancho fica logo depois de `Move::Changed` em `esign_set_state_and_collect` (webhook e conferência), e roda fora da transação do PDF. As ações entram numa fila de tarefas já existente (`jobs.h`), para que um SMTP lento não atrase o webhook.
6. **Etapa por regra de ordem**: apurado na tarefa 1.2, o `status` da ficha é uma lista fixa (`new`, `contacted`, `qualified`, `won`, `lost`, `archived`). Não criei etapas novas. A automação avança a ficha entre `contacted`, `qualified` e `won` (nunca volta, nunca mexe em `lost` nem `archived`) e pode acrescentar uma **etiqueta** livre, como `procuracao-assinada`, que é o que torna a ficha reconhecível. Etapas personalizadas ficam como evolução futura do CRM.
7. **Próximo passo = chamada de saída assinada**, sem dados pessoais no corpo (só IDs); o dono busca os dados pela API do CRM. Segurança: só `https`, resolver o nome e recusar IPs privados/loopback/link-local, sem redirecionamentos, tempo limite de 5 s, corpo máximo, até 5 tentativas com espera crescente. Segredo HMAC por site, cifrado, mostrado uma vez.
8. **Lembretes dentro de `esign_reconcile`** (implementado assim; o descadastro é um link `/api/esign/<site>/unsubscribe.<pedido>.<mac>` com o prefixo público `EDGE_PUBLIC_HOST`, sem checagem de origem porque vem de um e-mail, e o mac é a proteção) (já roda a cada tick), com `reminders_sent` e `last_reminder_epoch` em `esign_requests`. Para o link, guardar `sign_url` **cifrado** em `esign_requests` na criação; pedidos antigos sem link não recebem lembrete. Descadastro por token assinado no link do e-mail.
9. **E-mail**: o `mailer.py` do motor (SMTP por variáveis de ambiente) já existia e é chamado como processo; as automações o reaproveitam, com texto fixo e curto. Falha de envio vai para o histórico e o audit, nunca derruba a assinatura. **Achado em produção:** `/etc/superserver/edge.env` não tem `SMTP_HOST` nem `SMTP_FROM_EMAIL`, então nenhum e-mail sai até o operador configurá-los; o painel avisa isso na seção de automações.
10. **WhatsApp opcional e em fase final**: interface de canal com um adaptador para a API oficial da Meta (WhatsApp Cloud), só com mensagens de modelo aprovado e credenciais do dono, cifradas. Sem credenciais, desligado. Pode ser adiado sem afetar o restante.

11. **Webhooks**: manter o desenho atual (caminho secreto + confirmação no provedor, que já protege contra aviso falso) e acrescentar: (a) registro de toda entrega com resultado, sem corpo; (b) tabela `esign_webhook_stats (site_domain, provider, last_epoch, last_result, count_hour)` para o painel e o aviso, em vez de uma linha de audit por entrega acima do limite; (c) verificação da assinatura do aviso quando o provedor a oferece (conferir na documentação de cada um antes; não afirmar o que não foi confirmado); (d) **Decisão revista na implementação:** a confirmação continua na própria entrega e a resposta é `200`, não `202`. A documentação do ZapSign pede `200` e repete qualquer outra resposta, então `202` causaria repetições; um provedor fora do ar devolve `502` e o ZapSign repete, o que é o desejado, com a conferência periódica como rede de segurança. (e) **Retirado:** o "testar webhook" simulado pelo servidor, porque não prova que o provedor alcança a URL. O sinal confiável é o último aviso recebido e o aviso de webhook ausente.
12. **Aviso de webhook ausente**: calculado no painel a partir de pedidos `pending` antigos e de `last_epoch` vazio, sem nova tarefa em segundo plano.

13. **O que a documentação do ZapSign confirma (tarefa 4.4, lida em 2026-12-28)**: o webhook pode ser criado por API (`POST /api/v1/user/company/webhook/`, com `url`, `type` e `headers` opcionais, e `doc_token` para um só documento) e também no painel (Configurações > Integrações > API ZapSign); a disponibilidade depende do plano. Há eventos `doc_signed`, `doc_refused`, `doc_created`, `doc_deleted` e `email_bounce`; "Todos" no painel não inclui `email_bounce`. Não há assinatura do aviso: a proteção possível é um **cabeçalho secreto** definido em `headers` ao cadastrar. O receptor deve responder `200`; qualquer outra resposta faz o ZapSign repetir (sem contagem nem intervalo documentados). Os campos do corpo de `doc_signed` não constam nas páginas lidas. Consequências: (a) o 404 e o 401 atuais fazem o ZapSign repetir, então um aviso de documento desconhecido deve responder `200` sem efeito; (b) a plataforma pode cadastrar o webhook sozinha, com `doc_token` ou geral e um cabeçalho secreto, o que tira do dono o passo manual (tarefa 5.7 passa a incluir essa opção).

## Risks / Trade-offs

- **Dado pessoal em e-mail e chamada de saída** → conteúdo mínimo por requisito; só IDs na chamada; testes que falham se CPF ou nome aparecerem no corpo.
- **SSRF pela chamada de saída** → validação de destino na gravação **e** na hora do envio (o nome pode mudar), testes com IPs privados e redirecionamento.
- **Anexos aumentam o armazenamento e a superfície de abuso** → cota por site, limite por IP/hora, validação por bytes, nenhum anexo vai ao provedor.
- **Webhook ausente** → as automações dependem de `Move::Changed`, que a conferência também produz; o atraso é de até 10 minutos.
- **Lembrete incomoda ou vira spam** → máximo configurável com teto global, parada automática, descadastro.
- **Modelo Word malformado ou com macros** → aceitar só `.docx` (sem `vbaProject`), conferir a estrutura do zip como na rota atual, e checar que cada `{{CHAVE}}` tem campo.
- **O CI está bloqueado pelo billing**; os testes locais e o deploy manual continuam sendo o caminho até ele voltar.

## Open Questions

- O ZapSign assina os avisos ou oferece um cabeçalho secreto? E há como registrar o webhook por API em vez de pelo painel? A tarefa 4.4 verifica isso na documentação e no sandbox antes de qualquer promessa.

- Qual canal de WhatsApp o dono quer (API oficial da Meta ou um serviço brasileiro)? Muda só a tarefa 6.
- Quais etapas existem hoje no CRM e quem pode criá-las? (tarefa 1.2)
- O dono deve poder editar o texto dos e-mails, ou o texto fixo basta na primeira versão?
