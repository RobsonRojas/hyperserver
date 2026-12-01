## 1. Publicação comum
- [x] 1.1 Extrair do `publish_rerender` a troca atômica + release para uma função que aceita qualquer diretório de site e um conjunto de arquivos validados, sem metadados de template
- [x] 1.2 `publish_rerender` passa a usá-la sem mudar de comportamento (testes de `test_publish_rerender.py` verdes sem alteração)
- [x] 1.3 Comando de linha do motor (`site_agent.py publish-static`) que recebe os arquivos sanitizados por stdin, grava no staging, confere o fencing, troca e publica

## 2. Upload
- [x] 2.1 `handle_upload_site`: tomar o lease do site e chamar o comando em vez de gravar com `std::ofstream`; manter a validação, a reserva do domínio e a limpeza em caso de falha
- [x] 2.2 Incluir `release_id` ou `release_error` na resposta; o painel mostra o aviso quando houver erro
- [x] 2.3 Testes: upload com releases ligados aparece em outro nó após `sync`; falha de armazenamento mantém o site local e reporta; sem releases nada muda

## 3. Agente
- [x] 3.1 `_publish_static_files` e `replace_in_uploaded_file` publicam o release depois de aplicar a alteração (e só quando algo mudou)
- [x] 3.2 Edição recusada pela validação não cria release; erro de release é relatado na resposta do agente
- [x] 3.3 Testes em `test_uploaded_static_agent.py` e no fluxo HTTP da edição

## 4. Exclusão e migração
- [x] 4.1 `release_store`: remover ponteiro e releases de um site; `sync` apaga o diretório local de sites sem ponteiro
- [x] 4.2 `handle_delete_site` chama a remoção quando os releases estão ligados
- [x] 4.3 Comando idempotente que publica o diretório atual de cada site `custom` como primeiro release
- [x] 4.4 Testes: site apagado não volta em outro nó; repetir a migração não altera nada

## 5. Documentação e validação
- [x] 5.1 Atualizar `docs/cluster.md` (sites enviados passam a replicar) e `docs/postgres-migration-plan.md`
- [x] 5.2 `ops/DEPLOY.md`: ativação, migração dos sites antigos e como ler `release_error`
- [x] 5.3 Teste de dois nós com armazenamento compartilhado cobrindo upload, edição e exclusão (padrão de `test_scale_out.py`)
- [ ] 5.4 Validar em produção com `RELEASES_ENABLED` ligado em um site de teste
