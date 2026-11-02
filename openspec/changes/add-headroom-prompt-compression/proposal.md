## Why

Cada instrução do customizador envia ao provedor o prompt de sistema, o catálogo de ferramentas e um inventário do site. Medido em um site de exemplo, são cerca de 1,2 mil tokens, dos quais 79% são texto estático (sistema e ferramentas) e só 21% variam. O inventário é a parte que cresce: lista de arquivos, ids e títulos dos itens e menu chegam a cerca de 2,8 mil tokens em um catálogo de 200 itens, e é esse o custo que escala com o cliente. O Headroom (biblioteca Apache-2.0 que comprime JSON, logs e trechos de texto antes de chegarem ao LLM) pode reduzir essa parte, mas o ganho só vale se não custar acerto: o customizador precisa de ids, hrefs e chaves exatos, e uma compressão que os altere produz chamadas inválidas.

## What Changes

- Módulo opcional `prompt_compression.py` que, quando `LLM_COMPRESSION=headroom`, comprime somente o inventário da mensagem do usuário, depois de o inventário passar do limite mínimo de tamanho.
- Garantia de exatidão: se qualquer id de item, href de menu, chave de texto, nome de arquivo ou a instrução do usuário não sobreviver literalmente, ou se a compressão falhar ou demorar, o pedido segue com o inventário original. A compressão nunca impede nem altera uma customização.
- Desligado por padrão e sem dependência obrigatória: pacote fixado em arquivo de requisitos separado e importado de forma tardia.
- Privacidade: roda dentro do processo, sem rede; o sinal anônimo de telemetria e a checagem de atualização do Headroom são desligados por variáveis antes da importação.
- Medição: o log de uso passa a registrar se a compressão rodou e quantos tokens economizou; uma ferramenta mede o prompt por parte e por tamanho de catálogo; a ativação em produção depende do critério de avaliação abaixo.
- Critério de ativação: avaliação `live` do conjunto de 124 instruções com e sem compressão, sem queda de acerto de ferramenta e com economia mínima em catálogos grandes; senão a opção fica desligada.

## Capabilities

### New Capabilities

- `llm-prompt-compression`: Reduz os tokens do inventário enviado ao LLM do customizador sem comprometer a exatidão das chamadas de ferramenta.

### Modified Capabilities

(nenhuma)

## Impact

- `ai-landing-engine/llm_adapter.py` (montagem da mensagem e log de uso), novo `prompt_compression.py`, `requirements-headroom.txt`, `tests/run_eval.py` (comparação com e sem), `LLM_SETUP.md`, `.env.example`, `ops/setup-and-deploy.sh` (`verify`).
- Dependência opcional `headroom-ai` 0.42.0 (Python 3.11 ou mais, inclui 3.14). Só o pacote base, sem os extras `ml` e `all`, que trazem PyTorch. O pacote base ainda puxa `litellm`, `tiktoken` e `pydantic`, então a instalação fica isolada e opcional.
- Sem novo subprocessador: nada novo sai do servidor, e o que vai ao provedor é o mesmo dado, menor.
