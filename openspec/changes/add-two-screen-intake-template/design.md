## Context

O CRM (`add-crm-module`) já recebe `POST /crm/<domínio>/<form_id>` com corpo de formulário, grava registros cifrados por site (DEK por site, índices cegos, auditoria encadeada) e expõe API de gestão. Não há parser multipart nem armazenamento de arquivos. O edge é C++ com SQLite/Postgres; o site publicado é estático.

## Goals / Non-Goals

**Goals:** fluxo de duas telas com formulários distintos; upload seguro de arquivos de visitantes anônimos; gestão pela web.
**Non-Goals:** editor visual de telas; pagamentos; assinatura digital; varredura de malware com serviço externo (ver riscos); mudar o formulário legado `lead_form.py`.

## Decisions

### D1. Template estático, sem lógica de servidor
`templates/triagem/render.py` gera `index.html` (dois botões) e uma página por formulário (`formulario-a.html`, `formulario-b.html`). Os botões são links; com JS, `app.js` só faz a transição. O CRM injeta cada formulário na sua página por `form.page`, como hoje. Alternativa descartada: uma única página com formulários ocultos, que quebra sem JavaScript.

### D2. Arquivos em tabela própria, cifrados com a DEK do site
Nova tabela `crm_attachments` (site, registro, id do anexo, nome original cifrado, tipo detectado, tamanho, blob cifrado com AES-GCM e AAD ligado ao registro). O registro guarda só os ids dos anexos. Apagar o registro apaga os blobs; apagar o site apaga a DEK (crypto-shredding), como já ocorre. Alternativa descartada: arquivos em disco, pois exigem outro ciclo de backup e remoção.

### D3. Limites e validação no edge, antes de gravar
Limites por campo (`max_files`, `max_bytes`) e globais (`CRM_MAX_UPLOAD_BYTES`, padrão 10 MB por pedido). Tipos permitidos por lista fechada (PDF, PNG, JPEG, DOCX, XLSX, TXT); o tipo é conferido pelos bytes iniciais (magic number), e o `Content-Type` do cliente é ignorado. Nome original nunca vira caminho: o armazenamento usa id aleatório. Corpo maior que o limite é recusado com `413` antes de ler tudo.

### D4. Download só pelo dono, sempre como anexo
`GET /api/sites/<domínio>/crm/records/<id>/files/<fid>` com autenticação e `owns_site`, cabeçalhos `Content-Disposition: attachment`, `X-Content-Type-Options: nosniff` e `Content-Type: application/octet-stream`. Cada download vai para a auditoria.

### D5. Estender a tela de CRM que o painel já tem
O `admin-panel/index.html` já traz a tela `#/crm` (Vue vendorizado). Ela ganha anexos com download, opções do campo `file`, filtro por formulário, aviso de CRM desligado e a criação dos formulários da triagem. Só se usam classes Tailwind que já estão no CSS compilado, então não há build novo. Uma página separada duplicaria lista, filtros, edição e auditoria. O download usa `fetch` com o token em cabeçalho e salva um blob; o token nunca vai em URL.

## Risks / Trade-offs

- **Arquivo malicioso de anônimo.** Mitigado por lista fechada, magic number, cifra, download forçado e sem execução no servidor. Não há antivírus; se o cliente exigir, plugar ClamAV como tarefa futura.
- **Abuso de espaço.** Mitigado por limite por pedido, cota diária do CRM já existente e limite de armazenamento por site.
- **Multipart em C++ feito à mão é fonte clássica de bug.** Mitigado por parser mínimo com testes de fronteira, tamanhos e partes malformadas; avaliar biblioteca já vendorizada antes de escrever.
- **Dependência de `add-crm-module`.** Esta change só vale em produção depois da validação 8.4 dele.
