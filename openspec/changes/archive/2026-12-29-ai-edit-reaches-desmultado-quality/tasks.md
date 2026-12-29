## 1. Servidor monta o documento

- [x] 1.1 Comando de preenchimento no `esign_templates.py` (marcadores trocados e escapados, caixa alta opcional, marcadores partidos em trechos) com testes
- [x] 1.2 `POST /api/esign/<site>/document` aceita `{template, values}`; o formato com `document` pronto continua igual; teste com a página atual do Desmultado
- [x] 1.3 Marcador sem valor ligado vira vazio e é listado no retorno de depuração do dono, nunca ao visitante

## 2. Verificação determinística

- [x] 2.1 Função que confere marcadores, seletores, anexos e botão de envio sobre os arquivos do site
- [x] 2.2 Rodar a verificação na gravação de qualquer edição de assinatura e recusar sem gravar quando falhar
- [x] 2.3 Testes: marcador sem campo, seletor inexistente, anexo sem campo, dois botões de envio, tudo certo

## 3. Script da plataforma e atributos

- [x] 3.1 Atributos `data-esign-bind`, `data-esign-attach`, `data-esign-send` lidos por um script da plataforma (arquivo novo em `PLATFORM_FILES`), sem marcador de chaves duplas no código
- [x] 3.2 Validação de campos obrigatórios, mensagens por resultado (mesmas cores do Desmultado) e erros `esign_attachment_*`
- [x] 3.3 Teste de navegador: página com ligações gera o Word esperado, anexa e abre a assinatura

## 4. Leitura de documentos

- [x] 4.1 Comando `document_reader.py` com os quatro tipos e prompts fixos; saída só com os campos do tipo; CPF e CNPJ conferidos
- [x] 4.2 Rota pública de leitura (origem do site, aceite do visitante, tipos e tamanho, 429 por visitante, 503 sem IA ou sem orçamento)
- [x] 4.3 Contabilidade no orçamento de IA; audit com site, tipo, resultado e custo, sem valores
- [x] 4.4 `data-read-as` no campo de arquivo preenche os campos ligados sem sobrescrever o digitado; aviso de privacidade na página
- [x] 4.5 Testes com imagens sintéticas e provedor falso (nada de documento real); teste de que log e audit não têm valores
- [x] 4.6 Ligar e desligar a leitura por site no painel, com o consumo do mês

## 5. Ferramentas do agente

- [x] 5.1 `outline_file` e `read_lines` (resultado dentro do limite da ferramenta)
- [x] 5.2 `set_esign_binding`, `set_esign_attachment`, `set_esign_send` e `set_document_reading`, com argumentos fechados e recusa de endereços e de código livre
- [x] 5.3 Inventário com modelos, marcadores, campos de arquivo e ligações existentes
- [x] 5.4 Regras do prompt: quando usar cada ferramenta, ordem (modelo→campos→anexos→botão), chamar a verificação antes de responder
- [x] 5.5 Orçamento da tarefa composta (passos, custo, tempo) configurável e consumo registrado; esgotar não grava nada
- [x] 5.6 Testes do laço com provedor falso: sequência correta, recusa de seletor inventado, recusa por limite

## 6. Avaliação nível Desmultado

