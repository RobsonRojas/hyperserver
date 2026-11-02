## Why

No editor de conteúdo do painel, o dono do site só vê o efeito de uma alteração depois de clicar em "Pré-visualizar". O pedido é que a pré-visualização seja automática durante a edição. Hoje o iframe fica vazio até o primeiro clique, e cada nova alteração deixa a pré-visualização desatualizada sem aviso.

Fazer isso apenas com um gatilho a cada tecla não funciona com o backend atual, por três motivos verificados no código. Cada pré-visualização copia a pasta inteira do site e inicia um processo Python (`handle_content_preview` em `edge-host/src/routes.h`). O limite de taxa é o mesmo bucket `content-write:<usuário>` do salvar, então previews automáticos esgotariam o limite e bloqueariam o botão Salvar. E, ao receber erro de validação (422), o painel move o foco para o primeiro campo inválido (`applyEditorErrors`), o que tiraria o foco de quem está digitando se isso acontecesse sozinho.

## What Changes

- O editor atualiza a pré-visualização sozinho após o usuário parar de editar (atraso curto), sem clicar em nenhum botão.
- Ao abrir o editor, o iframe já mostra o site publicado atual, em vez de ficar vazio.
- Só uma requisição de pré-visualização roda por vez; alterações feitas durante uma requisição geram uma única nova atualização ao final.
- Um indicador mostra o estado ("Atualizando…", "Atualizado", "Pré-visualização não atualizada").
- Erro de validação durante a digitação não tira o foco nem apaga a última pré-visualização válida: os erros aparecem nos campos, e a pré-visualização anterior permanece.
- O botão "Pré-visualizar" continua como atualização manual imediata.
- Backend: limite de taxa próprio para pré-visualização (separado do de salvar) e uma única cópia de pré-visualização por usuário e site, substituindo a anterior, para limitar disco e CPU.
- Sem **BREAKING**: o contrato `POST /api/sites/<domínio>/content/preview` não muda.

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities

- `site-content-editor`: o requisito "Preview and Selective Re-render" passa a exigir pré-visualização automática durante a edição, com o site publicado exibido ao abrir e sem prejudicar o salvar.

## Impact

- `admin-panel/index.html`: observação do modelo do editor com atraso, fila de uma requisição, indicador de estado, tratamento de erros sem foco.
- `edge-host/src/routes.h`: bucket de taxa de pré-visualização e substituição da cópia anterior por usuário e site.
- `tests/browser/` e `tests/`: caso de edição com pré-visualização automática, e teste de limite de taxa independente do salvar.
- `ops/SECRETS.md` ou `ops/` se o limite for configurável por variável de ambiente.
