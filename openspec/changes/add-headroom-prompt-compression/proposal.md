## Why

Cada instrução do customizador envia ao provedor o prompt de sistema, o catálogo de ferramentas e um inventário do site. Medido em um site de exemplo, são cerca de 1,2 mil tokens, dos quais 79% são texto estático (sistema e ferramentas) e só 21% variam. O inventário é a parte que cresce: lista de arquivos, ids e títulos dos itens e menu chegam a cerca de 2,8 mil tokens em um catálogo de 200 itens, e é esse o custo que escala com o cliente. O Headroom (biblioteca Apache-2.0 que comprime JSON, logs e trechos de texto antes de chegarem ao LLM) pode reduzir essa parte, mas o ganho só vale se não custar acerto: o customizador precisa de ids, hrefs e chaves exatos, e uma compressão que os altere produz chamadas inválidas.

## What Changes

- Módulo `prompt_compression.py` com três modos em `LLM_COMPRESSION`: `off` (padrão, requisição idêntica à de hoje), `compact` (só JSON compacto, sem dependência) e `headroom` (compacto mais a biblioteca na lista de itens, acima de um tamanho mínimo). A biblioteca recebe apenas a lista de itens: medido, ela corta entradas da lista de arquivos e substitui por um marcador de recuperação que o modelo não sabe usar.
- Garantia de exatidão: menu, chaves de texto, nomes de arquivo e instrução nunca passam pela biblioteca (são copiados como estão). Cada item volta como a linha exata `id,título` ou a compressão é descartada, e se ela falhar, faltar o pacote ou demorar, o pedido segue com o inventário original. A compressão nunca impede nem altera uma customização.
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
- Dependência opcional `headroom-ai` 0.42.0, verificada em Python 3.12 e 3.14.7. Só o pacote base, sem os extras `ml` e `all` (nenhum PyTorch ou ONNX no pacote base). Ocupa cerca de 305 MB por puxar `litellm`, `tiktoken` e `pydantic`, então a instalação fica isolada e opcional.
- Sem novo subprocessador: nada novo sai do servidor, e o que vai ao provedor é o mesmo dado, menor.
