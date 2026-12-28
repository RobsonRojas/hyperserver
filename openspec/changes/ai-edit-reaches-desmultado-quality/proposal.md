## Why

A página do Desmultado (`Desmultado-assinatura.html`) foi montada à mão e faz tudo: lê CNH, CRLV e cartão CNPJ, preenche e valida o formulário (CPF, CNPJ, CEP), gera a procuração em Word a partir de um modelo, anexa os documentos ao CRM e abre a assinatura. A edição por IA, hoje, só troca texto, insere trechos e preenche o formulário de assinatura (`replace_in_file`, `insert_in_file`, `set_esign_prefill`). Um dono de site que peça "quero uma página como a do Desmultado" não chega perto. A IA foi desligada em produção (`LLM_ENABLED=false`, 2026-12-28) até que isso mude.

A análise das lacunas:

1. **A IA não conhece o contrato com a plataforma.** A página do Desmultado escreveu à mão o envio para `/api/esign/<site>/document`, a montagem do Word (JSZip), os anexos e os códigos de erro. O agente é proibido de inventar endereços e não tem ferramenta que ligue campos da página aos marcadores de um modelo (`esign_templates`) nem aos anexos do CRM. Resultado: sem ferramenta, ele só consegue colar código que não sabe se funciona.
2. **A leitura de documentos só funciona dentro do Claude.** A página usa `window.claude.use("sample")`. No site publicado esse objeto não existe, e o botão "Ler documentos" mostra "só funciona abrindo este link no navegador, logado no Claude". A parte mais valiosa da experiência (CNH e CRLV preenchendo o formulário) não roda para o visitante real.
3. **O agente enxerga pouco e não confere o que fez.** Lê no máximo 4000 caracteres por chamada, trabalha por trechos, e termina sem verificar se os campos, marcadores e anexos que ele ligou existem de verdade. Em uma página de 350 KB isso vira edição às cegas.
4. **Não há medida de qualidade para esse tipo de pedido.** O conjunto de avaliação tem 124 pedidos curtos (cor do cabeçalho, texto, menu). Nenhum cobre "fluxo de documento" e por isso nada impede uma regressão nem prova que a IA chegou lá.

## What Changes

- **Ferramentas de ligação com a assinatura** para o agente: listar os modelos do site e seus marcadores, ligar campos da página aos marcadores, ligar campos de arquivo aos anexos do CRM, e marcar o botão que gera e envia o documento. A plataforma entrega o script que monta o Word e envia; o agente só declara a ligação (atributos `data-*`), em vez de escrever JSZip e `fetch`.
- **Verificação ao final de cada edição de assinatura:** a plataforma confere que cada marcador do modelo tem um campo ligado (ou um valor fixo), que cada seletor existe na página e que cada anexo tem campo. Se algo falhar, o agente recebe o motivo e corrige antes de responder. Um pedido que não fecha é recusado com a lista do que falta, sem gravar nada.
- **Leitura de documentos pela plataforma** (`platform-document-reading`): rota pública do site que recebe uma foto ou PDF de CNH, CRLV, cartão CNPJ ou QSA, extrai os campos com um modelo de visão no servidor, e devolve só os campos. Sujeita ao orçamento de IA, ao limite por visitante e à regra de origem do site. A página declara `data-read-as="cnh"` no campo de arquivo e a plataforma preenche os campos ligados.
- **Leitura estruturada de arquivos grandes:** o agente passa a pedir o resumo (campos, formulários, scripts, botões) de um arquivo grande e a ler por faixa de linhas, em vez de varrer 4000 caracteres por vez.
- **Avaliação "nível Desmultado"**: novo conjunto de cenários com a página de origem sem assinatura e o resultado esperado, conferido em navegador (o formulário preenche, o Word sai com os marcadores trocados, os anexos chegam ao CRM). A IA só volta a ser ligada em produção quando esse conjunto passar na meta definida no design.
- **BREAKING:** nenhum. Páginas já publicadas, inclusive a do Desmultado, continuam funcionando como estão.

## Capabilities

### New Capabilities

- `ai-esign-page-wiring`: ferramentas e verificação com que o agente liga uma página do dono ao modelo de documento, aos anexos e ao botão de assinatura.
- `platform-document-reading`: leitura de CNH, CRLV, cartão CNPJ e QSA no servidor, para qualquer site com assinatura, sem depender do navegador do Claude.

### Modified Capabilities

- `ai-site-customizer`: leitura estruturada de arquivos grandes, verificação antes de responder, orçamento por tarefa composta e o conjunto de avaliação de fluxos de documento como condição para ligar a IA.

## Impact

- `ai-landing-engine/`: `llm_adapter.py` (catálogo e regras do prompt), `agent_loop.py` (leitura estruturada, verificação), `site_agent.py` (ferramentas novas), `site_fields.py` (inventário com modelos e anexos), `esign-form.js` e `esign.js` (leitura de atributos de ligação), novo módulo de leitura de documentos e `tests/` (cenários novos e `run_eval.py`).
- `edge-host/`: nova rota pública de leitura de documentos em `esign_routes.h`, contabilidade no orçamento de IA, limites no `api.h`.
- `admin-panel/index.html`: seção do site para ver o que a IA ligou e o consumo da leitura.
- `ops/DEPLOY.md`, `docs/traceability.md`.
- **Custo e privacidade:** a leitura envia a imagem de um documento pessoal (CNH, CRLV) a um provedor de IA. É dado pessoal sensível: precisa de consentimento do visitante na própria página, de não guardar a imagem e de ficar fora dos logs.
