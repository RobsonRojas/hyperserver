# TLS com Caddy (terminador nativo, sem Docker)

O Superserver opera com o `edge-host` ouvindo localmente na porta 8080. O **Caddy** atua como terminador TLS na frente, emitindo/renovando certificados via ACME (Let's Encrypt) automaticamente.

## Objetivo

- HTTPS obrigatório na porta pública (443)
- Redirecionamento HTTP→HTTPS preservando caminho e query
- Certificados automáticos com renovação
- Não expor `/healthz` nem `/metrics` publicamente (devem ser acessados via `127.0.0.1:8080`)
- Rodar nativamente via **systemd** (sem containers)

## Pré-requisitos

- Domínio apontado para o IP público da máquina (A/AAAA)
- Porta 80 e 443 liberadas no firewall
- Caddy instalado nativo: <https://caddyserver.com/docs/install#linux>
- `edge-host` rodando ou pronto para rodar

## Configuração

### 1) Ajustar o `edge-host` para bind interno

No `.env` ou no drop-in do systemd do `edge_host.service`, definir:

```env
EDGE_BIND=127.0.0.1
EDGE_PORT=8080
```

> Durante transição, pode-se manter `EDGE_BIND=0.0.0.0` temporariamente (HTTP puro) até o Caddy estar em produção e testado. Após validação, trocar para `127.0.0.1`.

### 2) Copiar o `Caddyfile`

Copie `ops/Caddyfile` para `/etc/caddy/Caddyfile`:

```bash
sudo cp ops/Caddyfile /etc/caddy/Caddyfile
sudo chown root:root /etc/caddy/Caddyfile
sudo chmod 644 /etc/caddy/Caddyfile
```

Edite `/etc/caddy/Caddyfile` substituindo `your-domain.example, www.your-domain.example` pelo(s) seu(s) domínio(s) real(is). Ajuste `email` para um contato válido (usado pelo Let's Encrypt).

Para testes com certificados autoassinados/staging: descomente `acme_ca https://acme-staging-v02.api.letsencrypt.org/directory`. Para produção, deixe comentado (Let's Encrypt produção).

### 3) Criar unit systemd (documentado)

Recomenda-se que o Caddy já tenha sua unit oficial (`caddy.service`) após a instalação. Garanta dependência entre serviços: o Caddy deve iniciar após o `edge_host` estar pronto.

Exemplo de drop-in `/etc/systemd/system/caddy.service.d/override.conf`:

```ini
[Unit]
After=edge_host.service
Wants=edge_host.service

[Service]
Restart=on-failure
```

Carregue e reinicie:

```bash
sudo systemctl daemon-reload
sudo systemctl restart edge_host
sudo systemctl enable --now caddy
```

## Validação

### HTTPS e redirecionamento

```bash
curl -I http://seu-dominio.com/  # deve retornar 301/302 para https://
curl -I https://seu-dominio.com/ # deve retornar resposta do edge_host (200 se site existir)
```

### SNI multi-tenant

A mesma instância deve responder para domínios configurados (sites multi-tenant) — o `Host` header é preservado pelo Caddy e tratado pelo `edge_host`.

### ACME challenge

Em produção (porta 80 aberta), o Caddy obtém e renova certificados automaticamente. Em staging/local, use o modo staging do Let's Encrypt ou certificados autoassinados conforme necessidade.

### Health/metrics não expostos

```bash
curl -I https://seu-dominio.com/healthz  # deve retornar 404 do edge_host (não encontrado via proxy público) OU 404 do próprio Caddy? com regra @not_internal não roteamos /healthz/metrics; fallback: Caddy retorna 404
# Para validar saúde internamente:
curl -I http://127.0.0.1:8080/healthz
```

> O `Caddyfile` **não** faz reverse proxy de `/healthz` nem `/metrics` — eles permanecem acessíveis apenas via bind interno (`127.0.0.1:8080`).

## Operação

- **Renovação**: automática pelo Caddy (a cada ~60 dias). Verifique `systemctl status caddy` e logs em `/var/log/caddy/`.
- **Rollback**: remova o Caddy ou pare o serviço; altere `EDGE_BIND=0.0.0.0` no `edge_host` e reinicie (retorna ao HTTP puro temporariamente).
- **Logs**: acesso via Caddy em `/var/log/caddy/superserver.access.log` (formato JSON). O `edge_host` também pode emitir seu próprio access log (ver spec de observabilidade) — ambos complementares.
- **Segurança**: mantenha atualizações do Caddy. Não exponha a API/admin do Caddy publicamente; use ACLs se necessário.

## Notas

- Instalação **nativa**, sem Docker. Unit `caddy.service` é fornecido pelo pacote oficial (documentado aqui para dependência com `edge_host`).
- O `ops/caddy.service` (opcional) foi omitido intencionalmente — prefira a unit do pacote oficial; este documento cobre a configuração necessária.

## Hosts do painel, subdomínios e domínios próprios (host-based routing)

O Caddy atende três grupos de nomes (ver `ops/Caddyfile` e `ops/Caddyfile.compose`):

| Nome | Certificado | Quem usa |
| --- | --- | --- |
| `admin.ideiasemacao.com.br`, `usuario.ideiasemacao.com.br` | wildcard `*.ideiasemacao.com.br` (DNS-01) | painéis |
| `<sub>.ideiasemacao.com.br` | o mesmo wildcard, sem emissão por site | sites com subdomínio grátis |
| domínio próprio do cliente | sob demanda (HTTP-01/TLS-ALPN), só se o edge aprovar | sites com domínio próprio |

- **Wildcard exige DNS-01.** Use um Caddy com o módulo do provedor DNS (`ops/caddy/Dockerfile`, argumento
  `DNS_MODULE`) e defina `DNS_API_TOKEN` (token com escopo só da zona). O provedor é a **GoDaddy** (`dns godaddy`); para outro
  provedor, troque o módulo e a linha `dns` nos Caddyfiles. O formato do token do módulo `caddy-dns/godaddy`
  (chave e segredo da API) deve ser conferido no README do módulo. A API de DNS da GoDaddy pode estar
  restrita a contas elegíveis: se a emissão falhar com 403, veja a nota em `design.md` da change.
- **Emissão sob demanda controlada.** O Caddy consulta `GET /internal/tls-ask?domain=<nome>` no edge antes de
  emitir. A resposta é `200` só para os hosts de painel, subdomínio atribuído ou domínio verificado; qualquer
  outro nome recebe `404` e nenhum certificado é emitido. O endpoint responde `404` a pedidos que passaram
  pelo proxy público (cabeçalhos `X-Forwarded-*`) e o Caddy o bloqueia em `/internal/*`.
- **Teste:** `curl -s -o /dev/null -w '%{http_code}' 'http://127.0.0.1:8080/internal/tls-ask?domain=loja.ideiasemacao.com.br'`.
