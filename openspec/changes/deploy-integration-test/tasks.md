## 1. Preparar Payload de Teste

- [x] 1.1 Criar estrutura de diretórios para as 5 páginas de teste (ex: no diretório `ai-landing-engine/output/` que o deploy.sh copia).
- [x] 1.2 Gerar `index.html`, `style.css` e `app.js` simples para cada uma das 5 páginas.

## 2. Executar Deploy

- [x] 2.1 Executar `./deploy.sh` localmente para compilar o Edge Host e copiar os artefatos de teste para `/tmp/superserver_deploy`.

## 3. Validar Integração

- [x] 3.1 Criar o script `test_integration.sh` que faz o `curl` mapeando os domínios virtuais para `localhost` na porta 8080 (ex: `curl -H "Host: site1.com" http://localhost:8080`).
- [x] 3.2 Executar `test_integration.sh` e assegurar que as 5 páginas, seus CSS e JS estão sendo entregues com sucesso.
