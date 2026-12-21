## Context

`site_agent.apply_instruction` tenta o interpretador determinístico e, se ele falha, chama o LLM. Qualquer `LLMUnavailable` (desligado, sem chave, orçamento, 4xx, 5xx, rede) vira `llm_unavailable`, e `llm_adapter` só registra o motivo no log de uso. O painel mostra para esse código "o modo de IA está desligado ou sem chave", e o usuário não tem como saber o motivo real. Em produção a chave é recusada (401), e a mensagem do painel está errada.

A grade da tela do site é `lg:grid-cols-3`: visualização, CRM e SEO ocupam 2 colunas; o `aside` (configurações e agente) ocupa 1 coluna e, pela ordem de fluxo, cai depois do SEO. A coluna 3 da primeira linha fica vazia.

## Decisions

1. **Classificar na origem.** `LLMUnavailable` ganha um atributo `reason` (`disabled`, `no_key`, `budget`, `auth`, `unreachable`, `server`). O 401 e o 403 viram `auth`; 429 e 5xx viram `server`; erro de rede vira `unreachable`. O código HTTP e o campo `code: "llm_unavailable"` não mudam, para não quebrar clientes; o motivo vai num campo novo `reason` (só os valores fixos, sem texto do provedor).
2. **Mensagem do painel por `reason`.** `disabled` e `no_key` mantêm o texto atual. Os demais mostram "A IA está indisponível no momento. Tente de novo em alguns minutos." Nenhum detalhe do provedor chega ao usuário. Alternativa descartada: mostrar o status do provedor ao dono do site, que expõe um assunto de operação da plataforma.
3. **Log do operador.** O log de uso da IA já guarda o erro por tentativa; o ganho é que o texto passa a trazer o status classificado, sem a chave. Uma linha no `journalctl` foi descartada: o agente roda como subprocesso e o edge não repassa o stderr dele. Quem opera lê o log de uso ou roda `ops/check-llm.sh`.
4. **Comando de saúde.** `ops/check-llm.sh` lê a mesma configuração do edge (`/etc/superserver/edge.env`), faz uma chamada de 1 token por provedor configurado e imprime `ok` ou `HTTP <status>`. Nunca imprime variáveis de ambiente. Fica ligado ao `verify` do deploy como aviso, não como bloqueio, porque a IA é opcional.
5. **Layout por posição na grade.** O bloco do agente sai do `aside` e vira um elemento próprio em `lg:col-start-3 lg:row-start-1`, ao lado da visualização; o `aside` com as demais configurações continua na coluna 3, abaixo. Em telas estreitas (`grid-cols-1`), a ordem do DOM coloca o agente antes da visualização. Alternativa descartada: reordenar com `order-*`, que muda a ordem de leitura de teclado e de leitor de tela.
6. **Chave é operação; o id do modelo era código.** A troca da chave não entra em código. Já o id padrão `claude-haiku-4.5` (com ponto) não existe na API (404; só `claude-haiku-4-5` existe), e foi achado só depois que a chave nova passou a valer: sem corrigi-lo, a IA continuaria indisponível. O padrão passa a `claude-haiku-4-5` e o adaptador converte ponto em hífen nos ids `claude-*`, para um `edge.env` antigo continuar funcionando.

## Risks / Trade-offs

- Posicionar o agente na coluna 3 da linha 1 depende de `lg:col-start-3/row-start-1`, que podem não existir no CSS compilado; a build do painel precisa ser refeita (`build.sh`) e a CI confere (`--check`).
- Se o aside ficar mais curto que a visualização, sobra espaço abaixo do agente; é aceitável e menos ruim que o branco atual no topo.
- Sem chave válida, o comportamento continua o do interpretador determinístico. A change melhora o aviso, não a capacidade, até a chave ser trocada.

## Migration Plan

Código por deploy automático, reversível. A troca da chave é manual no servidor: editar `/etc/superserver/edge.env` e reiniciar o serviço, depois rodar `ops/check-llm.sh`.
