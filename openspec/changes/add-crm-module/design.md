## Context

O edge (`edge-host`) é C++ com workers em processos (fork), SQLite em WAL no banco principal e o módulo de leads atual (`/forms/{host}`, token HMAC derivado de `DEPLOY_SECRET`, auditoria encadeada `admin_audit`). Os sites são páginas estáticas geradas pelo engine Python e servidas sem código por visitante. O CRM reaproveita esses mecanismos, mas guarda dados cifrados e isolados por site, que o módulo de leads não faz.

## Goals / Non-Goals

**Goals:** ingestão robusta e paralela, isolamento total entre sites, dados pessoais cifrados em repouso, gestão completa (dono e administrador), auditoria à prova de adulteração, sem dependência nova.

**Non-Goals:** substituir `lead-capture` (continua igual), campanhas de e-mail, funil de vendas com automações, integrações externas (webhooks de saída ficam para uma change futura), cifra no cliente (o servidor precisa ler os dados para o painel).

## Decisions

### D1. Um arquivo SQLite por site (paralelismo e isolamento)
`$CRM_DATA_DIR/<sha256(domínio)[0:32]>.sqlite`, diretório 0700, arquivos 0600. O nome vem do hash do domínio já validado (`api::valid_domain`), nunca de texto do usuário, então não há travessia de caminho. Os workers já são processos paralelos; com um arquivo por site, escritas de sites diferentes não disputam a trava de escrita do SQLite. Cada pedido abre o arquivo do site (`busy_timeout` 2 s): abrir um SQLite local custa microssegundos, e um cache de conexões teria de lidar com arquivos apagados por outro worker. Se a trava não sair no prazo, a resposta é `503` com `Retry-After`, sem registro parcial. *Alternativa descartada:* tabela única no banco principal, que serializa todas as escritas de todos os sites e mistura os dados.

### D2. Hierarquia de chaves em envelope
- `CRM_MASTER_KEY` (64 hex = 32 bytes, do ambiente, versão em `CRM_MASTER_KEY_VERSION`, padrão 1).
- Chave de dados (DEK) aleatória por site, guardada cifrada (AES-256-GCM) pela chave mestra na tabela `crm_sites`, com AAD `crm-dek|domínio|versão`.
- Cada valor é cifrado com AES-256-GCM, nonce aleatório de 12 bytes, AAD `crm1|domínio|form_id|record_id|geração-da-DEK`. Formato do blob: `[1 byte formato][1 byte geração da DEK][12 nonce][texto cifrado][16 tag]`. Mover um blob para outro registro ou site falha na autenticação.
- Rotação da chave mestra: reembrulha as DEKs (rápido, não toca nos registros). Chave anterior em `CRM_MASTER_KEY_PREVIOUS` durante a transição.
- Rotação da DEK de um site: gera a DEK seguinte, recifra em lotes de 500 e promove ao final. O estado (`dek_next`) fica no banco, então um corte no meio retoma e todo registro continua legível (o blob diz com qual geração foi cifrado).
- Apagar o site apaga o arquivo e a DEK embrulhada (crypto-shredding): cópias de backup deixam de ser legíveis.

### D3. Índice cego para busca
`HMAC-SHA256(chave derivada da DEK com rótulo "blind", valor normalizado)`, 32 hex, tabela `rec_index(record_id, field, h)` com índice em `(field, h)`. Vale para campos de tipo e-mail e telefone e para campos que o dono marca `searchable`. Normalização: minúsculas e sem espaços (e-mail); só dígitos (telefone). A busca de texto livre decifra em memória, no máximo 2000 registros por pedido (mais recentes primeiro dentre os filtrados), e devolve `truncated: true` quando corta.
Status e etiquetas ficam em claro porque são rótulos de gestão sem dado pessoal: o status é de um conjunto fixo e a etiqueta é validada como `[a-z0-9-]{1,24}`; a tela avisa para não pôr dado pessoal nelas.

### D4. Ingestão em `crm.h`, chamada por `routes.h`
`POST /crm/{host}/{form_id}`. Ordem das defesas (a primeira falha encerra, sem gravar): interruptor `CRM_ENABLED` e chave válida; tamanho e tipo de conteúdo; domínio válido; site ativo, CRM ligado, plano com `crm`, formulário do site e publicado, origem (`Origin`, senão `Referer`) igual ao domínio do site ou a um domínio próprio verificado; isca; limites de taxa (`crm-site`, `crm-ip|site|form`, tabela compartilhada); token; cota diária do site; validação do esquema; repetição; gravação. Todas as falhas de identidade respondem o mesmo `404` com o mesmo corpo. Em desenvolvimento (`EDGE_DEV_MODE`), onde o site é servido em `/site/{domínio}/` no host da plataforma, a origem é aceita pelo caminho do `Referer`; em produção só vale o host.
Respostas com `Cache-Control: no-store` e sem CORS curinga. O formulário envia mesma origem, então não há CORS.

