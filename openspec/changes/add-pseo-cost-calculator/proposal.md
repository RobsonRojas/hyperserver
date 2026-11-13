## Why

O custo de um lote de pSEO depende do modelo, do escopo e do tamanho dos prompts, e hoje o operador só descobre o valor depois de gastar: o `generate` imprime `est_cost_usd` ao final. Além disso, os preços por token estão fixos no código (`anthropic_price()`, e constantes para Google e OpenAI), então ficam errados quando o provedor muda a tabela ou lança um modelo, e o teto de custo (`--max-cost-usd`) passa a proteger com um número velho. O primeiro lote real (3 cidades, $0,038 cada com `claude-opus-5-5`) mostrou que o gasto é previsível, mas só se o operador puder calculá-lo antes.

## What Changes

- Novo comando `pseo estimate`: previsão de tokens e de custo de um lote, sem chave de API e sem chamar nenhum provedor. Mostra, por modelo, as cidades a gerar (as já em cache são grátis), tokens de entrada (do prompt real de cada cidade), tokens de saída (suposição ajustável) e o custo total e por página.
- Consulta do preço por token: a calculadora resolve o preço do modelo escolhido a partir de uma tabela pública atualizada, mantida pela comunidade (JSON de preços do LiteLLM), com cache local e prazo de validade. As APIs dos provedores (Anthropic, OpenAI, Google) não expõem preço, por isso não há como perguntar ao próprio LLM.
- Ordem de resolução do preço: flags explícitas (`--price-in`, `--price-out`), consulta online, cache local, tabela embutida. Toda saída informa a origem e a data do preço usado, e avisa quando for a tabela embutida.
- O `generate` passa a usar o mesmo preço resolvido para o teto de custo, e imprime tokens de entrada e de saída reais, o custo e o custo por página gerada (para calibrar a suposição de saída).
- Sem **BREAKING**: o `generate` continua funcionando offline com os preços embutidos; os valores padrão não mudam.

## Capabilities

### New Capabilities
- `pseo-cost-estimate`: previsão de custo de um lote (comando `estimate`), resolução do preço por token do modelo e contabilidade de tokens reais no `generate`.

### Modified Capabilities

## Impact

- Código: `pseo/src/llm.h` (resolução de preço, no lugar de `anthropic_price()` fixa), `pseo/src/pipeline.h` (`estimate_batch`, `cache_path`, contagem de tokens), `pseo/src/main.cpp` (comando `estimate`, flags de preço), testes em `pseo/tests/`.
- Dependências: nenhuma nova. A consulta usa o `curl` que o pipeline já exige.
- Rede: uma requisição HTTPS a `raw.githubusercontent.com` (arquivo de cerca de 4 MB) no máximo uma vez por dia por cache; falha de rede nunca impede o comando.
- Documentação: `pseo/OPERATIONS.md` (seção do lote LLM).
- Dado de terceiros: a tabela é mantida por terceiros e pode atrasar em relação a um modelo novo ou a uma mudança de preço. Por isso há validação dos valores, aviso de origem e a flag manual.
