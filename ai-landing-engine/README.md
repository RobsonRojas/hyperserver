# AI Landing Engine

Motor de geração e customização de sites estáticos do Superserver.

- `site_render.py` — renderiza templates (`landing-page`, `real-estate`, `salon`) em HTML estático por domínio.
- `site_agent.py` — customizador por linguagem natural: interpretador determinístico (regex) primeiro, **LLM (Claude Haiku 4.5) como fallback** com catálogo fechado de ferramentas (`llm_adapter.py`).
- `deploy.py` — publicação assinada (HMAC-SHA256) no webhook do edge host.
- `tests/` — 45 testes unitários offline + golden set de 124 instruções (`eval_set.jsonl`) e runner (`run_eval.py`).

## Uso rápido

```bash
python3 site_render.py list
python3 site_render.py instantiate --template real-estate --domain imob.example.com --output output
python3 site_agent.py apply --site-dir output/imob.example.com --instruction "adicione uma entrada Blog no menu"
```

## Configuração do LLM

Funciona sem nenhuma configuração (modo determinístico). Para ativar a interpretação por IA, veja **[LLM_SETUP.md](LLM_SETUP.md)** — configurar, integrar e testar.

## Testes

```bash
python3 -m unittest discover -s tests -v     # unitários (offline)
python3 tests/run_eval.py                    # golden set (offline)
python3 tests/run_eval.py --mode live        # golden set contra o modelo real (requer chave)
```
