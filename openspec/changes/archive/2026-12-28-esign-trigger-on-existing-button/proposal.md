## Why

Em um site enviado, o dono quer que o botão da própria página (ex.: "Assinar procuração") abra o formulário de assinatura. Hoje a plataforma sempre insere o seu botão "Assinar documento", e o script só liga o formulário a esse botão. O agente de IA não pode ajudar: pediu para "trocar" um botão pelo outro e a instrução foi lida ao contrário (corrigido em f8680f3), e editar o bloco da plataforma é recusado.

## What Changes

- Um elemento da página marcado com `data-esign-trigger` abre/fecha o formulário de assinatura do bloco da plataforma.
- Quando a página tem esse marcador, a plataforma insere só o formulário e as mensagens, sem o botão "Assinar documento".
- Sem marcador, nada muda.
- O agente de IA sabe adicionar o marcador a um botão do próprio dono (é edição de marcação do dono, não do bloco da plataforma).

## Capabilities

### Modified Capabilities
- `e-signature-button`: o gatilho do formulário pode ser um botão do próprio site.

## Impact

`ai-landing-engine/esign_button.py`, `esign.js`, prompt do `llm_adapter.py`, testes do motor e um teste de navegador. O site de teste `desmultado-teste-u2` não é alterado por esta mudança; o dono marca o botão pelo agente.
