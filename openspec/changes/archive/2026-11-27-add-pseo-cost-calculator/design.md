## Context

O custo de um lote é `Σ (tokens_in × preço_in + tokens_out × preço_out)`. Hoje: os tokens de entrada vêm do prompt (bytes/4) e só são conhecidos durante o lote; os de saída são uma reserva fixa (3000 para Claude); os preços estão no código. Um teste real com `claude-opus-5-5` custou $0,038 por cidade, cerca de 1.860 tokens de saída e 170 de entrada.

Prévia de soluções existentes: as APIs dos provedores não têm campo de preço (a Models API da Anthropic devolve contexto e capacidades, não preço). Existe a tabela `model_prices_and_context_window.json` do projeto LiteLLM, mantida pela comunidade, com `input_cost_per_token` e `output_cost_per_token` para os três provedores; os valores dos modelos Claude 5.5 conferem com a tabela embutida. Reutilizamos a tabela em vez de criar uma base própria.

## Goals / Non-Goals

**Goals:**
- Prever tokens e custo de um lote antes de gastar, sem chave de API.
- Usar o preço atual do modelo escolhido, sem recompilar quando o preço mudar.
- Ser honesto sobre a origem e a idade do preço e sobre o que é suposição.

**Non-Goals:**
- Prever a saída com precisão: o número de tokens de saída é uma suposição calibrável, não uma medição.
- Cobrar descontos (batch API, cache de prompt), preços escalonados por contexto longo ou câmbio.
- Consultar o saldo ou o gasto real da conta (isso é do console do provedor).

## Decisions

1. **Fonte do preço: tabela do LiteLLM via `curl`, não a API do provedor.** Nenhum provedor expõe preço por API. Alternativa descartada: raspar as páginas de preço dos provedores, que é frágil e viola o uso previsto. A URL fica numa constante e pode ser trocada por `--price-source URL` (para usar um espelho interno).

2. **Ordem de resolução:** (1) `--price-in/--price-out` (USD por milhão de tokens), (2) tabela baixada, (3) cópia em cache de uma consulta anterior, (4) tabela embutida. Cada nível só é usado se o anterior não der um valor válido. A origem (`flag`, `online`, `cache`, `embutida`) e a data entram no resultado e na saída. Com origem `embutida` a saída avisa que o preço não foi verificado.

3. **Cache em disco com validade de 24 h**, em `<cache>/model-prices.json`, guardando só as entradas dos modelos já consultados (não os 4 MB). Com `--offline`, nunca há rede. Com falha de rede, usa o cache mesmo vencido e diz que está vencido.

4. **Chave de busca por provedor.** Claude e OpenAI: o id do modelo exato. Google: `gemini/<modelo>` e depois `<modelo>`. Id desconhecido não recebe preço inventado: cai na tabela embutida, e para modelo desconhecido ali vale o nível mais caro, como já é hoje, para o teto nunca subestimar.

5. **Validação do dado de terceiros.** Um preço só é aceito se for número finito, positivo e dentro de uma faixa plausível (até US$ 1.000 por milhão de tokens). Nada da resposta é impresso além do número aceito. O JSON é tratado como dado, nunca como instrução.

6. **O mesmo preço alimenta o teto de custo.** `generate` resolve o preço uma vez no início e o usa em `BatchOptions`. Assim `estimate` e `generate` concordam e o teto deixa de depender de uma constante velha.

7. **Suposição de saída.** `--out-tokens` (padrão 1800, calibrado no teste real). O `generate` imprime `tokens_out` por página gerada para o operador recalibrar. Saída com raciocínio (thinking) conta como saída, que é como o provedor cobra.

8. **`estimate` não tem efeitos colaterais além do cache de preço:** não precisa de chave, não chama o LLM, não escreve páginas. Páginas já em cache de conteúdo contam como grátis (retomada).

## Risks / Trade-offs

- **Tabela de terceiros desatualizada ou errada** → Mitigação: validação de faixa, origem e data sempre visíveis, `--price-in/--price-out` para sobrescrever, e o teto do `generate` continua sendo uma estimativa, não uma cobrança.
- **Modelo novo ainda ausente na tabela** → cai na embutida com aviso; o operador pode passar o preço à mão.
- **Dependência da rede/GitHub** → só uma vez por dia, com cache e modo `--offline`; falha nunca bloqueia o `generate`.
- **Suposição de saída errada muda o total** (cidades com muitos bairros geram prompts maiores, mas a saída é parecida) → a saída avisa que é previsão; a calibração vem do lote real.
- **Preço lido online diferente da tabela embutida** muda o teto efetivo de um lote que antes passava → comportamento correto, mas a saída do `generate` mostra o preço e a origem para não surpreender.
