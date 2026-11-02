## Context

Veja `proposal.md` (Why). O editor é um componente Vue em `admin-panel/index.html`: `editor.model` guarda o conteúdo em edição, `editorDirty` compara com o original, e `previewEditor()` faz `POST /api/sites/<domínio>/content/preview` e troca `editor.previewUrl` (o iframe usa `:key` na URL, então recarrega). No servidor, `handle_content_preview` valida a versão, copia `output/<domínio>` para um diretório novo com token aleatório, roda `content_api.py apply` sobre a cópia e devolve a URL; cópias expiradas são varridas a cada requisição. A taxa usa o bucket `content-write:<usuário>`, o mesmo do salvar.

## Goals / Non-Goals

**Goals:**
- Pré-visualização atualizada sozinha após a edição, sem sobrecarregar o servidor.
- Salvar nunca é bloqueado por previews automáticos.
- Digitar nunca perde o foco por causa de um preview.

**Non-Goals:**
- Pré-visualização a cada tecla ou em tempo real por WebSocket.
- Renderizar a pré-visualização no navegador (o HTML vem do renderizador do servidor, que é a fonte única).
- Mudar o contrato da API de pré-visualização ou o formato de URL `/site-preview/<token>/`.

## Decisions

- **Atraso (debounce) de cerca de 800 ms depois da última alteração**, no navegador, observando `editor.model` em profundidade. Alternativa: atualizar a cada alteração. Descartada: cada requisição copia o site e inicia Python. Alternativa: atualizar só ao sair do campo (blur). Descartada: quem digita em um campo longo não vê nada até sair dele. O valor fica numa constante, ajustável.
- **Uma requisição por vez, com coalescência.** Uma variável de estado "em andamento" e outra "pendente": se o modelo mudar durante uma requisição, ao terminar roda uma única nova com o conteúdo mais recente. Resposta de uma requisição antiga nunca sobrescreve uma mais nova. Alternativa: cancelar a requisição em voo. Descartada: o servidor já está trabalhando, e cancelar não economiza nada.
- **Modo silencioso para erros 422 no automático.** `applyEditorErrors` ganha um parâmetro para não mover o foco nem trocar a mensagem do formulário; a última pré-visualização válida permanece e o indicador mostra "não atualizada". O botão manual mantém o comportamento atual.
- **Ao abrir, o iframe aponta para `/site/<domínio>/index.html`** (site publicado), sem chamar a API. Só depois da primeira edição passa a usar o token de pré-visualização. Alternativa: gerar uma pré-visualização ao abrir. Descartada: custo desnecessário quando nada mudou.
- **Bucket de taxa próprio `content-preview:<usuário>`**, mais folgado que o de salvar. Alternativa: aumentar o `content-write`. Descartada: enfraquece a proteção do salvar. O limite sai de uma variável de ambiente com padrão no código, no mesmo estilo dos demais limites.
- **Uma cópia de pré-visualização por usuário e site.** Antes de criar a nova, o servidor remove a anterior do mesmo usuário e site. Alternativa: confiar só no TTL. Descartada: com atualização automática, o disco cresceria uma cópia do site por atualização até o TTL. O token continua novo a cada pré-visualização, preservando o modelo de capacidade atual.
- **Botão "Pré-visualizar" mantido** como atualização manual imediata, que também ignora o atraso pendente.

## Risks / Trade-offs

- [O iframe recarrega e perde a posição de rolagem a cada atualização] → aceito nesta change; registrar como melhoria futura (preservar rolagem ou usar dois iframes alternados).
- [Pré-visualização atrasa em sites grandes, pois a cópia é de todo o site] → o indicador deixa claro o estado; medir tempo de resposta e, se necessário, copiar só os arquivos HTML em mudança.
- [Várias abas do mesmo usuário e site] → a substituição da cópia anterior pode invalidar a pré-visualização de outra aba; a aba afetada mostra "não atualizada" e refaz no próximo ciclo.
- [Conflito de versão (409) durante o automático] → mostrar o aviso de conflito já existente e parar os automáticos até o recarregamento.

## Migration Plan

1. Implementar o backend (bucket e substituição) e o painel; testar com `tests/browser/run.sh`.
2. Publicar a release e fazer o deploy com `ops/setup-and-deploy.sh deploy`.
3. Validar no navegador: abrir o editor, ver o site publicado, editar e ver a atualização sem clicar.
4. Rollback: `ops/rollback.sh`; sem migração de dados. A pré-visualização manual continua funcionando.
