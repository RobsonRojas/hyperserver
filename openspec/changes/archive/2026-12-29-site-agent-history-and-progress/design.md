## Context

O painel guarda o resultado do Agente em variáveis da página (`agentResult`, `agentPending`, `agentUndo`); o servidor só guarda, por site, a sessão pendente (`output/.agent-sessions`, 15 min) e uma cópia para desfazer (`output/.agent-undo/<site>`, só a última). Não há registro das alterações aplicadas. O botão Aplicar do formulário não usa `agentBusy`, que só desabilita os botões de pergunta e confirmação.

O caso observado (`desmultado-u1`): a alteração gravou `index.html` e criou `esign-form.js` às 19:42:48; o servidor serve o `index.html` novo (`Assinar`) com `Cache-Control: no-cache` e `ETag`; a prévia do dono continuou com `Assinar procuração`, antes e depois de F5. **Causa provada (tarefa 3.1):** a página tem `setMode()` (linha 130 do script) que reescreve `$("sign").textContent="Assinar procuração"` ao carregar. A IA trocou só o `<button id="sign">` do HTML (e o texto de `#shint`, que está no script), então o texto novo nunca aparece, nem depois do F5. Não é cache: a edição não tem efeito visível porque um script a sobrescreve, e o loop deu a alteração por boa.

## Goals / Non-Goals

**Goals:** histórico que persiste; detalhes por item; prévia que reflete o que foi aplicado; Aplicar que bloqueia e mostra progresso.

**Non-Goals:** desfazer qualquer item antigo (continua só a última alteração: o undo guarda uma cópia); mudar o fluxo de prévia antes de aplicar; progresso real por passo da IA (o servidor responde uma vez; a barra é indeterminada com o tempo decorrido).

## Decisions

1. **Tabela `agent_history` no banco principal** (migração `043`), uma linha por evento: `id`, `site_domain`, `ts_epoch`, `user_id`, `kind` (`applied`, `undone`, `discarded`), `source` (`ai`, `simple`), `request` (até 500 caracteres), `summary` (até 300), `files_json`, `hunks_json` (antes/depois por arquivo, cada trecho cortado em 1.500 caracteres, no máximo 30 trechos e 64 KB por linha), `cost_micros`, `steps`, `undoes_id`. Índice em `(site_domain, ts_epoch)`. O banco é o lugar certo porque sobrevive a deploy e a troca de release, ao contrário de `output/` por release. Retenção: 200 linhas por site (as mais antigas saem na gravação).
2. **O servidor grava, não o painel.** `handle_agent` e `handle_agent_step` já recebem o resultado da engine; ao ver `status=applied` (ou o resultado de `undo`/`discard`) gravam a linha. Assim o histórico não depende do navegador e vale também para quem aplica por outro cliente. A engine passa a devolver no resultado aplicado `changes` (os mesmos trechos da prévia, `agent_loop.diff_files`), `request`, `cost_usd` e `steps`; o interpretador simples devolve os trechos do que trocou.
3. **Rotas só de leitura**: `GET /api/sites/<domínio>/agent/history` (lista sem os trechos, 50 por página) e `GET .../agent/history/<id>` (com os trechos), ambas só para o dono ou o administrador, como as rotas do Agente.
4. **Prévia fiel (verificação de efeito)**: depois das edições, a engine compara o texto estático dos elementos com `id` da página antes e depois e procura nos scripts atribuições (`getElementById("x")`/`$("x")` seguido de `.textContent=`/`.innerText=`/`.innerHTML=`) cujo valor não contém o texto novo. Se achar, o loop devolve ao modelo "o texto de #x é reescrito pelo script na linha N; altere lá também" (até 3 lembretes, como na verificação de ligação); se ele ainda assim terminar, a prévia traz `warnings` e o painel mostra "Atenção" ao lado de Aplicar. O painel não mexe no cache do iframe (o servidor serve com `no-cache` e `ETag`).
5. **Aplicar bloqueado**: um `agentBusy` único, ligado a `sendInstruction`, `answerAgent`, `applyAgentPreview` e `discardAgentPreview`, que desabilita o botão do formulário, o campo e os botões de resposta, com `aria-busy` e uma barra `role="progressbar"` indeterminada e o contador de segundos. O texto do campo só é limpo quando o pedido termina bem. O servidor também recusa um segundo pedido do mesmo site enquanto outro roda (a trava `site:<domínio>` já existe; hoje devolve 409, que o painel passa a explicar).

## Risks / Trade-offs

- Os trechos guardados contêm texto da página do dono (pode ter dado pessoal de exemplo): ficam no banco do dono, saem com o site e com a conta, e nunca vão para o log de uso nem para um provedor.
- O limite de 120 s de `run_site_agent` é menor que o teto composto da IA (200 s): um pedido grande pode ser cortado pelo servidor antes de terminar. A tarefa 4.4 mede e, se confirmar, alinha os dois.
- A verificação de efeito é heurística (padrões de atribuição comuns); um script que monta o texto de outro jeito escapa. Ela só acrescenta um lembrete e um aviso, nunca bloqueia a alteração.
