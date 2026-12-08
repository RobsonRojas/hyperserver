## 1. Leitura sob demanda

- [x] 1.1 `search_in_files` e `read_range` (bruto, inclusive scripts, bloco da plataforma mascarado, limites de resultados e de tamanho)
- [x] 1.2 Catálogo, esquemas e regras no prompt (`llm_adapter.py`); testes das duas ferramentas

## 2. Ciclo e sessão

- [x] 2.1 Módulo de sessão em disco (token, dono, domínio, TTL de 15 minutos, varredura)
- [x] 2.2 `llm_adapter`: conversa com ferramentas de leitura e custo por passo
- [x] 2.3 `site_agent.run_loop` com `LLM_AGENT_MAX_STEPS`, `LLM_AGENT_MAX_USD`, `LLM_AGENT_LOOP`; parada sem aplicar ao estourar
- [x] 2.4 `ask_user` (pergunta com até 4 opções) e continuação pela resposta
- [x] 2.5 Modelo forte opcional (`LLM_AGENT_STRONG_MODEL`)
- [x] 2.6 Testes do ciclo com o provedor simulado: o rótulo dentro do script do Desmultado (enviado) e uma mudança em site de modelo

## 3. Prévia, aplicar, descartar e desfazer

- [x] 3.1 Ciclo roda em cópia do site (os dois tipos, sem releases); prévia = diferença entre a cópia e o original
- [x] 3.2 Aplicar: conferir hash, guardar cópia para desfazer (limite 20 MB), reaplicar as edições no site real, restaurar se uma falhar
- [x] 3.3 Descartar e desfazer (um nível), com release quando `RELEASES_ENABLED`
- [x] 3.4 Testes: aplicar, descartar, site mudou, expiração, desfazer duas vezes

## 4. Borda e painel

- [x] 4.1 `POST /api/agent` com `status` (`applied`, `question`, `preview`) e rotas `answer`, `apply`, `discard`, `undo`; quota só ao aplicar
- [x] 4.2 Painel: pergunta com botões, prévia antes/depois, Aplicar, Descartar e Desfazer (texto, nunca HTML); CSS recompilado
- [x] 4.3 Testes da borda e de navegador (`agent_check.mjs`)

## 5. Documentação e verificação

- [x] 5.1 `.env.example`, `LLM_SETUP.md` e `ops/DEPLOY.md` com as variáveis novas e o custo estimado
- [ ] 5.2 Suíte do motor, da borda, de navegador e CI
- [ ] 5.3 Em produção, no `desmultado-teste-u2`: o pedido do "Nome completo" com o nome do sócio administrador; conferir a pergunta ou a prévia, aplicar e desfazer
