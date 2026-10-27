# Containers (productionize-runtime-p1, group 6)

O edge pode rodar em Docker, com Caddy na frente, no lugar do serviço systemd. Os dois modos
convivem: ver a última seção.

## Imagem

- `Dockerfile` é multi-stage: compila o edge (Release) e o helper de brotli no estágio de build;
  o estágio de runtime tem só o binário, o engine, o painel, as migrações e as seeds.
- Roda como usuário `superserver` (uid 10001), sob `tini`, com `HEALTHCHECK` em `/healthz`.
- Imagens base estão fixadas pela tag `ubuntu:24.04` e `caddy:2.8.4`. Para uma release de
  produção, fixe também o digest.
- `.dockerignore` deixa de fora segredos (`.env`), bancos locais, builds e testes.

## Dados

| Volume | Conteúdo |
| --- | --- |
| `superserver_data` (`/data`) | `hosting_admin.sqlite` (WAL), cwd do processo |
| `superserver_sites` (`/app/ai-landing-engine/output`) | sites gerados, locks e prévias |
| `superserver_logs` | logs de acesso do Caddy |
| `caddy_data`, `caddy_config` | certificados e estado do Caddy |

O edge não publica porta: só o Caddy publica 80 e 443. A rede `internal` não é `internal: true`
porque o edge precisa de saída para SMTP e provedores de LLM.

## Configuração

Os segredos ficam fora do repositório, no arquivo indicado por `SUPERSERVER_ENV_FILE`
(padrão `/etc/superserver/edge.env`, o mesmo do systemd). Variáveis do compose:

- `SUPERSERVER_HOST`: domínio público (ex.: `hyperserver.ideiasemacao.com.br`).
- `CADDY_EMAIL`: e-mail para o Let's Encrypt.
- `SUPERSERVER_TAG`: tag da imagem (ver versionamento).

## Versionamento e rollback

- Cada build recebe a tag do commit: `superserver:<sha>`. A tag `local` é só para desenvolvimento.
- Uma tag nunca é reescrita. Para publicar, defina `SUPERSERVER_TAG=<sha>` e rode
  `docker compose up -d edge`.
- Para voltar, defina `SUPERSERVER_TAG` para o sha anterior e rode `docker compose up -d edge`.
  Não é preciso recompilar: a imagem anterior ainda existe localmente. Mantenha as últimas
  imagens (`docker image ls superserver`) até confirmar a release.
- As migrações são aditivas (ver `ops/DEPLOY.md`), então voltar a imagem anterior funciona
  com o banco já migrado.

Registro de imagens: a CI constrói e testa a imagem, mas não publica. Escolher o registro
(e as credenciais de push) é uma decisão pendente, em `ops/PRODUCTION_PENDING.md`.

## Subir

```bash
export SUPERSERVER_HOST=hyperserver.ideiasemacao.com.br CADDY_EMAIL=ops@exemplo.com SUPERSERVER_TAG=$(git rev-parse --short HEAD)
docker compose build edge
docker compose up -d
docker compose ps            # edge deve aparecer como healthy
curl -s https://$SUPERSERVER_HOST/admin/ -o /dev/null -w "%{http_code}\n"
```

## Migrar do systemd para o compose

1. Parar o serviço: `sudo systemctl stop superserver-edge`.
2. Copiar `hosting_admin.sqlite` e a pasta de sites para os volumes:
   `docker run --rm -v superserver_data:/data -v "$PWD":/src alpine cp /src/hosting_admin.sqlite /data/`
   e o mesmo para `ai-landing-engine/output` no volume `superserver_sites`.
3. Subir o compose e conferir `/healthz` e uma página de site.
4. Manter a unidade systemd desabilitada, mas instalada, por uma semana, para voltar se preciso.

## Os dois modos convivem

Durante a migração, o mesmo banco não pode ser usado por dois edges ao mesmo tempo. Pare um
antes de subir o outro. O deploy automático (`ops/deploy-release.sh`) continua valendo para o
modo systemd; o modo container é implantado com `docker compose up -d` a partir da tag.
