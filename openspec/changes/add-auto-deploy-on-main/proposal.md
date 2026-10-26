## Why

Hoje a aplicação em produção só muda quando alguém roda `deploy.sh` à mão no servidor, depois de compilar e copiar arquivos. Isso é lento, depende de quem lembra dos passos e deixa a produção atrás da `main`. Um push ou merge na `main` já passa pela CI; falta ligar essa etapa ao servidor, de forma que a aplicação implantada reflita a `main` sem intervenção manual, com verificação de saúde e volta automática para a versão anterior se algo falhar.

## What Changes

- Um workflow de deploy roda a cada push ou merge na `main`, somente depois que a CI passar.
- O deploy refaz o ciclo completo no servidor: obter o código da `main`, compilar o edge-host em Release, atualizar o engine, o painel e as migrações, e reiniciar o serviço systemd.
- As migrações são aplicadas pelo próprio edge no boot (já é o comportamento atual); o deploy não executa SQL à parte.
- Antes de trocar a versão ativa, o deploy verifica o `healthz` da nova versão. Se falhar, reativa a versão anterior e reinicia o serviço.
- Um único deploy por vez; um novo push cancela a fila pendente, mas não interrompe um deploy em andamento.
- O histórico de releases é mantido com um número fixo de versões para permitir rollback manual.
- Segredos e variáveis de ambiente continuam fora do repositório, em `/etc/superserver/edge.env`, e não são alterados pelo deploy.
- **BREAKING (operacional):** o servidor passa a aceitar execução de comandos vindos do GitHub Actions. O acesso precisa ser restrito (ver design).

## Capabilities

### New Capabilities

- `continuous-deploy`: implantação automática e verificada da `main` no servidor de produção, com rollback.

### Modified Capabilities

_(nenhuma)_

## Impact

- **Repositório:** novo workflow `.github/workflows/deploy.yml`; ajuste no `deploy.sh` para o caminho de atualização.
- **Servidor:** diretório de releases com troca atômica por link simbólico, unidade systemd que aponta para o link ativo, usuário de deploy com permissão restrita.
- **Operação:** documentação em `ops/`, incluindo como acionar rollback manual.
- **Testes:** simulação local do deploy (diretório temporário e serviço fake) e um teste de falha de saúde que valida o rollback.
