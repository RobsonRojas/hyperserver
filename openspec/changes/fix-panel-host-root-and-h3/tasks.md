## 1. Diagnóstico

- [ ] 1.1 (pendente: depende do navegador do usuário; hoje a raiz do admin já responde 200 em produção e o Chrome headless não reproduz o erro) Abrir `https://admin.ideiasemacao.com.br/` no navegador com DevTools (aba Rede) e registrar o protocolo (h2 ou h3) e o motivo do `ERR_INVALID_RESPONSE`
- [ ] 1.2 Repetir com HTTP/3 desligado no navegador (`chrome://flags` ou `--disable-quic`) e anotar se o erro muda para 404 ou some

## 2. Raiz do painel

- [x] 2.1 Em `edge-host/src/main.cpp`, mover o mapeamento de `/` para `/admin/index.html` para fora de `if (host_enforced)`, mantendo a condição `panel_surface`
- [x] 2.2 Confirmar que hosts de sites continuam sem receber o painel em `/`

## 3. Erros com corpo

- [x] 3.1 Localizar onde o edge monta respostas de erro e fazer com que 4xx/5xx gerados por ele levem `Content-Type` e corpo genérico não vazio
- [x] 3.2 Garantir que o corpo do 404 seja idêntico para rota inexistente e rota de outra superfície

## 4. HTTP/3 (conforme 1.x)

- [ ] 4.1 (aguarda o diagnóstico 1.x; sem evidência de que o h3 seja a causa) Se o h3 for a causa: publicar `443:443/udp` em `docker-compose.yml` e documentar a liberação de UDP 443 em `ops/TLS.md`; plano B: `servers { protocols h1 h2 }` no Caddyfile
- [ ] 4.2 Se o h3 não for a causa: registrar a conclusão em `ops/TLS.md` e não alterar o Caddy

## 5. Testes e documentação

- [x] 5.1 Em `tests/host_routing_smoke.sh`, cobrir `/` nos hosts admin e usuário com `HOST_ROUTING_ENFORCE=false` e `true`, e no host de site
- [x] 5.2 Cobrir 404 com `Content-Type` e corpo não vazio
- [x] 5.3 Atualizar `ops/DEPLOY.md` e `ops/DOMAINS.md` com o comportamento da raiz dos hosts de painel
- [x] 5.4 Rodar `./test_e2e.sh` e o `ctest` do edge-host

## 6. Release

- [ ] 6.1 Fazer o deploy com `ops/setup-and-deploy.sh deploy` e confirmar `verify` sem falhas
- [ ] 6.2 Validar no navegador `https://admin.ideiasemacao.com.br/` e `https://usuario.ideiasemacao.com.br/`
