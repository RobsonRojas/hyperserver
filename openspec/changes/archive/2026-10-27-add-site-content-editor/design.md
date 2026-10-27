# Design: add-site-content-editor

## Context

O painel é uma SPA (`admin-panel/index.html`) servida pelo edge; o conteúdo do site vive embutido no código gerado e é lido/escrito por `ai-landing-engine/site_agent.py` (validação em `validate_data`, mutações `change_header_*`, `change_text`, `update_item`, `add/remove_menu_entry`, snapshot/restore atômico). Hoje não há endpoint estruturado: só o agente por linguagem natural e o CLI. Ver `proposal.md` para a motivação.

## Goals / Non-Goals

**Goals:**
- CRUD estruturado de configuração, textos, menu e itens, com a mesma validação do agente.
- Preview antes de publicar e re-render apenas das páginas afetadas.
- Concorrência segura e trilha de auditoria.
- Funcionar com o LLM desligado.

**Non-Goals:**
- Edição livre de HTML/CSS/JS (continua no agente, sob o contrato de ferramentas).
- Editor visual drag-and-drop/wysiwyg completo.
- Versionamento histórico com rollback de conteúdo (a auditoria registra metadados; histórico completo é evolução futura).
- Upload de mídia/gestão de assets (fica para depois).

## Decisions

### D1 — API estruturada sobre a engine Python, sem reimplementar o schema
Novo módulo `ai-landing-engine/content_api.py` com `read_content(site_dir)` e `apply_content(site_dir, payload)`; o edge o invoca pelo helper de subprocesso sem shell, enviando JSON por **stdin** (nunca por argv) e recebendo JSON por stdout. Erros de validação retornam `{field: message}` a partir do mesmo `validate_data` usado pelo agente; a escrita usa `_snapshot`/`_restore` para atomicidade. `read_content` devolve apenas as chaves editáveis (não o arquivo inteiro).
- *Alternativas:* (a) reimplementar o schema em C++ — duplicação e risco de divergência; (b) chamar `site_agent apply_instruction` com texto gerado pela UI — frágil e perde erros por campo; (c) expor o parser JS do site como fonte da verdade no browser — não confiável.
- Uma única fonte de validação (Python) garante que editor e agente aceitem exatamente os mesmos valores.

### D2 — Concorrência por versão + lock de site
Cada site recebe `content_version` (inteiro monotônico) no banco. `GET` devolve `version`; `PUT` exige `If-Match`/`version`; a atualização é `UPDATE ... WHERE id=? AND content_version=?` e retorna `409` com a versão atual em conflito. O edge adquire `flock` no diretório do site durante a escrita para serializar com o agente e com jobs de render.
- *Alternativas:* (a) last-write-wins — perde edição silenciosamente; (b) lock otimista só no banco — não protege o arquivo contra o agente; (c) lock pessimista por sessão — UX pior e trava esquecida.

### D3 — Preview em diretório temporário com token de curta duração
`POST /api/sites/<id>/preview` aplica o payload em uma cópia temporária do site, renderiza as páginas afetadas e devolve uma URL `/site-preview/<token>` servida pelo edge com TTL (ex.: 10 min), acessível só ao dono. Nada é publicado e o diretório temporário é removido ao expirar.
- *Alternativas:* (a) preview no browser via JS — não reproduz o render real; (b) preview sobrescrevendo e revertendo — janela de exposição inaceitável; (c) iframe do site atual — não mostra a mudança.

### D4 — Re-render seletivo reutilizando o mapa do agente
O `apply_content` retorna a lista de páginas afetadas por campo (header/menu → todas; texto de seção → página correspondente; item → página do item + catálogo). Se o campo não tiver mapa conhecido, faz re-render completo. Com `site-generation-jobs` disponível, o re-render é enfileirado; sem ele, executa de forma síncrona com timeout e a resposta informa as páginas atualizadas.
- *Trade-off:* o mapa afetado é uma heurística; o fallback completo garante consistência.

### D5 — UI dirigida por metadados
O painel renderiza os formulários a partir de um descritor devolvido por `read_content` (`sections[]`, `fields[]` com `type: text|textarea|color|url|number`, validações e limites). Itens de catálogo usam lista com criação/edição/remoção/reordenação e um drawer por item. A UI mantém estado "sujo", bloqueia navegação com alterações não salvas e mostra erros por campo vindos do servidor.
- *Alternativas:* formulários hardcoded por template — quebra a cada template novo; editor JSON cru — ruim para o cliente final.

### D6 — Auditoria e permissões
Tabela `content_audit` (`site_id`, `actor_id`, `fields_json` só com nomes, `version`, `created_at`, `source` = `editor|agent|admin`). Requisições de escrita exigem sessão do dono (ou admin), token CSRF e rate limit por usuário; o editor não altera permissões de domínio nem plano.

### D7 — Proteção contra CSRF (decisão registrada)
As escritas do editor usam `Authorization: Bearer <token>` e não cookies de sessão. Um navegador não anexa esse cabeçalho a requisições disparadas por outro site, então não existe o vetor clássico de CSRF que o token de formulário cobre. Por isso o editor **não** emite token CSRF. A proteção das escritas é a autenticação por Bearer, a verificação de dono, a versão otimista (409) e o limite de requisições por usuário. Observação: o token de sessão fica em `localStorage`; um XSS é um risco maior que CSRF e está fora desta mudança.

## Risks / Trade-offs

- [Divergência entre schema Python e UI] → o descritor é gerado a partir do schema e há teste de contrato que valida o payload do editor contra `validate_data`.
- [Escrita concorrente com o agente] → `flock` + versão otimista; conflito retorna `409` com instrução de recarregar.
- [Preview consome CPU/disco] → limite por usuário, TTL curto e limpeza periódica.
- [Render seletivo incompleto] → fallback para render completo quando o mapa não cobre o campo.
- [Itens muito numerosos degradam a UI] → paginação/limite por site e validação do tamanho do payload.

## Migration Plan

1. Migração aditiva de `content_version` e `content_audit`; backfill `content_version=1` para sites existentes.
2. Publicar `content_api.py` + endpoints de leitura (somente leitura) e validar contra sites reais.
3. Habilitar escrita e UI por feature flag (`CONTENT_EDITOR_ENABLED`).
4. Migrar o re-render para a fila quando `site-generation-jobs` estiver disponível.
- **Rollback:** desligar a flag; nenhuma alteração de dados existente; auditoria e versão permanecem compatíveis com o agente.