### D5. Token do formulário
`HMAC(chave derivada de DEPLOY_SECRET com rótulo "crm-token-v1", domínio|form_id|versão|ts)`. Páginas são estáticas e compartilhadas, então o token não é de uso único; a defesa contra repetição é a tabela `crm_recent(digest, expires_at)` com o resumo (SHA-256) de token mais conteúdo, por 10 minutos: repetição idêntica responde sucesso sem criar registro. A versão do formulário entra no token: ao republicar, a versão anterior vale por uma carência de 7 dias para não quebrar páginas em cache.

### D6. Auditoria encadeada própria do CRM
Tabela `crm_audit` (migração 031) com o mesmo encadeamento de `abuse::append_audit` (`hash = SHA-256(prev|ator|ação|site|alvo|resultado|detalhe|hora)`), sem operação de alteração ou exclusão e com `verify_chain`. A entrada é gravada **antes** da mudança, porque os dados estão em outro arquivo e o SQLite não garante atomicidade entre arquivos em WAL; se a mudança falha, entra uma segunda entrada com resultado `failed`. O endereço do cliente entra como `HMAC(chave de auditoria, ip)`, nunca em claro. As entradas nunca são removidas pela aplicação (remover quebraria a cadeia); arquivar entradas com mais de 12 meses é decisão do operador. Leituras também são registradas (listagem e abertura de registro).

### D7. Autorização
Todo caminho de dono começa com `owns_site(domínio)` resolvido no servidor, e o registro é buscado **dentro do arquivo do site**, então um id de outro site não existe nesse contexto. Falha de acesso responde o mesmo `404` de objeto inexistente (hoje o módulo de leads responde 403; o CRM não revela existência) e entra na auditoria como `denied`. Rotas de administrador exigem `user_is_admin` e respondem `404` a quem não é.

### D8. Formulários: o engine valida, o edge guarda
Mesmo desenho dos leads. A definição do formulário vive em `site.crm` nos dados do site; `ai-landing-engine/crm_forms.py` traz o catálogo de templates, `normalize` (tipos, limites, chaves únicas, rótulos sem marcação, redirecionamento só para páginas do mesmo site) e a renderização. O edge chama `site_render.py crm-set` e guarda exatamente o que o engine validou em `crm_forms`, com `version` incrementada. O edge valida cada envio contra essa cópia.

### D9. Limites
Corpo 32 KB, 40 campos por formulário, valor de texto 2000 caracteres (texto longo 5000), 20 opções por campo, cota diária padrão 500 registros por site (`CRM_DAILY_QUOTA`), página de listagem 25 (máx. 100), exportação até 10 000 linhas, exclusão em lote até 100.

### D10. Plano e interruptores
Função de plano `crm` (junto a `form_leads`). `CRM_ENABLED=false` derruba a ingestão e as rotas com `404`; os dados ficam intactos. Sem chave mestra válida o CRM não inicia e o restante da plataforma sobe normalmente.

## Risks / Trade-offs

- **Perda da chave mestra apaga todo o CRM.** Mitigação: a verificação (`verify`) confere a chave; o `DEPLOY.md` manda guardar uma cópia fora do servidor; versão de chave permite rotação sem perda.
- **Busca de texto livre limitada** (decifra até 2000 registros). Aceito: busca exata por e-mail e telefone é indexada, e o limite protege a memória.
- **Dois arquivos, sem transação única** entre auditoria e dado. Mitigado pela ordem auditoria-primeiro e pela entrada `failed`.
- **Muitos sites = muitos arquivos.** Um arquivo aberto só durante o pedido; nada fica aberto entre pedidos.
- **Token não é de uso único** (páginas estáticas). Compensado por taxa, cota diária, isca, tempo mínimo, origem e deduplicação.
- **Backups** do diretório de dados só são úteis com a chave do mesmo momento ou posterior; está documentado.

## Migration Plan

1. Migração `031_crm.sql` (aditiva) cria `crm_sites`, `crm_forms`, `crm_recent`, `crm_audit`. 2. Gerar `CRM_MASTER_KEY` (`openssl rand -hex 32`) em `/etc/superserver/edge.env` e criar `CRM_DATA_DIR` (padrão `./crm_data`). 3. Ligar `CRM_ENABLED=true` e reiniciar. 4. Fazer `rerender-all` para que sites com CRM ligado ganhem o formulário. Reversão: `CRM_ENABLED=false`.

## Open Questions

- Webhooks de saída para ferramentas externas, deixados para uma change futura.
- Importação de contatos existentes (CSV) também fica fora desta change.

## Decisões tomadas na implementação

- A edição de valores pelo administrador valida contra a **definição atual** do formulário (o histórico de definições não é guardado); cada registro guarda o número da versão com que chegou.
- O plano interno `legacy` recebe a função `crm` por regra no código, porque as versões de plano são imutáveis por gatilho no banco.
- A listagem devolve um resumo (até 3 valores truncados); os valores completos só vêm na abertura de um registro, que é auditada.
