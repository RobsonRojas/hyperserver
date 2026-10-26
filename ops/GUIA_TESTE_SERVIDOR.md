# Guia de teste: subir o Superserver num servidor do zero

Este guia sobe o sistema em um servidor Linux limpo e testa as funções pelas
telas web (painel `/admin/` e páginas dos sites). Use um servidor de teste, não
de produção. Os itens de produção estão em [PRODUCTION_PENDING.md](PRODUCTION_PENDING.md).

> Nota: os passos de tela foram escritos a partir do código do painel
> (`admin-panel/index.html`) e dos endpoints da API. Os rótulos exatos de botões
> e mensagens podem diferir um pouco do que você vê. Quando algo não bater,
> anote o texto real na tabela do passo 12.

## Antes de começar: o que a interface cobre

| Função | Pela tela web? |
| --- | --- |
| Cadastro, login, perfil, troca de senha | Sim |
| Recuperação de senha | Sim (com e-mail configurado; ver passo 10) |
| Criar site a partir de template | Sim |
| Ver o site publicado | Sim |
| Customizar o site por instrução em texto | Sim |
| Exportar dados e excluir conta (LGPD) | Sim |
| Adicionar domínio próprio | Sim, mas só até a mensagem "Configure o DNS" |
| **Ver o registro TXT do domínio** | **Não**: use a API (passo 11) |
| **Verificar o domínio** | **Não**: use a API (passo 11) |
| **Override administrativo** | **Não**: use a API (passo 11) |

Ou seja: a verificação de domínio ainda depende de chamadas de API. Esse é um
item pendente do produto, registrado em `PRODUCTION_PENDING.md`.

Nos passos de API, os comandos usam `curl`. Eles aparecem só quando não há tela.

---

## Caminho público: `hyperserver.ideiasemacao.com.br`

Esta seção publica o sistema em `https://hyperserver.ideiasemacao.com.br`, com
certificado Let's Encrypt emitido pelo Caddy. Ela substitui o acesso por
`http://<IP>:8080` dos passos abaixo: onde o guia disser `http://<IP_DO_SERVIDOR>:8080`,
use `https://hyperserver.ideiasemacao.com.br`.

Use `<IP_DO_SERVIDOR>` para o IP público da máquina onde o sistema vai rodar.

### P1. Criar o registro DNS

Hoje o subdomínio não existe na zona `ideiasemacao.com.br` (consulta aos
nameservers `ns71`/`ns72.domaincontrol.com` retorna NXDOMAIN). No painel do seu
provedor de DNS, crie:

| Tipo | Nome | Valor | TTL |
| --- | --- | --- | --- |
| A | `hyperserver` | `<IP_DO_SERVIDOR>` | 600 |

Confira a propagação antes de seguir, porque o Let's Encrypt só emite o
certificado quando o nome já resolve para o servidor:

```bash
dig +short hyperserver.ideiasemacao.com.br A
```

Deve sair o IP do servidor. Se sair vazio, espere e repita.

### P2. Firewall

Portas públicas: **80** e **443**. A **8080** não deve ficar aberta ao público
nesta configuração, porque o edge escuta só em loopback.

```bash
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw deny 8080/tcp
sudo ufw enable   # se ainda não estiver ativo; confirme antes que a porta 22 está liberada
```

### P3. Instalar o Caddy

Siga a instalação oficial para Debian/Ubuntu: <https://caddyserver.com/docs/install#debian-ubuntu-raspbian>.
Depois confira:

```bash
caddy version
```

### P4. Configurar o Caddy

Crie o Caddyfile a partir do modelo do repositório, trocando o domínio e o e-mail:

