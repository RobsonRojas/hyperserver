## 1. Registro no servidor

- [x] 1.1 Migração `043_agent_history.sql` (tabela e índice); incluir a tabela na exclusão do site e da conta
- [x] 1.2 A engine devolve, no resultado aplicado, `changes` (antes/depois limitados), `request`, `cost_usd`, `steps` e `site_hash`; o interpretador simples também
- [x] 1.3 `handle_agent`/`handle_agent_step` gravam `applied`, `undone` e `discarded`, com a retenção de 200 por site
- [x] 1.4 Rotas `GET .../agent/history` e `.../agent/history/<id>`, só para o dono ou o administrador

## 2. Painel: histórico e detalhes

- [x] 2.1 Lista do histórico na tela do site, carregada do servidor ao abrir o site e depois de cada alteração
- [x] 2.2 Botão "Ver detalhes" por item, com o pedido, o resumo e o antes/depois por arquivo (e o aviso de trecho cortado ou ausente)
- [x] 2.3 O item de desfazer aparece como item próprio e marca o desfeito

## 3. Prévia

- [x] 3.1 Causa provada em `desmultado-u1`: `setMode()` reescreve `#sign` ao carregar; a IA mudou só o HTML (não é cache)
- [x] 3.2 Verificação de efeito na engine: texto de elemento com `id` alterado e reescrito por script; lembrete ao modelo (até 3) e `warnings` na prévia
- [x] 3.3 O painel mostra os avisos da prévia ao lado de Aplicar
- [x] 3.4 Testes: o cenário do botão `#sign` com `setMode()` (a verificação acusa; depois de o modelo corrigir o script, não acusa)

## 4. Aplicar bloqueado com progresso

- [x] 4.1 `agentBusy` em todos os passos; desabilitar botão, campo e opções; `aria-busy`
- [x] 4.2 Barra de progresso indeterminada com o tempo decorrido; remover ao terminar, com sucesso ou erro; manter o texto se falhou
- [x] 4.3 Explicar a resposta 409 (site sendo publicado) no painel
- [x] 4.4 Medir o limite de 120 s do servidor contra o teto composto da IA e alinhar se um pedido legítimo for cortado

## 5. Testes e documentação

- [x] 5.1 `tests/test_crm_panel.py` ou novo teste de painel no Chrome: histórico após F5, detalhes, segundo clique sem segundo pedido, barra
- [x] 5.2 Testes da engine para o resultado aplicado com `changes` e das rotas de histórico (dono, outro usuário, exclusão do site)
- [x] 5.3 `ops/DEPLOY.md` e `docs/traceability.md`
