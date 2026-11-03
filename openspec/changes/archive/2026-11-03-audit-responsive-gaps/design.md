## Context

`tests/browser/responsive_check.mjs` já abre páginas por CDP em quatro larguras, mede overflow e alvos de toque, e roda dentro de `tests/browser/run.sh` com a plataforma local. A mudança estende esse teste em vez de criar outro.

## Goals / Non-Goals

**Goals:** medir antes de corrigir, cobrir todas as telas, produzir um relatório legível, corrigir na origem e travar com regressão.

**Non-Goals:** redesenhar telas, testar navegadores diferentes do Chrome do teste, medir desempenho.

## Decisions

### D1. Larguras e orientação como tabela
Lista `WIDTHS = [320, 375, 414, 600, 768, 1024, 1280, 1920]` e `LANDSCAPE = [[667,375],[844,390]]`, aplicadas com `Emulation.setDeviceMetricsOverride` (mobile ligado abaixo de 768 px). Mais larguras multiplicam as visitas; as páginas são carregadas uma vez e redimensionadas, não recarregadas, quando a página não depende da largura inicial.

### D2. Lista de telas derivada, não escrita à mão
As rotas do painel são extraídas do `index.html` (tabela de rotas do roteador). O teste falha se uma rota não estiver na lista verificada nem em uma lista explícita de exceções com motivo. Isso cumpre "tela nova entra na mesma change".

### D3. Novas checagens
- **Texto mínimo:** `getComputedStyle(fontSize) < 14` em nós de texto visíveis do corpo, ignorando rótulos de selo e legendas marcadas como exceção.
- **Cobertura por fixos:** para cada elemento `position: fixed|sticky` visível, `elementsFromPoint` no centro de controles e links interativos; se o elemento no topo for um fixo que não é o próprio controle, é cobertura. Fixos que se sobrepõem entre si também falham.
- **Proporção de imagem:** `naturalWidth/naturalHeight` contra `clientWidth/clientHeight`, tolerância de 2%, exceto onde `object-fit` está definido.
- **Zoom 200%:** largura efetiva dividida por dois (viewport de 640 px a 1280 px de CSS) mantendo a regra de overflow e a presença do menu.
- Alvos de toque seguem a regra existente de 44 px, com a mesma lista de exceções de texto em linha.

### D4. Relatório
O teste acumula falhas em uma lista e, no fim, grava `docs/responsive-audit.md` (tabela por página/largura/elemento/medida, mais o total verificado), e sai com código de erro se houver falha. A primeira execução é a auditoria: ela define o que será corrigido.

### D5. Correções só na origem
Cada falha é resolvida no CSS base, no template ou no CSS do painel. Exceções ficam em um arquivo `tests/browser/responsive_exceptions.json`, cada uma com motivo, e revisadas na change.

## Risks / Trade-offs

- **Falsos positivos** em texto e cobertura: mitigados pela lista de exceções com motivo, que é revisada, e não por limites frouxos.
- **Tempo do teste cresce** (8 larguras + paisagem + zoom): páginas são redimensionadas sem recarregar; se passar de 5 minutos, as larguras extras rodam só quando `RESPONSIVE_FULL=1`, e as quatro originais continuam no padrão.
- **Chrome único:** não substitui teste em aparelho real; registrado como limite no relatório.

## Migration Plan

1. Estender o teste e rodar uma vez só para medir (sem corrigir). 2. Revisar o relatório e classificar falhas em correção ou exceção. 3. Corrigir e repetir até zerar. 4. Manter o teste no `run.sh`.

## Open Questions

- Teste em aparelho físico ou serviço de nuvem fica fora desta change.
