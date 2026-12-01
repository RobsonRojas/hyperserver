## Context

`site_render.publish_rerender` já faz o ciclo completo: renderiza num staging, confere o lease, troca o diretório e chama `release_store.publish_release` quando `RELEASES_ENABLED`. Esse caminho exige metadados de template (`read_site_meta`) e só roda para sites de template.

Sites enviados (`template_name = "custom"`) não têm esses metadados: o `handle_upload_site` grava os arquivos validados em `output/<domínio>` com `std::ofstream`, um a um, e o agente reescreve arquivos in loco (`_publish_static_files`, com restauração manual em caso de erro). Nenhum dos dois toma lease nem publica release.

## Goals / Non-Goals

**Goals:** um site enviado, e cada edição dele, chega a todos os nós quando os releases estão ligados; a troca local passa a ser atômica; sem mudança de comportamento com os releases desligados.
**Non-Goals:** mover `output/` para o banco; mudar o formato de release; aceitar outros tipos de arquivo no upload; sincronizar o CRM (já está no banco); reescrever o fluxo de sites de template.

## Decisions

### D1. Uma função de publicação para qualquer diretório de site
Extrair do `publish_rerender` o trecho "troca atômica + release" para uma função em `site_render.py`/`release_store.py` que recebe o diretório e o conjunto de arquivos já validados, sem exigir metadados de template. O `publish_rerender` passa a usá-la (sem mudar de comportamento), e o upload e o agente também. Alternativa descartada: copiar o trecho para cada chamador, que divergiria como já divergiu.

### D2. O upload chama o motor para publicar, em vez de escrever em C++
O edge deixa de gravar arquivos com `std::ofstream` e passa os arquivos sanitizados ao motor (comando novo, por exemplo `site_agent.py publish-static`, no mesmo padrão dos outros `run_process`). O motor grava no staging, confere o fencing, troca e publica. Assim existe um só caminho de escrita, testado em Python. Custo: mais um processo por upload, aceitável (o validador já é um processo).

### D3. Lease por site, como na renderização
O edge toma o lease do site antes de publicar (o `jobs.h` já exporta `SS_FENCE_*` para o motor). Dois uploads ou uma edição concorrente do mesmo site não publicam ao mesmo tempo, e um detentor travado além do lease não grava nada.

### D4. Falha de armazenamento não derruba o site local
Como no `publish_rerender`: o site local já está no ar; se o release falhar, a resposta traz `release_error` e o painel mostra o aviso. O estado fica divergente até a próxima publicação bem-sucedida, o que é registrado em log e na resposta. Alternativa descartada: reverter o local, que perderia o upload do usuário por uma falha de infraestrutura.

### D5. Exclusão remove os releases
`handle_delete_site` hoje só apaga `output/<domínio>`. Com releases ligados, passa a chamar uma remoção no `release_store` (ponteiro e releases). Os outros nós removem o diretório local no próximo `sync` quando o ponteiro sumir. Sem isso, um site apagado ressuscita em qualquer nó que sincronize.

### D6. Migração de sites já enviados
Sites enviados antes desta change não têm release. Um comando de uma vez só publica o diretório atual de cada site `custom` como primeiro release, idempotente, para rodar na ativação.

## Risks / Trade-offs

- **Mais lento e mais pontos de falha por upload** (processo do motor, armazenamento remoto). Mitigado pelo D4 e pelo limite de 5 MB do pacote.
- **Divergência temporária entre nós** se o armazenamento compartilhado falhar. Mitigado por `release_error` visível e pelo reenvio na próxima edição; o `sync` converge quando o armazenamento volta.
- **Tocar o caminho de escrita do agente**, que hoje tem restauração própria. Os testes existentes (`test_uploaded_static_agent.py`, `test_site_upload.py`) precisam continuar verdes sem mudar de expectativa.
- **Ordem dos eventos na exclusão** (apagar no banco, no disco e no armazenamento sem transação única). Falha no meio deixa resíduos; a remoção é idempotente e pode ser repetida.
