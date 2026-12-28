## Context

A comparação entre `Desmultado-assinatura.html` (feita à mão) e o que a IA consegue fazer hoje mostra quatro lacunas (ver `proposal.md`). O catálogo do agente tem dez ferramentas; para sites enviados só `replace_in_file`, `insert_in_file` e `set_esign_prefill` escrevem. O agente lê até 4000 caracteres por chamada, o que é pouco para uma página de 350 KB (a maior parte é script embutido e o modelo Word em base64). Do outro lado, a plataforma já tem: modelos de documento com marcadores (`esign_templates`), o formulário genérico (`esign-form.js`), anexos no CRM, automações e o webhook. Falta o elo que liga a página do dono a essas peças de forma declarativa e verificável.

A página do Desmultado também depende de `window.claude.use("sample")` para ler os documentos. Fora do Claude isso devolve `null` e o botão "Ler documentos" só mostra um aviso. Hoje, em produção, o visitante preenche tudo à mão.

A IA está desligada em produção (`LLM_ENABLED=false`) e continua assim até os critérios de saída abaixo.

## Goals / Non-Goals

**Goals**
- O dono pede "procuração como a do Desmultado" e a IA entrega uma página que preenche, gera o Word, anexa os arquivos e abre a assinatura, verificada antes de responder.
- Ler CNH, CRLV, cartão CNPJ e QSA no servidor, para qualquer site.
- Medir a qualidade com cenários conferidos em navegador e só então religar a IA.

**Non-Goals**
- Reescrever a página do Desmultado (continua como está; é o gabarito, não o alvo de migração).
- Validar outros provedores de assinatura.
- Reconhecer documentos além dos quatro tipos.
- E-mail, SMTP e WhatsApp (adiados em outras changes).

## Decisions

1. **Ligação declarativa por atributos, executada por script da plataforma.** O agente grava atributos (`data-esign-bind`, `data-esign-attach`, `data-esign-send`, `data-read-as`) e a plataforma entrega o script que lê esses atributos. Alternativa descartada: o agente colar o JavaScript do Desmultado. Código colado não é verificável, depende de biblioteca embutida e quebra com qualquer edição seguinte.

2. **O Word é montado no servidor.** A rota `POST /api/esign/<site>/document` passa a aceitar `{template, values}` além do `document` pronto. O servidor troca os marcadores com o mesmo módulo que já valida modelos (`esign_templates.py`: limites de zip, sem macro, marcadores partidos em trechos). A página deixa de precisar de JSZip e do modelo em base64 (o que também derruba o peso de 350 KB). O envio do `document` pronto continua aceito, então a página atual do Desmultado não muda.

3. **Verificação determinística, separada do modelo de linguagem.** Uma função pura confere marcadores, seletores, anexos e botão sobre os arquivos do site. Roda dentro do laço do agente (o resultado volta como retorno da ferramenta) e de novo na gravação. Assim, "a IA achou que acabou" não decide nada.

4. **Seis ferramentas novas, todas fechadas e com argumentos validados:** `outline_file`, `read_lines` (leitura), `set_esign_binding`, `set_esign_attachment`, `set_esign_send` e `set_document_reading` (escrita). Nenhuma aceita endereço, código ou HTML livre. Mantém a regra atual de não inventar URLs.

5. **Leitura de documentos no servidor com o provedor de visão já configurado.** Um comando do engine (`document_reader.py`, no padrão do `mailer.py`) recebe imagem e tipo e devolve JSON com campos fixos por tipo. A rota passa pelo orçamento de IA existente, e o prompt por tipo é o dos P1–P4 da página (validados na prática), com `Use "" para o que não estiver legível. Não invente nada.` Conferência de dígito (CPF, CNPJ) fica no navegador e no servidor; valor que não passa é devolvido vazio.

6. **Privacidade por desenho:** a imagem existe só na memória da requisição; nenhum valor entra em log ou audit; a página mostra o aviso e exige o aceite antes de enviar.

7. **Orçamento próprio para tarefas compostas.** Hoje 12 passos e US$ 0,15. A tarefa composta recebe teto maior (a calibrar na avaliação, ponto de partida 24 passos e US$ 0,40), configurável, com consumo registrado. Ao esgotar, nada é gravado.

8. **Critério de saída em três degraus.** (a) Offline em CI: contrato das ferramentas, verificação e os cenários com a sequência de ferramentas esperada. (b) Live com chave: pelo menos 90% dos cenários de fluxo de documento aprovados no navegador, com o mínimo de 12 cenários; conjunto determinístico antigo 100%; 95% de chamadas corretas no conjunto geral. (c) Só então ligar na produção, primeiro em `desmultado-teste-u2` por lista de sites permitidos (`LLM_ALLOWED_SITES`), depois para todos.

## Risks / Trade-offs

- **Qualidade da leitura do provedor de visão** (letra ruim, foto torta). Mitigação: o visitante revisa tudo antes de enviar, campos ilegíveis ficam vazios, e a avaliação mede a taxa de campos certos em um conjunto de imagens sintéticas (nunca documentos reais).
- **Dados pessoais sensíveis indo a um provedor de IA.** Mitigação: aceite explícito, nada guardado, nada no log, e a leitura pode ser desligada por site.
- **Custo da leitura:** uma imagem por documento, até três por pedido. O limite por visitante e o orçamento mensal protegem; o painel mostra o consumo.
- **Mudar a rota do documento** pode quebrar páginas publicadas. Mitigação: só acrescenta um formato; o antigo segue igual e continua testado.
- **Avaliação live depende de chave e custa dinheiro.** Fica fora do CI, roda sob comando, e o CI só roda a parte offline.
- **Cenários dependem de um modelo de linguagem.** A meta é estatística (90%), não 100%. A verificação determinística garante que o que passa na meta está correto, e o que falha é recusado em vez de gravado quebrado.

## Migration Plan

1. Servidor monta o Word e verificador, sem ferramentas novas ainda (comportamento igual para todos).
2. Leitura de documentos atrás do aceite, desligada por padrão por site.
3. Ferramentas do agente e leitura estruturada; IA continua desligada em produção.
4. Avaliação offline em CI e live sob comando.
5. Ligar em `desmultado-teste-u2` e conferir com um pedido real; depois ampliar.
Reversão: `LLM_ENABLED=false` volta tudo ao determinístico; os atributos gravados nas páginas continuam funcionando sem a IA.

## Open Questions

- Qual provedor lê as imagens (o Gemini configurado hoje, ou outro mais barato/preciso)? Decidir com a avaliação.
- A conferência do CPF/CNPJ no servidor deve rejeitar ou só esvaziar o campo? Proposta: esvaziar.
- Os cenários podem usar a própria `Desmultado.html` (sem assinatura) como página de origem? Ela já é fixture dos testes.
