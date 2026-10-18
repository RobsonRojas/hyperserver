# Tutorial: Deploy e Testes do Superserver

Guia completo e verificado para compilar, publicar e testar **tudo** que existe neste
repositório: Edge Host (C++), AI Landing Engine (Python), API da plataforma, painel de
administração, domínios customizados, deploy assinado e limite de requisições.

> Tudo neste documento foi executado de verdade neste ambiente em 2026-10-17 e os
> resultados esperados abaixo são a saída real obtida.

---

## Índice

1. [Arquitetura em 1 minuto](#1-arquitetura-em-1-minuto)
2. [Pré-requisitos](#2-pré-requisitos)
3. [Correção necessária no código (build)](#3-correção-necessária-no-código-build)
4. [Compilar](#4-compilar)
5. [Configuração (variáveis de ambiente)](#5-configuração-variáveis-de-ambiente)
6. [Deploy](#6-deploy)
7. [Subir o servidor](#7-subir-o-servidor)
8. [Testes automatizados](#8-testes-automatizados)
9. [Smoke test manual, seção por seção](#9-smoke-test-manual-seção-por-seção)
10. [Parar e limpar](#10-parar-e-limpar)
11. [Solução de problemas](#11-solução-de-problemas)

---

## 1. Arquitetura em 1 minuto

| Componente | Tecnologia | Função |
|---|---|---|
| `edge-host/` | C++23 + SQLite (sqlite_orm) | Servidor HTTP multi-tenant: roteia por header `Host`, serve arquivos estáticos, expõe a API da plataforma e o webhook de deploy assinado |
| `ai-landing-engine/` | Python 3 | Gera sites estáticos a partir de templates (`landing-page`, `real-estate`, `salon`), customiza via agente e publica no Edge Host |
| `admin-panel/` | HTML estático | Painel servido em `/admin/index.html` |
| `tests/` | Python (unittest) | 34 testes: 30 da plataforma + 4 de migrações |
| `openspec/` | OpenSpec | Specs e mudanças do projeto |

**Fluxo de conteúdo:** template → site gerado em `ai-landing-engine/output/<dominio>/` →
publicação no Edge Host (webhook assinado, `POST /deploy`) → servido por `Host: <dominio>`.

**Porta padrão:** `8080` (sobrescreva com `EDGE_PORT`).

---

## 2. Pré-requisitos

Testado com: Ubuntu 24.04, CMake 3.28, g++ 13.3, Python 3.12.3.

```bash
# Sistema
sudo apt-get update
sudo apt-get install -y build-essential cmake curl libssl-dev python3-venv

# OpenSSL é OBRIGATÓRIO: o CMakeLists aborta o build sem ele
# (é usado pelo HMAC-SHA256 do protocolo de deploy assinado)
```

Confirme:

```bash
cmake --version | head -1     # cmake version 3.28.3
g++ --version | head -1       # g++ (Ubuntu 13.3.0 ...) 13.3.0
python3 --version             # Python 3.12.3
```

---

## 3. Correção necessária no código (build)

O `HEAD` do repositório **não compila** sem esta correção. `password_salt` virou
`std::optional<std::string>` (para a coluna ser nullable e as migrações serem
aditivas), mas o login ainda chamava `.empty()` nele:

```
edge-host/src/routes.h:239:28: error:
  'class std::optional<std::string>' has no member named 'empty'
```

**Correção (já aplicada neste working tree):**

```diff
--- a/edge-host/src/routes.h
+++ b/edge-host/src/routes.h
@@ -236,7 +236,7 @@ void handle_login(...)
     // Transparently upgrade accounts still on the legacy shared salt: we now
     // have the plaintext password, so re-hash it with a fresh per-account salt.
-    if (user.password_salt.empty()) {
+    if (!user.password_salt.has_value()) {
         std::string salt = api::random_salt();
```

Confira com `git status` — a única alteração pendente no repositório é exatamente essa.
Sem ela, qualquer `cmake && make` falha.

---

## 4. Compilar

### 4.1 Edge Host (C++)

> **Importante:** rode **dentro de `edge-host/`**. O `CMakeLists.txt` fica nessa pasta —
> rodar o `cmake` na raiz do repositório falha com
> *"The source directory ... does not appear to contain CMakeLists.txt"*.

```bash
cd edge-host                                  # <- obrigatório
cmake -DCMAKE_BUILD_TYPE=Release .
make
cd ..
```

Saída esperada no fim:

```
[ 50%] Built target SQLite3
[100%] Linking CXX executable edge_host
[100%] Built target edge_host
```

Binário gerado: `edge-host/edge_host`.

> É exatamente o que `./deploy.sh` faz. Build incremental é rápido (<10 s após a
> primeira vez; a primeira build leva mais por compilar a amalgamação do SQLite).

### 4.2 AI Landing Engine (Python)

```bash
cd ai-landing-engine
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt    # jsonschema, requests
cd ..
```

---

## 5. Configuração (variáveis de ambiente)

O servidor lê o arquivo `.env` em `../../.env` **relativo ao diretório de trabalho**
onde o binário é iniciado (ver `load_dotenv("../../.env")` em `src/main.cpp`). Ou seja,
o `.env` da raiz do repositório **não** é encontrado quando você sobe o servidor a
partir da raiz ou de `/tmp/superserver_deploy/current`.

**Recomendação:** exporte as variáveis na própria sessão (é o que os testes fazem).

```bash
set -a; source .env; set +a   # carrega ADMIN_USERNAME/ADMIN_PASSWORD
```

### Tabela de variáveis

| Variável | Padrão | Efeito |
|---|---|---|
| `EDGE_PORT` | `8080` | Porta de escuta do master |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | — | Se definidas, semeia o super usuário admin no startup |
| `EDGE_MAX_BODY_BYTES` | `8388608` (8 MB) | Acima disso → `413 Payload Too Large` |
| `EDGE_MAX_HEADER_BYTES` | `16384` (16 KB) | Acima disso → `413 Payload Too Large` |
| `EDGE_READ_TIMEOUT_SECONDS` | `10` | Corpo incompleto após isso → `408 Request Timeout` |
| `EDGE_RATE_LIMIT_MAX` | `30` | Rajada por IP/operação; `0` desativa |
| `EDGE_RATE_LIMIT_WINDOW_SECONDS` | `60` | Janela de reenchimento do rate limit |
| `EDGE_DEV_MODE` | — | Se ativo, `/api/password/recovery` devolve o token na resposta |
| `DEPLOY_SECRET` | — | **Obrigatório** para habilitar o webhook `POST /deploy` |
| `DEPLOY_WINDOW_SECONDS` | `300` | Janela de replay aceita no deploy assinado |
| `EDGE_DEPLOY_URL` | `http://127.0.0.1:8080/deploy` | URL usada pelo CLI `deploy.py` |
| `EDGE_PUBLIC_IP` / `EDGE_PUBLIC_HOST` | — | Alvo informado nas instruções de DNS (`/api/domains`) |

---

## 6. Deploy

```bash
./deploy.sh                      # destino padrão: /tmp/superserver_deploy
./deploy.sh /opt/superserver     # ou outro diretório
```

O que o script faz, nesta ordem:

1. Compila o Edge Host em Release.
2. Copia `ai-landing-engine/` (inclusive `output/`), o binário, `migrations/`, `seeds/` e `admin-panel/` para uma pasta temporária.
3. Troca atômica do symlink: `$TARGET/next` → `ln -sfn` + `mv -Tf` → `$TARGET/current`.
4. Derruba um `edge_host` antigo (se houver) para você subir a nova versão.
5. **Opcionalmente** publica sites dos tenants via webhook assinado.

Resultado final:

```
Deployment completed successfully!
Skipping signed site publish (set DEPLOY_SECRET and PUBLISH_DOMAINS to enable).
```

### 6.1 Publicação assinada pelo próprio deploy.sh

```bash
export DEPLOY_SECRET="segredo-comum"
export PUBLISH_DOMAINS="site1.com site2.com"     # espaços, vira output/<domain>
export EDGE_DEPLOY_URL="http://127.0.0.1:8080/deploy"   # opcional
./deploy.sh
```

Sem `DEPLOY_SECRET`, os arquivos são apenas copiados junto com o `ai-landing-engine/`
(útil para desenvolvimento), e o webhook fica devolvendo `500 deploy is not configured`.

---

## 7. Subir o servidor

```bash
/tmp/superserver_deploy/current/edge-host/edge_host
```

Saída esperada (primeira subida):

```
Running migration: 001_create_users_roles.sql
...
  (skipping ADD COLUMN email on users: column already exists)
Running seed: 001_seed_roles.sql
Seeding super user: admin
SQLite database connection established, schema synced, migrations and seeds run.
Master listening on port 8080
```

Deixe esse terminal aberto (master + workers). Para subir em background:

```bash
EDGE_PORT=8080 nohup /tmp/superserver_deploy/current/edge-host/edge_host \
  > /tmp/edge_host.log 2>&1 &
```

---

## 8. Testes automatizados

### 8.1 Suíte principal (34 testes) — a mais importante

```bash
# na raiz do repositório, após compilar o edge-host
python3 -m unittest discover -s tests -v
```

Resultado verificado:

```
Ran 34 tests in 8.506s

OK
```

Cobertura (todos passaram):

- **Plataforma (30):** registro/login/`/api/me`, consentimento LGPD obrigatório, usuário
  duplicado, atualização de perfil e troca de senha, recuperação e reset de senha, logout,
  acesso sem token, catálogo de templates, criação/abertura de site, agente de IA
  (dono vs. não-dono), consentimentos, exportação e exclusão de dados (LGPD), política de
  privacidade, **domínios customizados** (bind, site alheio → 403, duplicado → 409,
  domínio malformado → 400, resolução por `Host`), **deploy assinado** (válido, assinatura
  inválida → 401, timestamp velho → 401, traversal no tar → rejeitado), **path traversal**
  → 404, **hashes distintos para senhas iguais**, token de reset só em dev mode,
  **rate limit → 429**, **sessão expirada → 401**, **limites de requisição (413)**.
- **Migrações (4):** reexecução é no-op, `ADD COLUMN` aditivo tolerado, migração que
  falha faz rollback e não é gravada, seeds idempotentes.

### 8.2 Testes do AI Landing Engine (19 testes)

```bash
cd ai-landing-engine
python3 -m unittest discover -s tests -v
```

Resultado verificado: `Ran 19 tests in 0.540s` → `OK` (templates, renderização
server-side, páginas por item, customizador com rollback, E2E servindo via HTTP).

### 8.3 Teste de integração multi-domínio

```bash
./create_test_pages.sh     # gera site1..site5.com, mybrand.com, promo.mybrand.com, dashboard.local
./deploy.sh                # compila + troca atômica
./test_integration.sh      # sobe o servidor se preciso e dispara curl em todos os domínios
```

Resultado verificado (resumo):

```
Testing site1.com ...
  [OK] index.html served correctly.
  [OK] style.css served correctly.
  [OK] app.js served correctly.
...
Testing promo.mybrand.com ...
  [OK] index.html served correctly for subdomain.
Testing unknown.com ...
  [OK] Correctly returned 404 for unmapped domain.
Integration tests PASSED.
```

> **Atenção em shells não interativos:** o script sobe o `edge_host` em background com o
> stdout herdado, então em um shell sem terminal (CI, agente) ele "trava" depois de
> terminar, esperando o stdout fechar. Rode com log e em background:
>
> ```bash
> nohup ./test_integration.sh > /tmp/integration.log 2>&1 &
> sleep 8 && cat /tmp/integration.log
> ```

### 8.4 Pipeline completo do MVP (build + venv + mock de IA)

```bash
./test_e2e.sh
```

Compila o Edge Host, cria o venv, instala dependências e roda `python main.py` (pipeline
de IA com assinatura HMAC).

### 8.5 Validação das specs (OpenSpec)

```bash
openspec validate --specs --strict     # 18 passed, 0 failed
openspec validate --changes --strict   # (0 mudanças ativas após arquivamento)
```

---

## 9. Smoke test manual, seção por seção

Com o servidor rodando em `8080` (ou `8099`/`8098` nos exemplos abaixo).

### 9.1 Servir sites por header `Host`

```bash
curl -s -H "Host: site1.com" http://localhost:8080/index.html
# <h1>Welcome to site1.com</h1>...

curl -s -o /dev/null -w "%{http_code}\n" -H "Host: unknown.com" http://localhost:8080/index.html
# 404
```

### 9.2 Painel de administração

```bash
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8080/admin/index.html
# 200
```

Super usuário (precisa de `ADMIN_USERNAME`/`ADMIN_PASSWORD` exportados na subida):

```bash
curl -s -X POST http://localhost:8080/api/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"secret"}'
# {"token":"tok_...","user":{...,"is_admin":true,"role_id":1,...}}   [200]
```

### 9.3 API da plataforma (fluxo completo)

```bash
B=http://localhost:8080

# Registro SEM consentimento -> 400 (LGPD)
curl -s -w " [%{http_code}]\n" -X POST $B/api/register -H 'Content-Type: application/json' \
  -d '{"username":"demo","password":"senha-forte-123","email":"demo@example.com"}'
# {"error":"consent to the privacy policy is required (LGPD)"} [400]

# Registro
curl -s -w " [%{http_code}]\n" -X POST $B/api/register -H 'Content-Type: application/json' \
  -d '{"username":"demo","password":"senha-forte-123","email":"demo@example.com","consent":true}'
# {"token":"tok_...","user":{...}} [201]

# Login -> guarde o token
TOKEN=$(curl -s -X POST $B/api/login -H 'Content-Type: application/json' \
  -d '{"username":"demo","password":"senha-forte-123"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["token"])')

curl -s -w " [%{http_code}]\n" $B/api/me -H "Authorization: Bearer $TOKEN"          # [200]
curl -s -w " [%{http_code}]\n" $B/api/templates -H "Authorization: Bearer $TOKEN"   # [200]

# Criar site
curl -s -w " [%{http_code}]\n" -X POST $B/api/sites -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"name":"Loja Demo","template":"landing-page"}'
# {"site":{"domain":"loja-demo-u1","view_url":"/site/loja-demo-u1/index.html",...}} [201]

curl -s -w " [%{http_code}]\n" $B/api/sites -H "Authorization: Bearer $TOKEN"       # [200]

# Sem token -> 401
curl -s -w " [%{http_code}]\n" $B/api/sites
# {"error":"authentication required"} [401]

# Logout invalidiza a sessão -> 200 e depois 401
curl -s -w " [%{http_code}]\n" -X POST $B/api/logout -H "Authorization: Bearer $TOKEN"
curl -s -o /dev/null -w "%{http_code}\n" $B/api/me -H "Authorization: Bearer $TOKEN"
# 401
```

### 9.4 Domínios customizados

```bash
# Bind no site que você acabou de criar (use o "domain" devolvido no passo anterior)
curl -s -w " [%{http_code}]\n" -X POST $B/api/domains -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"domain":"loja.demo.com","site_domain":"loja-demo-u1"}'
# {"domain":{...}} [201]

# Domínio malformado -> 400
... -d '{"domain":"sem_ponto","site_domain":"loja-demo-u1"}'      # {"error":"invalid domain"} [400]

# Domínio já vinculado -> 409
... -d '{"domain":"loja.demo.com","site_domain":"loja-demo-u1"}'  # {"error":"domain already bound"} [409]

# A partir daí o site responde pelo domínio novo:
curl -s -o /dev/null -w "%{http_code}\n" -H "Host: loja.demo.com" http://localhost:8080/index.html
# 200
```

Instruções de DNS (`GET /api/domains`) devolvem `{"dns":{"a_record":"","cname":""}}`
enquanto `EDGE_PUBLIC_IP`/`EDGE_PUBLIC_HOST` não estiverem definidos — exporta-os para
preencher o alvo das instruções.

### 9.5 Deploy assinado (`POST /deploy`)

```bash
# 1) sobe uma instância de teste com segredo
cd /tmp/superserver_deploy/current
EDGE_PORT=8099 DEPLOY_SECRET=demo-secret nohup ./edge-host/edge_host > /tmp/edge8099.log 2>&1 &
sleep 3

# 2) publica um site
cd /path/to/superserver
DEPLOY_SECRET=demo-secret python3 ai-landing-engine/deploy.py \
  --site-dir ai-landing-engine/output/site1.com --domain site1.com \
  --url http://127.0.0.1:8099/deploy
# deployed site1.com (200): {"domain":"site1.com","message":"deployed","timestamp":"..."}
```

O conteúdo antigo é substituído atomicamente (o arquivo `index.html` existente no
diretório de deploy foi trocado pelo conteúdo publicado).

**Casos de falha (todos verificados):**

```bash
# assinatura errada -> 401
DEPLOY_SECRET=wrong-secret python3 ai-landing-engine/deploy.py ... 
# deploy rejected (401): {"error":"invalid deploy signature"}

# timestamp fora da janela -> 401
# {"error":"deploy timestamp is malformed or outside the replay window"}

# tar com entrada "../" -> 400, deploy abortado e conteúdo intacto
# {"error":"deploy rejected: archive entry escapes the staging directory: ../../etc/pwned"}
```

Para assinar manualmente:

```
message   = "<timestamp>.<body>"          # timestamp = epoch em segundos
signature = hex(HMAC-SHA256(secret, message))
Headers: X-Tenant-Signature, X-Tenant-Timestamp, X-Tenant-Domain
```

### 9.6 Limites de requisição (413 / 408)

```bash
# Corpo maior que EDGE_MAX_BODY_BYTES (8 MB por padrão) -> 413
head -c 9000000 /dev/zero > /tmp/big.bin
curl -s -o /dev/null -w "%{http_code}\n" -X POST --data-binary @/tmp/big.bin http://localhost:8080/deploy
# 413

# Conexão que envia header e "trava" -> 408 após EDGE_READ_TIMEOUT_SECONDS (10 s)
python3 - <<'PY'
import socket, time
s = socket.create_connection(("127.0.0.1", 8080))
s.sendall(b"POST /deploy HTTP/1.1\r\nHost: site1.com\r\nContent-Length: 10\r\n\r\n")
s.settimeout(20); t0 = time.time()
print(s.recv(4096).split(b"\r\n")[0].decode(), "após %.1fs" % (time.time()-t0))
PY
# HTTP/1.1 408 Request Timeout após 10.2s
```

### 9.7 Path traversal (confinamento de arquivos)

```bash
curl -s --path-as-is -o /dev/null -w "%{http_code}\n" \
  -H "Host: site1.com" "http://localhost:8080/../../etc/passwd"
# 404  (o arquivo não é retornado)
```

### 9.8 Rate limit

Após `EDGE_RATE_LIMIT_MAX` tentativas de login (padrão 30) na mesma janela:

```
{"error":"too many login attempts, try again later"}   [429]
```

Coberto por `test_28_login_attempts_rate_limited`.

### 9.9 Migrações idempotentes

```bash
# 1ª subida: lista todas as migrações e roda os seeds
# 2ª subida no mesmo banco: NENHUMA linha de "Running migration"
```

Saída real da segunda subida:

```
SQLite database connection established, schema synced, migrations and seeds run.
Master listening on port 8098
```

---

## 10. Parar e limpar

```bash
# para todos os edge_host (master e workers)
pkill -x edge_host

# deploy
rm -rf /tmp/superserver_deploy /tmp/deploy_*

# dados locais (SQLite é regerado no próximo startup)
rm -f hosting_admin.sqlite edge-host/hosting_admin.sqlite

# saídas geradas
rm -rf ai-landing-engine/output/*
```

---

## 11. Solução de problemas

| Sintoma | Causa provável | Solução |
|---|---|---|
| `The source directory ... does not appear to contain CMakeLists.txt` | `cmake` rodado na raiz do repo | `cd edge-host` antes (seção 4.1) — o `CMakeLists.txt` só existe em `edge-host/` |
| `has no member named 'empty'` em `routes.h:239` | Bug no `HEAD` | Aplicar a correção da seção 3 |
| `OpenSSL libcrypto ... is required` no CMake | `libssl-dev` ausente | `sudo apt-get install libssl-dev` |
| `edge_host binary not found` nos testes | Não compilou | `cd edge-host && cmake -DCMAKE_BUILD_TYPE=Release . && make` |
| `port already in use` | Instância anterior viva | `pkill -x edge_host` |
| Servidor serve `404` para tudo | `engine_dir` não resolvida | Rode o binário de dentro do deploy (`/tmp/superserver_deploy/current/edge-host/edge_host`) ou com `ai-landing-engine/` relativo ao CWD |
| Webhook devolve `500 deploy is not configured` | `DEPLOY_SECRET` não exportado | `export DEPLOY_SECRET=...` **antes** de subir o servidor |
| Super usuário `admin` não é criado | `.env` não carregado | `set -a; source .env; set +a` antes de subir |
| `test_integration.sh` não termina em shell sem TTY | Processo em background segura o stdout | Usar `nohup ... > log 2>&1 &` (seção 8.3) |
| Instruções de DNS vazias | `EDGE_PUBLIC_IP`/`EDGE_PUBLIC_HOST` ausentes | Exporte-as antes de subir |
| Testes passam mas o binário é velho | Build não rodou | Rebuild e rode a suíte de novo (seção 8.1) |

---

## Checklist final

- [ ] `libssl-dev`, `cmake`, `g++`, `python3-venv` instalados
- [ ] Correção da seção 3 aplicada
- [ ] `edge-host/edge_host` compilado
- [ ] venv do `ai-landing-engine` criado e dependências instaladas
- [ ] `python3 -m unittest discover -s tests -v` → **34 tests OK**
- [ ] `cd ai-landing-engine && python3 -m unittest discover -s tests -v` → **19 tests OK**
- [ ] `./create_test_pages.sh && ./deploy.sh && ./test_integration.sh` → **PASSED**
- [ ] Deploy assinado: publicação `200`, assinatura inválida `401`, timestamp velho `401`, traversal `400`
- [ ] `413` acima do limite de corpo, `408` após o timeout, `404` em traversal de path
- [ ] Migrações: segunda subida sem "Running migration"
- [ ] `openspec validate --specs --strict` → 18 passed
