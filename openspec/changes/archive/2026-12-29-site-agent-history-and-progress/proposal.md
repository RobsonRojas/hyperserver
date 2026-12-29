## Why

Na tela do site, o dono pede alterações ao Agente de IA e vê "1 alteração(ões) aplicada(s)" com um botão Desfazer. Quatro falhas apareceram em uso real (site `desmultado-u1`):

1. O resultado só existe na memória da página: com F5 o "histórico" some, e o dono não sabe mais o que foi alterado nem por quem.
2. O resultado lista os arquivos (`esign-form.js, index.html`) mas não deixa ver o que mudou.
3. A alteração aplicada não apareceu na prévia ao lado: a IA mudou o botão no HTML (`Assinar`), mas um script da página reescreve o texto ao carregar (`Assinar procuração`), então a prévia nunca mostra o novo, nem depois do F5. Ninguém avisou a IA nem o dono.
4. O botão **Aplicar** do formulário não bloqueia durante o pedido, que leva de alguns segundos a mais de um minuto: o dono clica de novo, e não há sinal de que algo acontece. Cada clique extra é um pedido novo e um gasto novo de IA.

## What Changes

- **Histórico persistente por site**: cada alteração aplicada pelo Agente (por IA ou pelo interpretador simples), desfeita ou descartada passa a ser gravada no servidor (data, quem pediu, o texto do pedido, o resumo, os arquivos, de onde veio, o custo da IA) e é listada na tela do site, também depois de F5 ou em outro navegador.
- **Detalhes por item**: cada item do histórico tem um botão "Ver detalhes" que mostra o pedido, o resumo e o antes/depois de cada trecho alterado, por arquivo.
- **Alteração com efeito visível**: antes de oferecer a alteração, a engine verifica se um texto trocado no HTML é reescrito por um script da página; manda a IA corrigir o script também e, se ainda sobrar, mostra um aviso na prévia.
- **Aplicar bloqueado com barra de progresso**: o botão fica desabilitado desde o clique até a resposta (nos três passos: pedido, resposta a uma pergunta e confirmação), com uma barra de progresso e o tempo decorrido, e o campo de texto também fica travado.

## Capabilities

### New Capabilities
<!-- none: the behaviour belongs to the existing panel capability -->

### Modified Capabilities
- `ai-site-customizer-ui`: histórico persistente com detalhes, prévia que reflete a alteração aplicada, e botão Aplicar bloqueado com barra de progresso.

## Impact

- `admin-panel/index.html`: bloco do Agente de IA (formulário, resultado, histórico e detalhes), `frameKey` e o endereço do iframe.
- `edge-host`: nova migração e rotas `GET /api/sites/<domínio>/agent/history` e `GET .../agent/history/<id>`; gravação do registro em `handle_agent`/`handle_agent_step` (`edge-host/src/routes.h`).
- `ai-landing-engine/agent_loop.py` e `site_agent.py`: o resultado de aplicar passa a trazer os trechos antes/depois e os custos da sessão, para o servidor gravar.
- Privacidade: o histórico guarda texto do pedido e trechos da página do próprio dono; entra na exclusão de conta e de site, e não guarda dado de visitante nem chave.
