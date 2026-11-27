# Superserver

Projeto de hospedagem multi-tenant com um Micro-Host Edge (C++) e um AI Landing Engine (Python).

## Componentes

- **edge-host**: Servidor HTTP multi-tenant otimizado para alta densidade. Implementa roteamento por SNI, entrega de arquivos estáticos, endpoints de administração e integração com terminador TLS (Caddy) na frente em produção.
- **ai-landing-engine**: Motor de geração de sites via IA. Fornece templates prontos (landing-page, imobiliária, salão), renderização server-side com geração de páginas estáticas (incluindo páginas por item de catálogo) e um agente de customização com interpretação real por LLM (Claude Haiku 4.5, fallback determinístico por regex). Veja [ai-landing-engine/LLM_SETUP.md](ai-landing-engine/LLM_SETUP.md) para configurar, integrar e testar a IA.

## Requisitos

- Linux
- CMake, g++ e arquivos de desenvolvimento do cliente PostgreSQL/libpq (para compilar o edge-host; `libpq-dev` no Debian/Ubuntu ou `postgresql-devel` no Fedora/RHEL)
- Python 3.10+ com virtualenv
- curl (para testes)

## Instalação rápida

```bash
# Clonar
git clone https://github.com/robson/superserver.git
cd superserver
```

## Tutorial detalhado para deploy

Este guia cobre: geração de sites usando os novos templates, deploy do edge-host e testes.

### 1. Preparar AI Landing Engine

Crie e ative o ambiente virtual, instale dependências:

```bash
cd ai-landing-engine
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 2. Gerar um site a partir de um template

Você pode gerar um site a partir dos templates disponíveis: `landing-page`, `real-estate` (imobiliária) ou `salon`.

#### Listar templates

```bash
python3 site_render.py list
```

#### Gerar site (exemplo: imobiliária)

```bash
python3 site_render.py instantiate --template real-estate --domain imob.example.com --output output
```

O site será gerado em `output/imob.example.com/` com:
- `index.html` (catalogo/home)
- `imovel/<id>` (página de detalhe por item)
- `style.css`, `app.js`
- Dados embutidos inline no HTML (configurações e itens, quando existirem)

Para landing-page ou salão, use `--template landing-page --domain marca.example.com` ou `--template salon --domain salao.example.com`.

### 3. Customizar com o agente de IA

O agente permite editar código/dados via instruções naturais e re-renderiza as páginas afetadas.

```bash
python3 << 'PY'
import sys, os
sys.path.insert(0, 'ai-landing-engine')
import site_agent, site_render

# Carrega um site gerado anteriormente
site_dir = 'ai-landing-engine/output/imob.example.com'

# Mudar cor do cabeçalho
site_agent.apply_instruction(site_dir, "mude a cor do cabeçalho para #00ff00")

