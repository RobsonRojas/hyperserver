## Context

Veja `proposal.md` (Why). O edge executa `site_render.py` como processo Python com o diretório do engine à frente do `sys.path`, então qualquer arquivo `.py` ali encobre um módulo de mesmo nome da biblioteca padrão. O Python 3.14 adicionou o pacote `compression` e, com ele, `gzip` passou a depender de `compression._common`. Outras versões podem adicionar módulos novos no futuro. O servidor usa o Python do sistema (3.14), enquanto a CI e a imagem Docker usam 3.12.

## Goals / Non-Goals

**Goals:**
- O engine volta a funcionar no servidor com Python 3.14.
- Uma colisão futura de nomes é pega pela CI, não em produção.
- O `verify` do deploy cobre o engine, não só o edge.

**Non-Goals:**
- Mudar o algoritmo ou o formato da compressão (`.gz` e `.br`).
- Fixar uma versão de Python no servidor ou criar um virtualenv para o engine.
- Reestruturar o engine num pacote com namespace próprio.

## Decisions

- **Renomear para `site_compression.py`**, seguindo o prefixo `site_` que o engine já usa (`site_render`, `site_agent`, `site_import`). Alternativa: tornar o engine um pacote e usar imports relativos. Descartada: é uma mudança muito maior para um único conflito, e o edge invoca os scripts pelo caminho do arquivo. Alternativa: remover o diretório do engine do `sys.path` com `-P` ou `PYTHONSAFEPATH`. Descartada porque quebraria os imports entre os módulos do engine.
- **Teste de colisão com `sys.stdlib_module_names`** (existe desde o Python 3.10) comparado com os `.py` do engine. Como o nome `compression` só entra nessa lista no 3.14, o teste também mantém uma lista fixa de nomes reservados conhecidos para pegar o caso em Python 3.12. Alternativa: confiar só na matriz de CI com 3.14. Mantida em conjunto: a matriz pega o efeito, o teste explica a causa.
- **Smoke do renderizador no `verify`:** executar `python3 <release>/ai-landing-engine/site_render.py list` com o diretório de trabalho de `shared/`, a partir de um diretório que o usuário `deploy` consegue ler. É barato, não escreve nada e passa pelos mesmos imports de uma criação real. Alternativa: criar um site de teste. Descartada porque escreve em `shared/output`.
- **Matriz de CI 3.12 e 3.14**, com 3.14 como o alvo de produção atual e 3.12 como o da imagem Docker.

## Risks / Trade-offs

- [Algum script ou doc ainda chama `compression.py` pelo nome antigo] → busca por `compression.py` e `import compression` antes de concluir; já mapeado em `site_render.py`, no teste, no `CMakeLists.txt`, no `main.cpp` (comentário) e na docstring.
- [Releases antigas ficam com o nome antigo no disco] → o rollback volta a uma release que já tinha o bug em Python 3.14; documentar que o rollback não repara esse erro.
- [A matriz 3.14 da CI pode falhar por outras incompatibilidades] → corrigir o que aparecer nesta mesma change ou registrar como tarefa separada.

## Migration Plan

1. Renomear, atualizar imports e rodar a suíte do engine em 3.12 e 3.14.
2. Publicar uma release e fazer `ops/setup-and-deploy.sh deploy`.
3. Conferir que o `verify` passa com o novo teste do renderizador e criar um site pelo painel.
4. Rollback: `ops/rollback.sh`; sem migração de banco nem de dados. Sites já gerados continuam válidos, porque os `.gz` e `.br` não mudam.
