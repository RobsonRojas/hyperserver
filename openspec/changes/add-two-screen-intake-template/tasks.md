## 1. Campo `file` no motor de formulários
- [x] 1.1 `crm_forms.py`: tipo `file` em `FIELD_TYPES`, opções `max_files`/`max_bytes`/`accept`, normalização e testes em `tests/test_crm_forms.py`
- [x] 1.2 Render do formulário com `enctype="multipart/form-data"` e `<input type="file">`; página continua funcionando sem JavaScript

## 2. Ingestão multipart no edge
- [x] 2.1 Parser multipart mínimo (ou biblioteca vendorizada) com testes de fronteira, parte malformada e tamanho
- [x] 2.2 Limite global `CRM_MAX_UPLOAD_BYTES` (padrão 8 MB, nunca acima de `EDGE_MAX_BODY_BYTES`) com `413`. Acima do teto HTTP quem recusa é a camada HTTP, pelo `Content-Length`, e o cliente pode ver a conexão resetada em vez do 413 (comportamento anterior desta change, igual para qualquer rota)
- [x] 2.3 Lista fechada de tipos e detecção por magic number; ignorar `Content-Type` do cliente
- [x] 2.4 Migração `crm_attachments` (SQLite e Postgres) e gravação cifrada com a DEK do site e AAD do registro
- [x] 2.5 Campos obrigatórios de arquivo e erros por campo na resposta

## 3. Download e ciclo de vida
- [x] 3.1 `GET .../records/<id>/files/<fid>` com `owns_site`, `attachment`, `nosniff` e auditoria
- [x] 3.2 Apagar anexos junto com registro (individual, em lote, retenção, apagar site)
- [x] 3.3 Cota de armazenamento de anexos por site (`CRM_SITE_STORAGE_BYTES`, padrão 256 MB; acima dela o envio recebe `507` e a recusa vai para a auditoria)

## 4. Template `triagem`
- [x] 4.1 `templates/triagem/` (render, style, app.js, data, template.json) e entrada em `catalog.json`
- [x] 4.2 Duas telas, dois botões, cada um ligado a um `form_id`; fallback sem JavaScript
- [x] 4.3 Botão sem formulário publicado (CRM desligado, formulário despublicado ou removido) vira escolha "indisponível" em vez de link para tela vazia. A ligação botão-formulário é a página do formulário (`form.page`); o `site.screens` do template indica o modelo de formulário sugerido para cada tela
- [x] 4.4 `tests/test_site_templates.py`: render, ligação botão-formulário, CRM desligado

## 5. Tela de gestão do CRM (estende a tela `#/crm` já existente em `admin-panel/index.html`)
- [x] 5.1 Filtro por formulário (o backend já aceitava `form=`); lista, status, busca e paginação já existiam
- [x] 5.2 Detalhe do registro com a lista de anexos (nome, tipo, tamanho); edição de status e notas já existia
- [x] 5.3 Download de anexos pelo painel (token em cabeçalho, arquivo salvo por blob) e campo `file` no editor de formulários (quantidade e MB por arquivo); exportação CSV já existia
- [x] 5.4 Aviso de CRM desligado na aba de registros, mantendo os registros já recebidos disponíveis ao dono
- [x] 5.5 Ação "Criar formulários da triagem" (só em sites do template `triagem`, desabilitada com o CRM desligado): cria e publica os formulários das telas que ainda não têm um. Os ids são gerados pelo edge, por isso a criação não ocorre ao instanciar o site no motor Python
- [x] 5.6 `tests/test_crm_panel.py`: a tela num Chrome headless real (driver CDP em Node, sem dependências), com testes de criação da triagem, opções do campo `file`, anexo e download, filtro por formulário e CRM desligado

## 6. Testes e validação
- [x] 6.1 `tests/test_crm_attachments.py` ponta a ponta: envio válido, executável disfarçado, arquivo grande, outro usuário, sem texto claro no armazenamento, retenção
- [x] 6.2 Teste e2e do fluxo (`test_whole_flow_from_the_site_to_the_owner_download`): o dono cria os formulários no painel, o lead vê os dois botões e envia a tela A com arquivo, o dono encontra o registro e baixa o arquivo, nada legível em repouso
- [x] 6.3 Documentar variáveis e limites em `docs/` e no README
- [ ] 6.4 Validar em produção depois da tarefa 8.4 de `add-crm-module`
