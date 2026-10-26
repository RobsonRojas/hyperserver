# Tasks: add-site-content-editor

## 1. Modelo e API de conteúdo

- [x] 1.1 Migração aditiva: `content_version` em sites e tabela `content_audit` (ator, site, campos, versão, origem, timestamp)
- [x] 1.2 Criar `ai-landing-engine/content_api.py` com `read_content` e `apply_content`, reutilizando `validate_data`, normalização de cor/href e snapshot/restore
- [x] 1.3 Definir descritor de seções/campos (tipo, obrigatoriedade, limites) devolvido na leitura e usado pela UI
- [x] 1.4 Endpoint `GET /api/sites/<id>/content` com checagem de dono/admin e versão atual
- [x] 1.5 Endpoint `PUT /api/sites/<id>/content` com `If-Match`/versão, erro por campo, `409` em conflito e `flock` por site
- [x] 1.6 Invocar a engine pelo helper shell-free com JSON por stdin/stdout e timeout; mapear erros para respostas seguras
- [x] 1.7 Registrar auditoria a cada escrita aceita e incrementar `content_version`

## 2. Preview e re-render

- [x] 2.1 Implementar preview em cópia temporária com token de curta duração, acesso restrito ao dono e limpeza automática
- [ ] 2.2 Implementar mapa campo → páginas afetadas e re-render seletivo com fallback para render completo
- [x] 2.3 Enfileirar o re-render quando a fila de jobs estiver disponível; caso contrário, executar com timeout e reportar as páginas atualizadas
- [x] 2.4 Garantir que falha de render preserve o release anterior e reporte erro ao dono

## 3. Interface do editor

- [x] 3.1 Adicionar rota e navegação do editor a partir da lista de sites no dashboard
- [x] 3.2 Renderizar formulários a partir do descritor: título, header (texto/cor), textos, menu e itens
- [x] 3.3 Implementar CRUD e reordenação de itens de catálogo com drawer e validação por campo
- [x] 3.4 Exibir erros do servidor por campo, estado "sujo", confirmação ao sair e tratamento de `409`
- [x] 3.5 Integrar preview em iframe e atualização da URL de preview
- [ ] 3.6 Adicionar token CSRF e rate limit nas chamadas de escrita

## 4. Testes e validação

- [x] 4.1 Testes unitários de `content_api`: validação, campos desconhecidos, URL insegura, cor inválida e atomicidade
- [ ] 4.2 Testes de contrato entre o descritor/UI e `validate_data`
- [ ] 4.3 Testes E2E: edição de header e item, re-render seletivo, `409` em conflito, permissão de não-dono e preview sem publicar
- [ ] 4.4 Teste de funcionamento com `LLM_ENABLED=false`
- [ ] 4.5 Atualizar README/painel e validar acessibilidade básica dos formulários (labels, foco, erros)
