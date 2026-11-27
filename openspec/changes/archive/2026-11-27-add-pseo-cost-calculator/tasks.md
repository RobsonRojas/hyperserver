## 1. Contagem de tokens e previsão

- [x] 1.1 `BatchSummary` acumula `in_tokens` e `out_tokens` dos chamados bem-sucedidos; `generate` imprime totais e médias por página
- [x] 1.2 `cache_path()` e `estimate_batch()` em `pipeline.h` (prompt real, cache como grátis)
- [x] 1.3 Comando `pseo estimate` com `--model`, `--out-tokens`, `--cache`, sem chave nem rede
- [x] 1.4 Testes: contabilidade de tokens, previsão com cache cheio e vazio, prompt real contado

## 2. Resolução do preço por token

- [x] 2.1 `builtin_price()` em `price.h` (novo): tabela embutida por provedor/modelo (a de hoje) como último nível, com tier mais caro para modelo desconhecido
- [x] 2.2 Consulta online à tabela pública via `curl` (URL em constante, `--price-source` para trocar), chave de busca por provedor (Google: `gemini/<modelo>` e `<modelo>`)
- [x] 2.3 Validação do valor (finito, positivo, até US$ 1.000 por milhão) e descarte do que não passar
- [x] 2.4 Cache em disco `<cache>/model-prices.json` só com os modelos consultados, validade de 24 h, uso do vencido em falha de rede
- [x] 2.5 Flags `--price-in`, `--price-out`, `--offline`; ordem flag > online > cache > embutida
- [x] 2.6 Retornar origem e data junto do preço (`flag`, `online`, `cache`, `embutida`)

## 3. Integração

- [x] 3.1 `estimate` e `generate` resolvem o preço pela mesma função; remover `anthropic_price()` fixa e as constantes de Google
- [x] 3.2 Imprimir preço por milhão de tokens, origem e data em `estimate` e `generate`; aviso quando for a tabela embutida
- [x] 3.3 `estimate` sem `--model` compara os modelos do provedor com preço conhecido; suportar `--provider claude|openai|google`

## 4. Testes

- [x] 4.1 Resolução: flag vence; online vence cache; cache vencido usado em falha; embutida por último; modelo desconhecido recebe o tier mais caro
- [x] 4.2 Validação: ausente, zero, negativo, texto e valor absurdo são ignorados e caem para o próximo nível
- [x] 4.3 Consulta simulada (arquivo local no lugar da rede) para os três provedores, incluindo a chave `gemini/`
- [x] 4.4 `estimate` e `generate` usam o mesmo preço (teto de custo coerente com a previsão)
- [x] 4.5 `estimate` não faz requisição com escopo inexistente e funciona sem `ANTHROPIC_API_KEY`
- [x] 4.6 Verificação manual contra a tabela real: modelos Claude 5.5 conferem com a tabela embutida

## 5. Documentação

- [x] 5.1 `pseo/OPERATIONS.md`: seção da calculadora, origem do preço, como sobrescrever, como calibrar `--out-tokens`, tabela de custo do Paraná e do Brasil por modelo
- [x] 5.2 `openspec validate add-pseo-cost-calculator` sem erros
