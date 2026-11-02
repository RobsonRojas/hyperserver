## 1. Backend

- [x] 1.1 Em `edge-host/src/routes.h`, usar um bucket de taxa `content-preview:<usuário>` em `handle_content_preview`, separado de `content-write`, com limite configurável por variável de ambiente e padrão no código
- [x] 1.2 Antes de criar uma nova pré-visualização, remover a anterior do mesmo usuário e site (registrar o dono e o domínio no diretório da pré-visualização)
- [x] 1.3 Teste: muitas pré-visualizações seguidas não consomem o limite do salvar, e só existe uma cópia por usuário e site

## 2. Painel: atualização automática

- [x] 2.1 Em `admin-panel/index.html`, observar `editor.model` em profundidade e disparar a pré-visualização após o atraso (constante de cerca de 800 ms), apenas quando houver alterações
- [x] 2.2 Implementar a fila de uma requisição por vez com coalescência e descarte de respostas antigas
- [x] 2.3 Ao abrir o editor, apontar o iframe para `/site/<domínio>/index.html` até a primeira edição
- [x] 2.4 Adicionar o indicador de estado ("Atualizando…", "Atualizado", "Pré-visualização não atualizada") perto do iframe
- [x] 2.5 Tornar `applyEditorErrors` silencioso no modo automático: mostrar erros nos campos sem mover o foco e manter a última pré-visualização válida
- [x] 2.6 Parar os automáticos em caso de conflito 409 até o recarregamento, e manter o botão "Pré-visualizar" como atualização imediata

## 3. Testes e validação

- [x] 3.1 Em `tests/browser/`, caso que edita um campo e confirma que o iframe muda sem clicar em "Pré-visualizar"
- [x] 3.2 Caso de digitação rápida: uma única requisição por vez e a última pré-visualização reflete o conteúdo final
- [x] 3.3 Caso de campo inválido: o foco permanece no campo e a pré-visualização anterior continua visível
- [x] 3.4 Rodar `tests/browser/run.sh` e a suíte `tests/` completa

## 4. Release

- [ ] 4.1 Fazer o deploy e validar no navegador em `https://usuario.ideiasemacao.com.br` (abrir editor, editar, ver a atualização automática, salvar)
