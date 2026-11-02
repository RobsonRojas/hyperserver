## Why

Cada site publicado é uma vitrine da plataforma. Um selo "Feito com …" no rodapé dos planos gratuito e de entrada gera visitas e cadastros sem custo, e removê-lo é um motivo claro de upgrade.

## Changes

- Selo no rodapé dos sites de planos sem o recurso de remoção, com link para a plataforma carregando o código de indicação do dono.
- Remoção do selo como feature do plano (entitlement).
- Opção de o dono ver como o selo aparece na pré-visualização.

## Capabilities

### New Capabilities

- `site-badge`: selo no rodapé dos sites gerados, controle por plano e link de indicação.

### Modified Capabilities

(nenhuma; o selo é requisito novo da capacidade `site-badge`)

## Impact

- `ai-landing-engine/site_render.py` e templates (rodapé); entitlement novo (ex.: `remove_badge`) em `plan_versions`; o edge informa ao renderizador se o selo é exigido.
- Depende de `add-referral-program` só para o parâmetro `ref` (funciona sem ele).
- Re-render dos sites existentes (`rerender-all`) ao ativar.