# Editar um item específico
site_agent.apply_instruction(site_dir, "altere o preço do imóvel ap-002 para R$ 999.000")
PY
```

Você também pode fazer edições direcionadas (free-form) preservando o restante do arquivo.

### 4. Compilar e fazer deploy do Edge Host

O script `deploy.sh` compila o edge-host, copia os arquivos e faz uma troca atômica usando symlink.

```bash
./deploy.sh
```

Por padrão, o deploy vai para `/tmp/superserver_deploy/current/`. O script compila o edge-host em Release (`cmake -DCMAKE_BUILD_TYPE=Release . && make`) e copia `ai-landing-engine/` e o binário `edge_host`.

### 5. Iniciar o Edge Host

Com o deploy feito:

```bash
/tmp/superserver_deploy/current/edge-host/edge_host
```

O servidor escuta na porta `8080`. Mantenha este processo rodando.

### 6. Testar o site servido

O edge-host serve arquivos estáticos por domínio (via header `Host`). Teste com curl:

```bash
curl -v -H "Host: imob.example.com" http://localhost:8080/index.html
curl -v -H "Host: imob.example.com" http://localhost:8080/imovel/ap-001
```

Os arquivos servidos são os gerados em `ai-landing-engine/output/<dominio>/`.

### 7. Rodar testes

Testes automatizados cobrem templates, renderização server-side, páginas por item e agente.

```bash
cd ai-landing-engine
python3 -m unittest discover -s tests -v
```

Também há scripts auxiliares na raiz para cenários de integração com múltiplos domínios (`create_test_pages.sh`, `test_integration.sh`, `test_e2e.sh`).

## Operação

- **CI/CD**: [ci.yml](.github/workflows/ci.yml) compila o `edge-host` (Release) e roda toda a suíte em push/PR; [release.yml](.github/workflows/release.yml) publica artefatos versionados por tag (`v*`) com checksum. Detalhes em [ops/TLS.md](ops/TLS.md).
- **TLS (HTTPS)**: Caddy como terminador nativo (sem Docker), com ACME automático e HTTP→HTTPS. Ver [ops/TLS.md](ops/TLS.md). Configure `EDGE_BIND=127.0.0.1` atrás do proxy e exponha Caddy em 80/443.
- **Logs de acesso/observabilidade**: configure `ACCESS_LOG_PATH` no `.env` para registrar cada requisição como uma linha JSON (`ts`, `method`, `path`, `status`, `bytes`, `latency_ms`, `host` — sem tokens/credenciais). `/healthz` (liveness) e `/metrics` (JSON: uptime, total de requests, contadores por classe e liveness dos workers) são internos e ficam fora do Caddyfile. Rotação sem perda via [ops/logrotate-superserver](ops/logrotate-superserver): o log é aberto por escrita, então não precisa de sinal/reload.
- **Backup**: [ops/backup-sqlite.sh](ops/backup-sqlite.sh) com retenção por `BACKUP_KEEP`; timers systemd [ops/superserver-backup.*](ops/) (diário) e verificação semanal via `superserver-backup-verify.*`.
- **E-mail transacional**: [ai-landing-engine/mailer.py](ai-landing-engine/mailer.py) via SMTP (`SMTP_*` no `.env`); recuperar senha usa e-mail em produção e mantém ack uniforme. Veja [ops/EMAIL.md](ops/EMAIL.md). Em dev, `EDGE_DEV_MODE=1` retorna o token na resposta.

## Notas

- Os sites gerados são **HTML estático** com dados embutidos inline. Não há lógica server-side no edge em tempo de requisição; a renderização acontece na geração (no engine).
- Cada item de catálogo tem **URL própria** (`/imovel/<id>`).
- O agente faz **re-render seletivo**: páginas afetadas são re-renderizadas; edições free-form preservam conteúdo não relacionada.
- O customizador é **determinístico primeiro**: instruções simples são resolvidas por regex (custo zero); instruções fora do alcance do regex são interpretadas por um LLM com catálogo fechado de ferramentas (sem chave ou com `LLM_ENABLED=false`, o comportamento é 100% o determinístico). Ver [ai-landing-engine/LLM_SETUP.md](ai-landing-engine/LLM_SETUP.md).

## Triagem com formulários e anexos (CRM)

O template `triagem` gera uma tela inicial com dois botões; cada botão abre uma tela com um formulário do CRM diferente. Os
formulários aceitam campos de arquivo (PDF, PNG, JPEG, DOCX, XLSX, TXT) e tudo chega ao CRM do painel, cifrado, onde o dono
vê os contatos, baixa os anexos e muda o status. Para usar: crie o site com o template `triagem`, ligue o CRM e use
**CRM → Formulários → Criar formulários da triagem**. Limites, variáveis e cuidados de operação: `ops/DEPLOY.md` (seção
"Anexos nos formulários do CRM").

Testes: `python3 -m unittest tests.test_crm_attachments tests.test_crm_panel` (precisa do `edge_host` compilado; o segundo também de Chrome e Node).

## Assinatura de documentos

O dono escolhe um provedor de assinatura eletrônica (ZapSign hoje; Clicksign, D4Sign, Autentique, DocuSign e gov.br estão planejados na
change `add-e-signature-providers`), envia o PDF e o site ganha o botão padronizado "Assinar documento". Quem clica informa nome, e-mail e
consentimento e é levado ao assinador do provedor; o PDF assinado volta ao CRM como anexo. Configuração e operação: `ops/DEPLOY.md`
(seção "Assinatura de documentos").

Testes: `python3 -m unittest tests.test_esign` e `ctest` em `edge-host` (`test_esign_provider`, `test_esign_state`, `test_base64`) (o primeiro precisa do `edge_host` compilado e, para o botão, de Chrome e Node).

## Domínios customizados

Um domínio só é servido depois que o dono publica um registro TXT `_superserver.<domínio>` com o token retornado pela API (`GET /api/domains`) e o verifica. Ver [ops/DOMAINS.md](ops/DOMAINS.md) para o fluxo, a carência dos domínios antigos e o rollout. Segredos e variáveis de ambiente: [ops/SECRETS.md](ops/SECRETS.md).

## Editor de conteúdo do site

No painel, cada site tem um link **Editar conteúdo** (na lista de sites e na tela do site). O editor permite alterar o título, o texto e a cor do cabeçalho, os textos do site, as entradas do menu e os itens do catálogo (adicionar, remover e reordenar).

- **Validação:** tudo é validado no servidor antes de gravar. Os erros aparecem no campo correspondente, e nada é alterado quando há algum erro. Campos com markup (`<`, `>`) e URLs fora de `/...`, `#...`, `http` e `https` são recusados.
- **Prévia:** “Pré-visualizar” mostra as alterações num iframe, com uma cópia temporária do site que vale 10 minutos. A página publicada não muda.
- **Salvar:** só as páginas afetadas são regeneradas. Alterações de itens atualizam a página do item e o catálogo; configuração e textos atualizam todas as páginas. A resposta informa quais páginas foram atualizadas.
- **Concorrência:** cada site tem uma versão. Se outra sessão salvou antes, o salvamento é recusado com 409 e o painel pede para recarregar.
- **Auditoria:** cada alteração aceita grava quem mudou, em qual site, quais campos (só os nomes) e a versão.
- **Sem IA:** o editor é determinístico e funciona com `LLM_ENABLED=false`.

