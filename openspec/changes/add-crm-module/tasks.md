## 1. Data model and keys

- [x] 1.1 Migração `edge-host/migrations/031_crm.sql`: `crm_sites` (domínio, ligado, DEK embrulhada, versão da chave mestra, geração da DEK, DEK seguinte, criado em), `crm_forms`, `crm_recent`, `crm_audit` encadeada
- [x] 1.2 `edge-host/src/crm.h`: carregamento e validação de `CRM_MASTER_KEY` (64 hex), versão da chave, recusa de iniciar sem chave válida
- [x] 1.3 Cifra AES-256-GCM (OpenSSL EVP): nonce aleatório, AAD amarrada a site, formulário, registro e geração; formato de blob versionado; falha de autenticação nunca devolve dado
- [x] 1.4 DEK por site: criação na primeira ativação, embrulho pela chave mestra, índice cego HMAC por site
- [x] 1.5 Banco por site: caminho derivado do hash do domínio, diretório 0700 e arquivos 0600, arquivo aberto por pedido, `busy_timeout`, esquema do arquivo (`records`, `rec_index`)

## 2. Engine: templates e renderização

- [x] 2.1 `ai-landing-engine/crm_forms.py`: catálogo (contato, orçamento, agendamento, newsletter, suporte), `normalize` com limites, chaves únicas, rótulos sem marcação e redirecionamento só no mesmo site
- [x] 2.2 Renderização do formulário no site (rótulos, erros por campo, consentimento, isca, token assinado, funciona sem JavaScript) e integração em `site_render.py` (`crm-set`)
- [x] 2.3 Ausência de formulário com CRM desligado, sem chave de assinatura ou formulário não publicado

## 3. Edge: ingestão

- [x] 3.1 `POST /crm/{host}/{form_id}`: interruptor, tipo e tamanho, domínio, site ativo e CRM ligado, plano `crm`, formulário do site, origem (`Origin`/`Referer`, domínio próprio verificado), todas as falhas de identidade com o mesmo `404`
- [x] 3.2 Isca, taxas (site, cliente) na tabela compartilhada com `Retry-After`, cota diária, token assinado e versão aceita
- [x] 3.3 Validação de esquema por campo (desconhecido, obrigatório, tipo, limites, opções, caracteres de controle, consentimento) com `422` por campo
- [x] 3.4 Repetição idêntica (digest por 10 minutos), gravação cifrada com índices cegos, `503` com `Retry-After` quando o arquivo do site está travado
- [x] 3.5 Cabeçalhos (`no-store`), sem CORS curinga, sem valores em logs ou métricas, métricas só por classe de resultado
- [x] 3.6 Ligação em `routes.h` e passagem de `Origin`/`Referer` desde `main.cpp`; limpeza periódica de `crm_recent` e retenção de registros no `lead_worker_tick`

## 4. Edge: gestão do dono

- [x] 4.1 `PUT /api/sites/{d}/crm` (ligar e desligar, plano `crm`), `GET /api/crm/templates`, CRUD de formulários com chamada ao engine e versão incrementada
- [x] 4.2 Listagem com paginação, filtros em lista de permitidos, busca exata por índice cego e busca de texto livre limitada
- [x] 4.3 Abrir registro, editar status, etiquetas e notas com revisão (`409`), apagar e apagar em lote
- [x] 4.4 Exportação CSV com neutralização de fórmula e limite de linhas
- [x] 4.5 Autorização por dono resolvida no servidor, `404` idêntico para o que não é do usuário, entrada `denied` na auditoria

## 5. Edge: administrador, chaves e auditoria

- [x] 5.1 Rotas de administrador: lista de sites com contadores, registros de todos os sites com filtros (dono, site, formulário, status, etiqueta, período), edição de valores validada pelo formulário, exclusão
- [x] 5.2 Rotação da chave mestra (reembrulha DEKs) e da DEK de um site (lotes, retomável)
- [x] 5.3 Auditoria: gravação antes da mudança, entrada `failed`, hash do endereço, consulta paginada com filtros (dono vê só os seus sites), verificação da cadeia, exportação, retenção
- [x] 5.4 Apagar o site apaga o arquivo e a DEK; retenção por formulário apaga registros vencidos e registra

## 6. Painel

- [x] 6.1 Dono: interruptor do CRM na criação e na edição do site, construtor de formulário a partir de template, tela de registros (busca, filtros, detalhe, edição, exclusão, exportação) e auditoria dos seus sites
- [x] 6.2 Administrador: área de CRM com lista de sites, registros de todos, busca, filtros, edição, exclusão, auditoria e verificação da cadeia
- [x] 6.3 Responsividade, acessibilidade e sem novo host de terceiros (a verificação de CSP e do `a11y` continua passando)

## 7. Tests

- [x] 7.1 `tests/test_crm.py` ponta a ponta: ingestão válida, sem dado em claro no arquivo do site, origem errada, formulário de outro site, site suspenso, plano sem função, esquema, isca, taxa, cota, repetição, `413` e `415`
- [x] 7.2 Isolamento: dono A não vê nem altera nada do dono B (listar, abrir, editar, apagar, exportar, lote, auditoria), `404` idêntico, administrador vê tudo
- [x] 7.3 Criptografia: blob movido falha, blob adulterado falha e é auditado, rotação de chave mestra e de DEK mantém tudo legível, retomada após corte, apagar o site torna o backup ilegível
- [x] 7.4 Auditoria: toda ação gera entrada sem valor pessoal, cadeia verifica, entrada adulterada é detectada
- [x] 7.5 Carga paralela: muitos envios concorrentes a vários sites, nenhum perdido nem duplicado, nenhum registro no site errado
- [x] 7.6 Engine: `ai-landing-engine/tests/test_crm_forms.py` (templates, normalização, renderização, ausência quando desligado)
- [x] 7.7 Verificação no navegador do formulário (envio sem JavaScript e com erros por campo) e das telas do painel, mais `a11y`

## 8. Docs and rollout

- [x] 8.1 `ops/DEPLOY.md`: gerar `CRM_MASTER_KEY`, guardar cópia fora do servidor, `CRM_DATA_DIR`, backup do diretório, rotação, reversão com `CRM_ENABLED=false`; `.env.example` com as variáveis
- [x] 8.2 `ops/setup-and-deploy.sh verify`: confere chave, diretório e permissões (aviso)
- [ ] 8.3 `docs/traceability.md` com uma linha por exigência e passagem do portão de rastreabilidade (feito ao arquivar a change: o portão olha as specs principais)
- [ ] 8.4 Validar em produção: gerar a chave, ligar o CRM, enviar um formulário real e conferir o arquivo cifrado
