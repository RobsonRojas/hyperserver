## 1. Classificação da indisponibilidade

- [x] 1.1 `llm_adapter`: `LLMUnavailable` com `reason` (disabled, no_key, budget, auth, unreachable, server); 401 e 403 → `auth`, 429 e 5xx → `server`, rede → `unreachable`
- [x] 1.2 `site_agent`: propagar `reason` junto de `code: "llm_unavailable"`; manter o 422 e a regra de não consumir a cota
- [x] 1.3 Log do operador: o log de uso da IA (`llm_usage.jsonl`) já registra cada falha por tentativa; passa a trazer o status classificado (`anthropic http 401 (credentials refused)`), sem credencial. Sem linha extra no journal, porque o edge não repassa o stderr do agente
- [x] 1.4 Testes do engine: cada motivo classificado; nenhum texto do provedor nem chave na resposta

## 2. Edge e painel

- [x] 2.1 `/api/agent`: repassar `reason` no corpo do 422 (valores fixos); teste de integração com provedor falso devolvendo 401
- [x] 2.2 Painel: mensagem por `reason` (a de "IA desligada" só para disabled e no_key)
- [x] 2.3 Painel: mover o agente para `lg:col-start-3 lg:row-start-1`, ao lado da visualização; agente antes da visualização em telas estreitas
- [x] 2.4 Recompilar o CSS (`build.sh`) e passar o `--check`
- [x] 2.5 Verificação de navegador: o agente está na primeira linha, à direita da visualização, em tela larga e acima dela em tela estreita; a mensagem correta aparece para `auth`

## 3. Operação

- [x] 3.1 `ops/check-llm.sh`: chamada mínima por provedor, saída `ok` ou `HTTP <status>`, sem imprimir credencial; teste que a chave nunca aparece na saída
- [x] 3.2 Ligar o comando ao `verify` do deploy como aviso e documentar em `ops/DEPLOY.md`
- [x] 3.3 (dono da conta) Trocar a chave em `/etc/superserver/edge.env`, reiniciar e rodar `ops/check-llm.sh` até dar `ok` (chave trocada; `check-llm.sh` em produção: `ok: anthropic answered (model claude-haiku-4-5)`)
- [x] 3.4 Validar o id do modelo (`claude-haiku-4.5`) com a chave válida e corrigir se a API recusar (a API devolve 404 ao id com ponto; padrão passou a `claude-haiku-4-5`, e ids com ponto são convertidos)

## 4. Verificação

- [x] 4.1 Rodar as suítes afetadas, o ctest e a rastreabilidade
- [x] 4.2 Em produção, uma instrução em linguagem natural no site de teste chegou ao provedor e voltou com resposta (modelo `claude-haiku-4-5`, ferramenta `noop`, 14 062 tokens de entrada), não mais o 422 de IA indisponível. A edição em si não foi aplicada: o agente mostra ao modelo só os primeiros 12 000 caracteres de cada arquivo, e o `index.html` do site de teste tem 355 KB, então o título não aparece no que o modelo vê. É um limite do agente, fora desta change. A posição do agente foi verificada no navegador (largo e estreito), não na tela de produção