API: `GET /api/sites/<dominio>/content`, `PUT /api/sites/<dominio>/content` (com `version`), `POST /api/sites/<dominio>/content/preview`.

### Testes do editor

- `python3 -m unittest tests.test_content_editor`: API ponta a ponta, com o edge em `LLM_ENABLED=false`.
- `cd ai-landing-engine && python3 -m unittest tests.test_content_contract tests.test_content_api`: engine (contrato do descritor, validação, re-render seletivo).
- `bash tests/browser/run.sh`: painel em Chrome headless (criação de site e editor). Precisa de Chrome (`CHROME_BIN`) e Node 22 ou superior. É o mesmo job de navegador da CI.

## Transferência de site

O dono pode transferir um site a outra conta pelo botão **Transferir site** (lista, visualização e edição do site):

1. Informa o e-mail do usuário destinatário (`POST /api/sites/{domain}/transfer`).
2. O sistema envia um token ao e-mail do **dono** (válido por 15 minutos, uso único, 5 tentativas).
3. O dono digita o token no formulário (`POST /api/sites/{domain}/transfer/confirm`) e o site passa ao destinatário, que recebe um aviso por e-mail.

`DELETE /api/sites/{domain}/transfer` cancela a transferência pendente. Requer SMTP configurado (`SMTP_*`); com `EDGE_DEV_MODE=1` o token também vem na resposta, como na recuperação de senha. Detalhes em `openspec/changes/add-site-transfer/`.

## Deploy automático

Cada push ou merge na `main` que passa na CI é implantado no servidor de produção, por um runner instalado no próprio servidor. O script `ops/deploy-release.sh` compila, valida o candidato no `/healthz`, troca a release e faz rollback sozinho se a nova versão não responder. Detalhes, layout e rollback manual em [ops/DEPLOY.md](ops/DEPLOY.md).

## Produção: containers e métricas

- **Container:** `docker compose up -d` sobe o edge (sem porta publicada) e o Caddy (portas 80 e 443). Passo a passo, rollback por tag e migração do systemd em [ops/CONTAINERS.md](ops/CONTAINERS.md).
- **Métricas:** `/metrics` (JSON, com p50/p95/p99 e contagens por host) e `/metrics?format=prometheus`. Só para uso interno.
- **Geração de sites:** `POST /api/sites/<dominio>/generation` responde 202 com `Location`; o status sai em `GET /api/jobs/<id>`.
- **Flags:** as variáveis de rollback estão comentadas em `.env.example`.

