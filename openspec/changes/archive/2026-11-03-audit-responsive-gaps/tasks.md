## 1. Estender a verificação

- [x] 1.1 `responsive_check.mjs`: larguras 320, 375, 414, 600, 768, 1024, 1280, 1920 e paisagem 667x375 e 844x390
- [x] 1.2 Lista de telas do painel derivada das rotas do `index.html`, com falha para rota não coberta e arquivo `responsive_exceptions.json` com motivo por exceção
- [x] 1.3 Cobrir uma página de cada template, de cada elemento injetado, do formulário do CRM e dos dois perfis do painel (dono e administrador, incluindo CRM)
- [x] 1.4 Novas checagens: texto menor que 14 px, cobertura por elementos fixos e sobreposição entre fixos, proporção de imagens, zoom de 200%
- [x] 1.5 Gravar `docs/responsive-audit.md` com cada falha (página, largura, elemento, medida) e o total verificado; sair com erro se houver falha

## 2. Auditar

- [x] 2.1 Rodar a verificação ampliada sem corrigir nada e guardar o relatório inicial
- [x] 2.2 Classificar cada falha como correção ou exceção justificada

## 3. Corrigir

- [x] 3.1 Corrigir na origem as falhas dos templates e dos elementos injetados (CSS base, templates, `badge.py`, `tracking.py`, `lead_form.py`, `crm_forms.py`, `segment_pages.py`)
- [x] 3.2 Corrigir as falhas do painel em `admin-panel/index.html` e reconstruir o CSS do painel
- [x] 3.3 Repetir a verificação até o relatório ficar sem falhas

## 4. Fechar

- [x] 4.1 Manter o teste no `tests/browser/run.sh` (larguras extras sob `RESPONSIVE_FULL=1` se o tempo passar de 5 minutos) e rodar a suíte do navegador e o `a11y`
- [x] 4.2 Documentar no `docs/` como adicionar tela ou template à lista verificada e `openspec validate audit-responsive-gaps --strict`