```bash
sudo mkdir -p /var/log/caddy
sudo tee /etc/caddy/Caddyfile >/dev/null <<'EOF'
{
  email seu-email@exemplo.com
}

hyperserver.ideiasemacao.com.br {
  encode gzip
  log {
    output file /var/log/caddy/superserver.access.log
    format json
  }

  @not_internal {
    not path /healthz /metrics
  }

  reverse_proxy @not_internal 127.0.0.1:8080 {
    header_up X-Forwarded-Proto https
    header_up X-Forwarded-For {remote_host}
  }
}

http://hyperserver.ideiasemacao.com.br {
  redir https://{host}{uri} permanent
}
EOF
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

Pontos importantes:

- `/healthz` e `/metrics` não passam pelo Caddy, então não ficam públicos.
- O cabeçalho `X-Forwarded-Proto https` é o que faz o edge enviar HSTS. O edge
  só confia nesse cabeçalho quando escuta em loopback (passo P5).
- Use o e-mail real: o Let's Encrypt envia avisos de expiração para ele.

### P5. Ajustar o ambiente do edge para domínio público

Edite `/etc/superserver/edge.env`:

```bash
sudo tee /etc/superserver/edge.env >/dev/null <<'EOF'
EDGE_PORT=8080
# Escuta só em loopback: quem fala com o edge é o Caddy.
EDGE_BIND=127.0.0.1
ADMIN_USERNAME=admin
ADMIN_PASSWORD=<SENHA_FORTE_DO_ADMIN_COM_12+_CARACTERES>
DEPLOY_SECRET=<SEGREDO_LONGO_ALEATORIO>
# Não ligue o modo dev em domínio público: ele devolve tokens de reset na API.
# EDGE_DEV_MODE=1   <- deixe comentado
# Informa ao edge que há TLS na frente (além do X-Forwarded-Proto do Caddy).
TLS_TERMINATED=true
# Para o domínio de teste, configure SMTP para a recuperação de senha (ver ops/EMAIL.md).
EOF
sudo chmod 600 /etc/superserver/edge.env
```

Gere os segredos com `openssl rand -base64 32`. Com o modo dev desligado, a
recuperação de senha só funciona com SMTP configurado (ver `ops/EMAIL.md`).

### P6. Subir o edge e validar

Suba o edge como no passo 6 (`tmux` ou o serviço systemd). Depois confira, do
seu computador:

```bash
curl -sI https://hyperserver.ideiasemacao.com.br/admin/ | grep -iE 'strict-transport|content-security|x-frame'
curl -s https://hyperserver.ideiasemacao.com.br/healthz; echo
curl -s -o /dev/null -w "%{http_code}\n" https://hyperserver.ideiasemacao.com.br/admin/
curl -s -o /dev/null -w "%{http_code}\n" http://hyperserver.ideiasemacao.com.br/admin/
```

Resultados esperados:

- `Strict-Transport-Security` aparece na resposta HTTPS.
- `/healthz` pelo domínio público **não** devolve `ok`, porque o Caddy não o encaminha.
  Qualquer resposta que não seja `ok` está certa.
- `/admin/` devolve `200` em HTTPS.
- A chamada em HTTP redireciona para HTTPS (`301`).

Se o certificado não sair, confira `sudo journalctl -u caddy -n 50 --no-pager`.
O erro mais comum é o registro DNS (P1) ainda não ter propagado ou a porta 80
estar fechada.

### P7. Testes pela interface com a URL pública

Use `https://hyperserver.ideiasemacao.com.br/admin/` em todos os testes da seção
7. Nos passos de API, troque `http://<IP_DO_SERVIDOR>:8080` por
`https://hyperserver.ideiasemacao.com.br`.

Para o T11 (domínio próprio), o domínio de teste precisa ser um domínio que você
controla. O `hyperserver.ideiasemacao.com.br` não serve para esse teste, porque
já é o próprio endereço do sistema.

---

## 1. Requisitos do servidor

- Ubuntu 22.04 ou 24.04 (ou Debian equivalente), acesso `sudo`.
- Porta 8080 liberada no firewall para o seu IP (ou 80/443 se for usar o Caddy).
- Acesso de saída à internet: o painel carrega Vue e Tailwind de CDN.
- Um navegador no seu computador para os testes de tela.

Substitua nos comandos abaixo:

- `<IP_DO_SERVIDOR>`: IP público do servidor.
- `<DOMINIO_TESTE>`: um domínio que você controla (ex.: `teste.seudominio.com.br`),
  usado no passo 11.

## 2. Instalar pacotes do sistema

```bash
sudo apt-get update
sudo apt-get install -y git g++ cmake libssl-dev libcrypt-dev sqlite3 \
  python3 python3-pip python3-jsonschema python3-requests
```

## 3. Obter o código

Use o `main` do repositório (commit `3e7a717` ou posterior).

