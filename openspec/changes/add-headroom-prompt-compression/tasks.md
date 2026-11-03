## 1. Measure first

- [x] 1.1 Ferramenta `ai-landing-engine/tests/measure_prompt_tokens.py`: tokens por parte (sistema, ferramentas, instrução, inventário) para 3, 50, 200 e 500 itens, em formato atual, compacto e com a biblioteca. Usa `tiktoken` quando existe e uma estimativa a 4 caracteres por token quando não (a estimativa subestima: 5% onde o tokenizador real mostra 15%)
- [ ] 1.2 Resumir `tokens_in` do log de uso real por dia e registrar a parcela do inventário: a ferramenta está pronta (`--usage-log`), mas ainda não há log real de produção para resumir
- [x] 1.3 Decisão registrada em `ai-landing-engine/LLM_SETUP.md` (3.5): limite mínimo de 800 tokens estimados (a biblioteca não faz nada com 3 itens e aplica a partir de 50); `compact` seguro para ligar já; `headroom` só depois da avaliação com chave real

## 2. Compression module

- [x] 2.1 `prompt_compression.py`: modos `off`, `compact` e `headroom`, limite mínimo, limite de tempo (padrão 1500 ms, porque a primeira chamada de cada processo leva 0,2 a 0,3 s) e importação tardia depois de forçar as chaves de desligamento da telemetria
- [x] 2.2 Guarda de exatidão e recuo para o original em erro, tempo esgotado ou pacote ausente. Desvio do plano: a biblioteca recebe só a lista de itens (ela corta a lista de arquivos e altera títulos com aspas, vírgula ou quebra de linha), então menu, chaves, arquivos e instrução são copiados sem passar por ela, e cada item precisa voltar como a linha exata `id,título`
- [x] 2.3 `requirements-headroom.txt` com `headroom-ai==0.42.0` (pacote base, sem PyTorch); nada acrescentado ao `requirements.txt` padrão

## 3. Adapter and logging

- [x] 3.1 `_user_content` passa pelo módulo; sistema, ferramentas e instrução ficam intactos. Com `off`, a mensagem é idêntica à de antes (teste de igualdade byte a byte)
- [x] 3.2 Campos do log de uso: `compression` (`off`, `compact`, `applied`, `skipped_small`, `fallback`, `unavailable`), `tokens_saved_estimate` e `fallback_reason`, sem conteúdo
- [x] 3.3 O custo continua calculado com os tokens que o provedor reporta (teste)

## 4. Tests

- [x] 4.1 Padrão desligado e requisição idêntica (`ai-landing-engine/tests/test_prompt_compression.py`, 35 testes, 3 só rodam com o pacote real)
- [x] 4.2 Inventário pequeno intacto, grande comprimido só na lista de itens, instrução, menu, chaves e arquivos literais
- [x] 4.3 Inventário adversarial: ids que são prefixo de outros, títulos com aspas, vírgula, tabulação, quebra de linha e unicode; a guarda só aceita sobrevivência exata
- [x] 4.4 Erro, tempo esgotado e pacote ausente recuam sem lançar exceção (inclusive o caminho real de pacote ausente)
- [x] 4.5 Sem rede durante a compressão (soquetes bloqueados, com a biblioteca real) e chaves de desligamento já definidas antes do `import` (módulo falso que registra o ambiente na importação)

## 5. Evaluation and rollout

- [x] 5.1 `run_eval.py --compare-compression`: acerto de ferramenta, validade do esquema, tokens de entrada e aplicação, com e sem, sobre um catálogo de 60 itens (a opção `--mode live --compress` do plano virou esta, porque comparar exige duas rodadas)
- [x] 5.2 Regra de aceitação no relatório (`decide_compression`): sem queda de acerto nem de validade, aplicada em 90% das chamadas, no mínimo 10% menos tokens; senão `KEEP OFF` (`tests/test_eval_compression.py`, 14 testes)
- [x] 5.3 `ops/verify_compression.py` e a seção "llm compression" do `verify` (pacote, versão fixada, compressão de teste); só avisa. Pacote instalado e exercitado no Python 3.12 e no 3.14.7. O CI roda os testes com a biblioteca real nas duas versões
- [ ] 5.4 Rodar `python3 tests/run_eval.py --compare-compression` com chave real e registrar o resultado: não havia chave de API na máquina de desenvolvimento, então a decisão de ligar `headroom` continua aberta
- [ ] 5.5 Instalar `requirements-headroom.txt` no Python de produção (3.14), conferir o `verify` e só então ligar, se a tarefa 5.4 disser `ENABLE`

## 6. Docs

- [x] 6.1 `LLM_SETUP.md` (3.5), `.env.example` e `ops/DEPLOY.md`: variáveis, medições, decisão, privacidade e reversão
- [x] 6.2 Registrado que não há novo subprocessador (a compressão roda no processo, sem rede, com a telemetria do fornecedor desligada); a lista pública `ops/privacy/subprocessors.yaml` não muda

## Observações da implementação

- Dois resultados mudaram o desenho em relação à proposta: a biblioteca não toca em mensagem de usuário (só em resultado de ferramenta), e na lista de arquivos ela corta entradas. O inventário vai a ela como um resultado de ferramenta descartável, só com a lista de itens.
- O JSON compacto sozinho rende cerca de 15% e a biblioteca soma cerca de 17% a partir de 50 itens (24% no total sobre a mensagem do usuário). A tabela que ela produz tem a forma de poucas linhas de código sem dependência, então o resultado da avaliação pode muito bem ser manter `compact` e deixar a biblioteca desligada.
- O pacote ocupa cerca de 305 MB por puxar `litellm`; não traz PyTorch nem ONNX no pacote base.
