## 1. Plano e dado

- [x] 1.1 Feature `remove_badge` nas versões de plano; contas do plano interno `legacy` nunca mostram o selo
- [x] 1.2 O edge decide e o motor obedece: `site.badge` gravado por `badge-set`, a partir do plano e do código de indicação
- [x] 1.3 Flag `BADGE_ENABLED` (desligada por padrão)

## 2. Render

- [x] 2.1 Injeção do selo antes de `</body>` em todas as páginas HTML (inclusive páginas de item), com estilo isolado
- [x] 2.2 Link com `ref`/UTM, `rel="noopener nofollow"` e `aria-label`
- [x] 2.3 Re-render por fila ao mudar de plano (admin ou Stripe), ao criar site e comando `rerender-all` já existente

## 3. Validação

- [x] 3.1 Testes de motor: com/sem selo, sem rodapé, páginas de item, flag, `ref` inválido (`ai-landing-engine/tests/test_badge.py`)
- [x] 3.2 Teste de edge: mudar de plano acrescenta e remove o selo (`tests/test_badge.py`)
- [x] 3.3 Documentado em `ops/DEPLOY.md`
