## Why

Um cliente quer um aplicativo web simples, mais que uma landing page: uma tela inicial com dois botões e, ao clicar em um deles, uma segunda tela com um formulário diferente para cada botão. Os leads preenchem o formulário, anexam arquivos e tudo chega a um CRM onde o cliente gerencia os contatos. Hoje a plataforma tem formulários e um CRM cifrado (change `add-crm-module`), mas não tem campo de arquivo, não tem template com esse fluxo e não tem tela de gestão do CRM (só API).

## What Changes

- **Template `triagem`**: duas telas estáticas. A tela inicial mostra dois botões; cada botão abre a tela do seu formulário (sem JavaScript, por âncora/página; com JavaScript, troca de tela sem recarregar). Cada formulário é um formulário do CRM existente, ligado por `form_id`.
- **Campo `file` nos formulários do CRM**: novo tipo de campo, envio `multipart/form-data` em `POST /crm/<domínio>/<form_id>`, com limite de quantidade e tamanho, lista de tipos permitidos verificada pelo conteúdo (não só pela extensão), cifra por site com a mesma DEK, download autenticado pelo dono, e remoção junto com o registro (retenção, exclusão em lote, apagar o site).
- **Tela de gestão do CRM no `admin-panel`**: o painel já tem uma tela de CRM (`#/crm` em `admin-panel/index.html`: lista, filtros, detalhe, status, notas, CSV, formulários, auditoria). Esta change a estende em vez de criar outra: anexos e download no detalhe, campo `file` no editor de formulários, filtro por formulário, aviso de CRM desligado e a ação de criar os formulários da triagem.
- Sem mudança em `lead_form.py` (formulário legado por e-mail).

## Capabilities

### New Capabilities
- `intake-template`: template de site com tela inicial de dois botões e um formulário do CRM por botão.
- `crm-file-attachments`: campo de arquivo nos formulários do CRM, do envio ao descarte.
- `crm-management-ui`: tela do dono para gerenciar registros do CRM e seus anexos.

### Modified Capabilities
<!-- Nenhuma: o spec do CRM ainda está na change add-crm-module e não foi sincronizado para openspec/specs/. -->

## Impact

- `ai-landing-engine`: `crm_forms.py` (tipo `file`, normalização, render com `enctype`), `templates/triagem/`, `templates/catalog.json`.
- `edge-host`: `crm_routes.h` (parser multipart, download), `crm.h` (blobs cifrados), nova migração para a tabela de anexos, `host_routing.h` se preciso.
- `admin-panel`: `index.html` (tela de CRM existente estendida; sem página nova).
- Depende de `add-crm-module` (o CRM base, ainda com a tarefa 8.4 aberta). Requer `CRM_MASTER_KEY` ativo.
- Nova superfície de ataque: upload de arquivos de visitantes anônimos. Ver `design.md`.