```bash
sudo mkdir -p /opt/superserver && sudo chown "$USER": /opt/superserver
git clone <URL_DO_REPOSITORIO> /opt/superserver
cd /opt/superserver && git log --oneline -1
```

Se o clone por SSH pedir chave, adicione a chave do servidor à conta com acesso
ao repositório.

## 4. Compilar o edge-host

```bash
cd /opt/superserver/edge-host
cmake -DCMAKE_BUILD_TYPE=Release .
make
ls -l edge_host
```

O binário sai em `/opt/superserver/edge-host/edge_host`. Ele acha o engine e as
migrações pelo próprio caminho, por isso deve rodar a partir dessa pasta.

## 5. Configurar o ambiente

Crie o arquivo de ambiente fora do repositório:

```bash
sudo mkdir -p /etc/superserver
sudo tee /etc/superserver/edge.env >/dev/null <<'EOF'
EDGE_PORT=8080
EDGE_BIND=0.0.0.0
ADMIN_USERNAME=admin
ADMIN_PASSWORD=TroqueEstaSenha123
DEPLOY_SECRET=TroqueEstePorUmSegredoLongo
# Somente para teste: devolve o token de reset na resposta da API
EDGE_DEV_MODE=1
EOF
sudo chmod 600 /etc/superserver/edge.env
```

- `ADMIN_PASSWORD` precisa ter pelo menos 8 caracteres. Se não tiver, o edge
  registra `super user not seeded` e não cria o admin.
- `EDGE_DEV_MODE=1` não pode ficar ligado em servidor público. Para os testes
  deste guia ele facilita a recuperação de senha.

## 6. Subir o edge-host

Para um teste simples, rode em primeiro plano em uma sessão `tmux`:

```bash
sudo apt-get install -y tmux
tmux new -s superserver
cd /opt/superserver/edge-host
set -a; . /etc/superserver/edge.env; set +a
./edge_host
```

Você deve ver as migrações rodando, `Seeding super user: admin` e
`Master listening on port 8080`. Para sair do `tmux` sem parar o serviço, use
`Ctrl+B` e depois `D`.

Para deixar rodando sozinho, use o serviço systemd abaixo (opcional):

```bash
sudo tee /etc/systemd/system/superserver-edge.service >/dev/null <<'EOF'
[Unit]
Description=Superserver edge host (teste)
After=network-online.target

[Service]
WorkingDirectory=/opt/superserver/edge-host
EnvironmentFile=/etc/superserver/edge.env
ExecStart=/opt/superserver/edge-host/edge_host
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now superserver-edge
sudo journalctl -u superserver-edge -n 20 --no-pager
```

Libere a porta no firewall, limitando ao seu IP quando possível:

```bash
sudo ufw allow from <SEU_IP> to any port 8080 proto tcp
```

Verifique do seu computador:

```bash
curl -s http://<IP_DO_SERVIDOR>:8080/healthz
```

Deve responder `ok`.

---

## 7. Testes pela interface web

Abra `http://<IP_DO_SERVIDOR>:8080/admin/` no seu navegador. Cada teste tem um
resultado esperado. Marque na tabela do passo 13.

### T1. Página inicial carrega

- **Ação:** abra `/admin/`.
- **Esperado:** tela de login com o título "SuperServer". Sem erro vermelho no
  console (F12).

### T2. Cadastro de usuário

- **Ação:** em `#/register`, crie a conta `maria` com um e-mail seu e senha de
  pelo menos 8 caracteres. Aceite os termos de consentimento.
- **Esperado:** entra direto no dashboard com "Olá, maria".

### T3. Login e logout

- **Ação:** clique em sair. Entre de novo com `maria`.
- **Esperado:** volta para a tela de login e depois entra no dashboard.
- **Negativo:** tente uma senha errada. Deve aparecer mensagem de credenciais
  inválidas, sem entrar.

### T4. Criar site a partir de template

- **Ação:** em `#/sites/create`, escolha o template **salão**, dê o nome
  "Salão da Maria" e salve.
- **Esperado:** o site aparece em "Meus sites" com um link para visualizar.

### T5. Ver o site publicado

- **Ação:** clique no link do site.
- **Esperado:** abre a página do salão em `/site/<dominio-gerado>/index.html`.

