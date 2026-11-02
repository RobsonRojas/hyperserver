## 1. Reconcile

- [x] 1.1 Divergências conhecidas corrigidas nos artefatos (cartão na indicação, cache da tela do site, menu sem `<details>`, `noscript` do GTM)
- [x] 1.2 Itens adiados registrados como tarefas abertas nos changes de origem

## 2. Archive

- [x] 2.1 Arquivados os changes cujas tarefas estão todas concluídas
- [ ] 2.2 Arquivar os demais quando as tarefas de implantação e validação em produção forem concluídas (Stripe, indicação, afiliados, relatório, páginas de segmento, painel e os de ciclos anteriores)

## 3. Traceability

- [x] 3.1 Linhas novas em `docs/traceability.md`, uma por requisito arquivado
- [x] 3.2 `ops/check_traceability.py --unarchived` lista changes concluídos e não arquivados e falha quando passam de 7 dias