- [x] 6.1 Escrever pelo menos 12 cenários (PF e PJ, só texto, com anexos, com leitura, pedido ambíguo, pedido sem modelo) a partir da `Desmultado.html` sem assinatura
- [x] 6.2 Verificador em navegador: campos, Word gerado, anexos no CRM, botão de assinatura
- [x] 6.3 `run_eval.py`: modos `contract` (CI) e `live` (com chave) para os cenários novos; conjunto determinístico antigo continua como porta
- [x] 6.4 Rodar live, ajustar prompt e ferramentas até a meta e registrar o resultado e o custo. **Resultado (2026-12-29, 13 cenários que rodam sem a `Desmultado.html`):** Gemini `gemini-3.5-flash-lite` (o do `edge.env`) 12 de 13 (92%), US$ 0,03 a 0,05 por cenário, 7 a 18 passos; Claude `claude-haiku-4-5` 12 de 13 (92%), US$ 0,15 a 0,23 por cenário, 8 a 17 passos. As páginas de ambos foram conferidas no Chrome (Word, anexos, envio). Ajustes feitos: tempo de 45 s por turno do laço (Haiku estourava 10 s), o modelo que para de falar sem chamar `finish` é lembrado, regra do prompt para site sem modelo e para endereço externo, espera de 65 s num 429 por minuto. Pendente: `w13` (endereço externo) no Haiku acerta 2 de 3 execuções (na terceira pergunta ao dono em vez de ligar); a meta de 95% de chamadas certas do conjunto geral (`--mode live`) não foi medida; o cenário da `Desmultado.html` real não rodou (arquivo fora do repositório).

## 7. Religar a IA

- [x] 7.1 `LLM_ALLOWED_SITES` para ligar por site; documentar em `ops/DEPLOY.md`
- [x] 7.2 Em `desmultado-teste-u2` (2026-12-29, pela rota real do admin, no servidor): a página `Desmultado.html` sem assinatura foi publicada no site de teste, o modelo "Procuração (pessoa física)" foi copiado e a IA recebeu o pedido do dono. Resultado com `claude-haiku-4-5`: 24 passos, US$ 0,51, 15 alterações; a ligação fechou (`verify` sem pendências): 8 campos ligados, RG/UF/procurador/poderes como texto fixo, CNH e CRLV como anexos, botão `#sign` como envio, `esign-wire.js` na página e o texto original intacto. Não cliquei em Assinar (nenhum documento criado no ZapSign). Achados: (a) com o limite comum a tarefa estourava, e a página real precisou de 36 passos e US$ 0,60 (corrigido, `53541d9`); (b) a IA escolheu sozinha "Santa Catarina" para o UF, que o dono não disse (o dono deve revisar o texto fixo antes de usar); (c) a chave do Gemini do `edge.env` é do plano gratuito e esgotou a cota diária de requisições com a avaliação (`GenerateRequestsPerDayPerProjectPerModel-FreeTier`), então o teste usou o Haiku temporariamente. Tudo revertido ao fim: página restaurada byte a byte, modelo removido, `edge.env` de volta (IA desligada, provedor Gemini).
- [ ] 7.3 Ligar para os demais sites só com autorização expressa do dono da plataforma

## 8. Documentação

- [x] 8.1 `docs/traceability.md` e `ops/DEPLOY.md` (leitura, ligações, orçamento, como rodar a avaliação)
- [x] 8.2 Painel: o que a IA ligou na página (aba Assinatura, só leitura, pela rota `GET /crm/esign/wiring`) e o consumo da leitura (já ao lado do interruptor)

## 9. Dados que a IA não pode inventar (achado do 7.2)

- [x] 9.1 Texto fixo de marcador só com palavras que o dono escreveu no pedido ou na resposta a uma pergunta (`check_fixed_value_stated`); o que o modelo deduz (por exemplo a UF pelo endereço da página) é recusado e ele é mandado perguntar com `ask_user`; regra no prompt; cenário `w15-dado-que-falta` (o certo é perguntar). Resultado com `claude-haiku-4-5`: `w15` perguntou 3 de 3; avaliação completa 14 de 15 (93%), a falha sendo a página real, em que o modelo passou a perguntar a UF em vez de usar "Santa Catarina" (o pedido não a dizia; o cenário passou a dizê-la). Nas quatro execuções seguintes da página real com o Haiku, 2 fecharam (US$ 0,44) e 2 estouraram o limite de custo ao se perder em edições de texto depois de ligar os marcadores (US$ 0,61 a 0,81): com o Haiku a página de 350 KB custa de US$ 0,33 a 0,80 e varia entre execuções (com o Gemini, US$ 0,06). Teto da tarefa composta subido a US$ 0,80.