### T6. Customizar o site por instrução

- **Ação:** abra o site em `#/site/...`, escreva a instrução
  `mude a cor do cabeçalho para #00ff00` e envie.
- **Esperado:** mensagem de sucesso. Ao recarregar a página do site, o cabeçalho
  tem a nova cor.
- **Negativo:** envie algo sem sentido, como `faça qualquer coisa`. Deve
  aparecer uma explicação de que nada foi alterado.

### T7. Editar perfil

- **Ação:** em `#/profile`, troque o nome de usuário ou o e-mail e salve.
- **Esperado:** mensagem de sucesso. Dados atualizados ao reabrir a tela.
- **Negativo:** tente usar um nome com caracteres inválidos. Deve ser recusado.

### T8. Trocar senha

- **Ação:** em `#/password`, informe a senha atual e uma nova de 8 ou mais
  caracteres.
- **Esperado:** mensagem de sucesso. Saia e entre de novo com a senha nova.
- **Negativo:** informe uma senha atual errada. Deve ser recusado.

### T9. Privacidade e LGPD

- **Ação:** em `#/lgpd`, clique em **Exportar meus dados**.
- **Esperado:** baixa um arquivo com os dados da conta.
- Não teste a exclusão de conta com a conta principal. Use a conta descartável
  no passo 9, se quiser.

### T10. Recuperação de senha

- **Ação:** na tela de login, abra "esqueci a senha" (`#/forgot`) e informe
  `maria`.
- **Esperado:** mensagem genérica "se a conta existir, um link foi enviado".
- **Como pegar o link no modo de teste:** abra as ferramentas do navegador
  (F12), aba **Rede**, e veja a resposta de `/api/password/recovery`. Ela traz o
  campo `reset_path`, que é o link.
- Abra o `reset_path` no navegador (`#/reset/...`), defina nova senha e entre
  com ela.
- **Negativo:** use o mesmo link de novo. Deve ser recusado.

Se o SMTP estiver configurado (ver `ops/EMAIL.md`), o link chega por e-mail e a
resposta da API não traz o token.

### T11. Domínio próprio (parcial pela interface)

- **Ação:** no site, na seção **Domínio próprio**, informe `<DOMINIO_TESTE>` e
  salve.
- **Esperado:** mensagem "Domínio adicionado. Configure o DNS...". O domínio
  aparece na lista como pendente.
- **Confirme que não é servido:** em outro navegador, abra
  `http://<DOMINIO_TESTE>:8080/`. Antes da verificação, deve dar 404, mesmo que o
  DNS aponte para o servidor.

Para concluir a verificação, siga o passo 11.

### T12. Acesso negado a site de outra conta

- **Ação:** crie outra conta (`joao`), entre com ela e tente abrir o site da
  `maria` pelo endereço `/site/<dominio-da-maria>/index.html`.
- **Esperado:** a página abre, porque sites publicados são públicos. Confirme
  que `joao` **não** consegue editar o site da `maria` (a instrução de
  customização deve ser recusada com 403).

---

## 8. Testes por API (sem tela)

### Verificação de domínio (passo 11)

Use um domínio de teste que você controla. Para testes sem DNS real, pule para
o override administrativo.

1. Pegue o token e o registro TXT do domínio:

   ```bash
   TOKEN=$(curl -s -X POST http://<IP_DO_SERVIDOR>:8080/api/login \
     -H 'Content-Type: application/json' \
     -d '{"username":"maria","password":"<SENHA_DA_MARIA>"}' \
     | python3 -c 'import json,sys;print(json.load(sys.stdin)["token"])')
   curl -s http://<IP_DO_SERVIDOR>:8080/api/domains -H "Authorization: Bearer $TOKEN"
   ```

   Anote `record.name` e `record.value` do domínio.

2. Publique no DNS do seu domínio um registro **TXT** com esse nome e valor.

3. Peça a verificação:

   ```bash
   curl -s -X POST http://<IP_DO_SERVIDOR>:8080/api/domains/<DOMINIO_TESTE>/verify \
     -H "Authorization: Bearer $TOKEN"
   ```

   Esperado: `"result":"published"`. Se aparecer `missing`, o TXT ainda não
   propagou. Espere alguns minutos e repita.

