## Why

Hoje um site só captura "leads" simples (nome, e-mail, telefone, mensagem), guardados em texto puro na tabela `leads` e sem gestão além de listar, exportar e apagar. Donos de sites que vendem serviços precisam de um CRM: formulários próprios, dados organizados por site, acompanhamento de cada contato e a garantia de que dados pessoais de visitantes ficam protegidos. O administrador da plataforma precisa enxergar e operar tudo isso com rastreabilidade completa.

## What Changes

- **Módulo CRM por site**: o dono liga ou desliga o CRM na criação ou na edição do site. Desligado, nenhum formulário é gerado e o endpoint de envio responde como se o site não existisse.
- **Formulários do CRM**: o dono cria um formulário a partir de um **template** do catálogo (contato, orçamento, agendamento, newsletter, suporte) e o personaliza (campos, rótulos, obrigatoriedade, tipos, opções, texto de consentimento, redirecionamento, retenção). O site gerado renderiza o formulário com token assinado, campo isca e acessibilidade.
- **Edge function de ingestão em C++**: `POST /crm/{host}/{form_id}`. Valida origem (`Origin`/`Referer` contra o domínio do site e domínios próprios verificados), pertencimento (formulário → site → dono → CRM ligado → plano com a função), esquema do formulário campo a campo, token assinado de uso único, limites de tamanho e de taxa, e só então grava. Roda nos workers já existentes, em paralelo, e cada registro vai para o **banco isolado do site** (um arquivo SQLite por site), de modo que sites diferentes não disputam trava de escrita.
- **Criptografia em repouso**: todo dado do visitante é cifrado com AES-256-GCM, com chave própria por site (envelope: a chave do site é cifrada pela chave mestra `CRM_MASTER_KEY`), nonce por registro e contexto autenticado que amarra site, formulário e registro. Busca por igualdade em e-mail e telefone usa índice cego (HMAC), sem guardar o valor.
- **Gestão do dono**: vê apenas os CRMs dos sites que possui. Lista com busca, filtros (formulário, status, etiqueta, período), paginação, ver, editar status, etiquetas e notas, apagar, exportar CSV e apagar em lote.
- **Gestão do administrador**: vê os CRMs de todos os sites e donos, com busca, filtro por dono, site, formulário, status e período, edição, exclusão, transferência de propriedade em caso de troca de dono, trilha de auditoria, retenção e rotação de chaves.
- **Log de auditoria do CRM**: toda ação sobre dados de CRM (envio, leitura de registro, listagem, exportação, edição, exclusão, mudança de configuração, rotação de chave, falha de acesso negada) entra em uma cadeia de hash que não pode ser alterada sem quebrar a verificação. O log nunca contém dados pessoais, só identificadores, nomes de campos e resultado.
- **Plano**: a função `crm` entra nas funções liberadas por plano (como `form_leads`).
- O módulo de leads atual (`lead-capture`) continua funcionando sem mudança.

## Capabilities

### New Capabilities
- `crm-site-module`: habilitar o CRM por site, catálogo de templates de formulário, personalização do formulário, renderização no site gerado e função de plano.
- `crm-ingest-edge`: endpoint público de ingestão no edge em C++, com validação de origem e pertencimento, defesas contra abuso e gravação paralela nos bancos por site.
- `crm-data-protection`: criptografia em repouso com chave por site, índice cego, gestão e rotação de chaves, isolamento por site, retenção e apagamento.
- `crm-records-management`: gestão de registros pelo dono (somente seus sites) e pelo administrador (todos), com busca, filtros, edição, exclusão, exportação e operações em lote.
- `crm-audit-log`: registro à prova de adulteração de todas as ações sobre dados de CRM e consulta por dono (os seus sites) e administrador (todos).

### Modified Capabilities
<!-- Nenhuma exigência existente muda: o CRM é novo e não altera lead-capture. -->

## Impact

- **Edge (`edge-host/`)**: novos `crm.h` (ingestão, cifra, bancos por site, gestão, auditoria), rotas em `routes.h`, migração `031_crm.sql` (metadados no banco principal: formulários, configurações, chaves de site cifradas, auditoria encadeada), job de retenção e de limpeza de tokens usados no `lead_worker_tick`, variáveis `CRM_MASTER_KEY`, `CRM_ENABLED`, `CRM_DATA_DIR`. Usa OpenSSL (já ligado), sem dependência nova.
- **Engine (`ai-landing-engine/`)**: `crm_forms.py` (catálogo de templates, normalização, renderização e token), integração com `site_render.py` e com as configurações do site.
- **Painel (`admin-panel/index.html`)**: telas do dono (ligar CRM, construtor de formulário, registros) e do administrador (todos os CRMs, busca, edição, auditoria).
- **Operação**: gerar e guardar `CRM_MASTER_KEY` em `/etc/superserver/edge.env`, diretório de dados com modo 0700, backup dos arquivos por site junto com o da chave (sem a chave os dados são irrecuperáveis por projeto), `verify` confere a chave e o diretório.
- **Risco principal**: perder a chave mestra apaga o CRM de todos os sites. A mitigação (cópia da chave fora do servidor e rotação com versão de chave) faz parte do desenho e das tarefas.
