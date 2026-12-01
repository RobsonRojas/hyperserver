## Why

O mecanismo de releases versionados do `plan-scale-out` (`release_store.py`, ligado por `RELEASES_ENABLED`) existe para que vários nós sirvam o mesmo site. Hoje só o `publish_rerender` dos sites de template o usa. O upload de HTML, CSS e JS (`POST /api/sites/upload`) e as edições do agente em sites enviados escrevem direto em `output/<domínio>` do nó que atendeu o pedido. Com mais de um nó, um site enviado existe só nesse nó: os outros respondem 404, e um nó novo nunca o recebe. O `docs/postgres-migration-plan.md` já lista o `output/` como fora da migração, mas sem plano para ele.

## What Changes

- O upload passa a publicar um release do site depois de gravar os arquivos, como o `publish_rerender` faz, com o mesmo fencing por lease.
- As edições do agente em sites enviados (`replace_in_file` e a publicação de arquivos estáticos) passam a publicar um release a cada alteração aplicada.
- A gravação local passa a ser atômica (diretório de staging e troca), como já é nos sites de template, em vez de arquivo por arquivo.
- Falha ao publicar o release não desfaz o site local (que já está no ar), é reportada na resposta e fica visível para o dono, igual ao `publish_rerender`.
- Excluir um site enviado remove também seus releases do armazenamento compartilhado, e o `sync` dos outros nós remove o diretório local que sobrou.
- Com `RELEASES_ENABLED` desligado (padrão), nada muda: um nó único segue como hoje.
- Sem mudança no validador de upload nem nos limites de tamanho.

## Capabilities

### New Capabilities
<!-- Nenhuma: os requisitos entram nas capacidades existentes. -->

### Modified Capabilities
- `custom-html-site-upload`: o site enviado fica disponível em todos os nós quando os releases estão ligados.
- `ai-site-customizer`: edições em sites enviados também viram release.

## Impact

- `edge-host/src/routes.h`: `handle_upload_site` (gravação atômica e chamada de publicação) e `handle_delete_site` (remoção dos releases).
- `ai-landing-engine`: `site_agent.py` (`_publish_static_files`, `replace_in_uploaded_file`), `release_store.py` (função de publicação para sites sem metadados de template e remoção de um site), possivelmente um comando de linha para o edge chamar.
- `tests/test_site_upload.py`, `tests/test_scale_out.py` e testes do motor.
- `docs/cluster.md` e `ops/DEPLOY.md`.
- Depende de `plan-scale-out` (releases e fencing). Não depende das changes de CRM.
