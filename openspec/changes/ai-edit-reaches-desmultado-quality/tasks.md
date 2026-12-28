## 1. Servidor monta o documento

- [ ] 1.1 Comando de preenchimento no `esign_templates.py` (marcadores trocados e escapados, caixa alta opcional, marcadores partidos em trechos) com testes
- [ ] 1.2 `POST /api/esign/<site>/document` aceita `{template, values}`; o formato com `document` pronto continua igual; teste com a página atual do Desmultado
- [ ] 1.3 Marcador sem valor ligado vira vazio e é listado no retorno de depuração do dono, nunca ao visitante

## 2. Verificação determinística

- [ ] 2.1 Função que confere marcadores, seletores, anexos e botão de envio sobre os arquivos do site
- [ ] 2.2 Rodar a verificação na gravação de qualquer edição de assinatura e recusar sem gravar quando falhar
- [ ] 2.3 Testes: marcador sem campo, seletor inexistente, anexo sem campo, dois botões de envio, tudo certo

## 3. Script da plataforma e atributos

- [ ] 3.1 Atributos `data-esign-bind`, `data-esign-attach`, `data-esign-send` lidos por um script da plataforma (arquivo novo em `PLATFORM_FILES`), sem marcador de chaves duplas no código
- [ ] 3.2 Validação de campos obrigatórios, mensagens por resultado (mesmas cores do Desmultado) e erros `esign_attachment_*`
- [ ] 3.3 Teste de navegador: página com ligações gera o Word esperado, anexa e abre a assinatura

## 4. Leitura de documentos

- [ ] 4.1 Comando `document_reader.py` com os quatro tipos e prompts fixos; saída só com os campos do tipo; CPF e CNPJ conferidos
- [ ] 4.2 Rota pública de leitura (origem do site, aceite do visitante, tipos e tamanho, 429 por visitante, 503 sem IA ou sem orçamento)
- [ ] 4.3 Contabilidade no orçamento de IA; audit com site, tipo, resultado e custo, sem valores
- [ ] 4.4 `data-read-as` no campo de arquivo preenche os campos ligados sem sobrescrever o digitado; aviso de privacidade na página
- [ ] 4.5 Testes com imagens sintéticas e provedor falso (nada de documento real); teste de que log e audit não têm valores
- [ ] 4.6 Ligar e desligar a leitura por site no painel, com o consumo do mês

## 5. Ferramentas do agente

- [ ] 5.1 `outline_file` e `read_lines` (resultado dentro do limite da ferramenta)
- [ ] 5.2 `set_esign_binding`, `set_esign_attachment`, `set_esign_send` e `set_document_reading`, com argumentos fechados e recusa de endereços e de código livre
- [ ] 5.3 Inventário com modelos, marcadores, campos de arquivo e ligações existentes
- [ ] 5.4 Regras do prompt: quando usar cada ferramenta, ordem (modelo→campos→anexos→botão), chamar a verificação antes de responder
- [ ] 5.5 Orçamento da tarefa composta (passos, custo, tempo) configurável e consumo registrado; esgotar não grava nada
- [ ] 5.6 Testes do laço com provedor falso: sequência correta, recusa de seletor inventado, recusa por limite

## 6. Avaliação nível Desmultado

- [ ] 6.1 Escrever pelo menos 12 cenários (PF e PJ, só texto, com anexos, com leitura, pedido ambíguo, pedido sem modelo) a partir da `Desmultado.html` sem assinatura
- [ ] 6.2 Verificador em navegador: campos, Word gerado, anexos no CRM, botão de assinatura
- [ ] 6.3 `run_eval.py`: modos `contract` (CI) e `live` (com chave) para os cenários novos; conjunto determinístico antigo continua como porta
- [ ] 6.4 Rodar live, ajustar prompt e ferramentas até a meta (90% dos cenários, 95% de chamadas corretas, 100% do determinístico) e registrar o resultado e o custo

## 7. Religar a IA

- [ ] 7.1 `LLM_ALLOWED_SITES` para ligar por site; documentar em `ops/DEPLOY.md`
- [ ] 7.2 Em `desmultado-teste-u2`: pedir a procuração a partir de uma página sem assinatura e conferir o resultado real; reverter o teste depois, se o dono pedir
- [ ] 7.3 Ligar para os demais sites só com autorização expressa do dono da plataforma

## 8. Documentação

- [ ] 8.1 `docs/traceability.md` e `ops/DEPLOY.md` (leitura, ligações, orçamento, como rodar a avaliação)
- [ ] 8.2 Painel: o que a IA ligou na página e o consumo da leitura
