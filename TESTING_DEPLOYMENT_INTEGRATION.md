# Guia de Teste de Integração e Deploy

Este documento detalha como replicar os testes de integração do Edge Host com o payload gerado para múltiplos domínios.

## Pré-requisitos

Certifique-se de estar na raiz do repositório (`/home/arpt2/git/robson/superserver`) e de que os scripts abaixo têm permissão de execução (se necessário, rode `chmod +x *.sh`).

## Passos para Replicar os Testes

### 1. Gerar os Arquivos de Teste
Isso vai criar as pastas e arquivos simulados de `site1.com` até `site5.com` dentro do diretório `ai-landing-engine/output/`:
```bash
./create_test_pages.sh
```

### 2. Executar o Script de Deploy
Isso compila o servidor Edge Host (em C++), prepara a pasta temporária de deploy (`/tmp/superserver_deploy`) e efetua a troca atômica usando links simbólicos:
```bash
./deploy.sh
```

### 3. Executar os Testes Automatizados
Este script verifica se o servidor `edge_host` está rodando em background (e o inicia, se não estiver) e, em seguida, dispara uma bateria de requisições via `curl` simulando o acesso HTTP para os 5 domínios:
```bash
./test_integration.sh
```

Se tudo ocorrer com sucesso, a saída será semelhante a:
```
  [OK] index.html served correctly.
  [OK] style.css served correctly.
  [OK] app.js served correctly.
...
Integration tests PASSED.
```

## Testando Manualmente (Opcional)

Se você desejar fazer um teste manual no servidor com ele em execução, use o comando `curl` injetando o cabeçalho `Host`:

```bash
# Testando o index.html do site 3
curl -v -H "Host: site3.com" http://localhost:8080/index.html
```
