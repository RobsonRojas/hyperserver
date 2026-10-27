# Proposal: add-site-content-editor

## Why

Hoje o conteúdo de um site só muda por CLI (`site_agent.py`) ou por instrução ao agente; o cliente final não tem como editar textos, menu, cores e itens de catálogo no painel. A análise classifica isso como oportunidade O9/P1.7: o modelo de dados já está embutido no site e o re-render seletivo existe, então expor um editor estruturado no dashboard aumenta retenção e reduz dependência do agente para tarefas triviais, sem aumentar o risco de edição livre.

## What Changes

- **Editor de conteúdo por site**: telas no dashboard para editar título, header (texto/cor), textos editáveis, entradas de menu e itens de catálogo (criar, editar, remover, reordenar).
- **Validação no mesmo contrato do agente**: toda alteração passa pelo `DATA_SCHEMA` e pelas mutações determinísticas do `site_agent`, com mensagens de erro por campo; o editor não escreve HTML livre.
- **Preview e re-render**: pré-visualização da página afetada e re-render seletivo após salvar, com indicação de quais páginas foram atualizadas.
- **Permissões e concorrência**: somente o dono do site edita; alterações concorrentes são detectadas por versão/`updated_at` para evitar sobrescrita silenciosa.
- **Trilha de auditoria**: registrar autor, site, campos alterados e horário de cada edição, sem logar conteúdo sensível.
- **Sem regressão do agente**: o agente continua usando as mesmas mutações; o editor é uma interface adicional, não substitui o customizador por IA.

## Capabilities

### New Capabilities

- `site-content-editor`: edição estruturada do conteúdo do site pelo dashboard (configuração, menu, textos e catálogo), com validação, preview, re-render, controle de concorrência e auditoria.

### Modified Capabilities

- `user-dashboard`: o dashboard passa a oferecer acesso ao editor de conteúdo de cada site do usuário.

## Impact

- **UI**: `admin-panel/` com novas telas/formulários e chamadas de API; navegação a partir da lista de sites.
- **API**: endpoints de leitura/escrita da configuração e dos itens por site, com validação e ETag/versão.
- **Código**: reutilização de `site_agent.py` (`read_site_data`, `read_site_meta`, mutações e re-render) expostas por um caminho estruturado.
- **Testes**: E2E de CRUD, validação por campo, concorrência, permissão, re-render e auditoria; o site permanece intacto em erro de validação.