4. Abra `http://<DOMINIO_TESTE>:8080/` no navegador. O site deve aparecer.

### Override administrativo (sem DNS)

```bash
ATOK=$(curl -s -X POST http://<IP_DO_SERVIDOR>:8080/api/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"<ADMIN_PASSWORD>"}' \
  | python3 -c 'import json,sys;print(json.load(sys.stdin)["token"])')
curl -s -X POST http://<IP_DO_SERVIDOR>:8080/api/admin/domains/<DOMINIO_TESTE>/verify \
  -H 'Content-Type: application/json' -H "Authorization: Bearer $ATOK" \
  -d '{"reason":"teste de servidor"}'
```

A ação fica registrada na tabela `domain_audit` do banco.

### Deploy assinado (opcional)

Publica um site por assinatura HMAC, como faz o `deploy.sh`. Use somente se
quiser testar o webhook de deploy. O segredo é o `DEPLOY_SECRET` do passo 5.

---

## 9. Teste de limites e segurança (rápido)

Estes testes são de linha de comando, mas são rápidos:

```bash
# Pedido malformado deve receber 400 e o servidor continua de pé
printf 'LIXO\r\n\r\n' | nc <IP_DO_SERVIDOR> 8080 | head -1
curl -s http://<IP_DO_SERVIDOR>:8080/healthz

# Cabeçalhos de segurança presentes
curl -sI http://<IP_DO_SERVIDOR>:8080/admin/ | grep -iE 'content-security|x-frame|x-content-type'
```

Esperado: a primeira linha é `HTTP/1.1 400 Bad Request`, o `healthz` responde
`ok`, e os cabeçalhos aparecem. Em HTTP puro, `Strict-Transport-Security` não
deve aparecer.

---

## 10. Recuperação de senha por e-mail (opcional)

Para o T10 sem o modo dev, configure SMTP em `/etc/superserver/edge.env` (ver
[EMAIL.md](EMAIL.md)), remova `EDGE_DEV_MODE=1` e reinicie o serviço. O link
chega no e-mail da conta.

## 11. Verificação de domínio: resumo do que é manual

Hoje a verificação exige a API (passo 8), e o registro TXT precisa ser publicado
pelo provedor de DNS do domínio. Não existe botão no painel para isso. Esse é o
principal gap de interface desta versão.

## 12. Checklist de resultados

| Teste | Passou? | Observação |
| --- | --- | --- |
| T1 Página inicial | | |
| T2 Cadastro | | |
| T3 Login e logout | | |
| T4 Criar site | | |
| T5 Ver site | | |
| T6 Customizar site | | |
| T7 Editar perfil | | |
| T8 Trocar senha | | |
| T9 Exportar dados | | |
| T10 Recuperação de senha | | |
| T11 Domínio pendente não é servido | | |
| Verificação de domínio (API) | | |
| Override administrativo (API) | | |
| T12 Edição negada a outra conta | | |
| Teste de limites (passo 9) | | |

## 13. Problemas comuns

- **`super user not seeded` no log:** `ADMIN_PASSWORD` tem menos de 8 caracteres
  ou `ADMIN_USERNAME` está vazio.
- **Painel em branco ou sem estilo:** o navegador não alcança os CDNs. Confira a
  internet do servidor ou do seu computador. No console (F12) aparece erro de
  CSP ou de carregamento do script.
- **Site dá 404 pelo domínio próprio:** o domínio está pendente. É o
  comportamento esperado até a verificação (passo 8).
- **`edge_host` não inicia por porta ocupada:** outro processo usa 8080. Confira
  com `sudo ss -ltnp | grep 8080`.
- **Criar site falha:** confira se o `python3` do sistema tem `jsonschema` e
  `requests` (passo 2).
- **Admin não entra:** o admin só é criado se não existia antes. Se você trocou
  `ADMIN_PASSWORD` depois do primeiro boot, a senha no banco continua a antiga.
  Use o fluxo de troca de senha do painel ou recrie o banco.

## 14. Limpeza

```bash
sudo systemctl disable --now superserver-edge   # se usou o serviço
rm -f /opt/superserver/edge-host/hosting_admin.sqlite
```

Apagar o `hosting_admin.sqlite` apaga todos os usuários e sites de teste.
