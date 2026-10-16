## 1. Script de Deploy

- [x] 1.1 Criar `deploy.sh` na raiz do projeto.
- [x] 1.2 Implementar rotina de compilação do Edge Host (`make release` ou `cmake` com `-O3`).
- [x] 1.3 Implementar a troca atômica (symlink/rename) dos binários do Edge Host e reiniciar o master de forma limpa.
- [x] 1.4 Adicionar lógica para copiar os arquivos do AI Landing Engine para o diretório de destino.
- [x] 1.5 Validar o script executando `deploy.sh` em um ambiente local simulado.
