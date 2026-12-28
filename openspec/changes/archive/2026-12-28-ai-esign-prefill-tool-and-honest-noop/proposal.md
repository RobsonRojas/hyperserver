## Why

O dono pediu: `O campo "Nome completo", deve ser preenchido com os dados preenchidos no formulário "Atendimento Empresa" ou "Atendimento pessoa física"`. A IA respondeu "não encontrei no site o trecho que você descreveu. Cite o texto exato entre aspas", uma instrução inútil para um pedido de comportamento. Há duas causas:

1. **A IA não sabe que a assinatura existe.** O bloco da plataforma está oculto para ela (de propósito) e o inventário não diz que o site tem assinatura, quais botões do dono a abrem nem quais campos a página tem. "Nome completo" não aparece em lugar nenhum que ela veja, então ela escolhe `noop`.
2. **O `noop` é sempre trocado pela mensagem genérica** em sites enviados, mesmo quando a IA sabe dizer o que falta ou o que ela não conseguiu fazer.

## What Changes

- **Ferramenta estruturada `set_esign_prefill`** (sites enviados): recebe a página, o botão do dono (por id ou texto) e os seletores de nome e e-mail. Ela mesma garante o `data-esign-trigger` no botão e grava `data-esign-name-from` / `data-esign-email-from`, sem a IA copiar tags no `replace_in_file`.
- **Inventário da assinatura** para sites enviados: se a assinatura está ativa, a IA recebe `esign` (páginas com o bloco, botões do dono que a abrem, e se há botão da plataforma) e `page_fields` (campos de formulário da página fora do bloco: id, nome, rótulo, tipo e o formulário/título em que ficam).
- **Mensagem honesta**: quando a IA responde `noop`, o painel mostra o motivo dela (limitado, sem citar conteúdo do site) seguido dos exemplos, em vez de sempre "cite o texto exato". A mensagem genérica fica só para quando nenhum trecho citado foi achado.
- **Mais de um formulário**: se a página tem mais de um formulário com campo de nome (como "Atendimento Empresa" e "Atendimento Pessoa Física" no Desmultado), a IA deve usar o campo que é comum aos dois, ou perguntar qual quando não houver.

## Capabilities

### Modified Capabilities
- `ai-site-customizer`: ferramenta `set_esign_prefill`, inventário da assinatura e mensagem de `noop`.
- `e-signature-button`: preenchimento a partir de mais de um campo candidato.

## Impact

`ai-landing-engine/llm_adapter.py` (catálogo, prompt, inventário), `site_agent.py` (execução e mensagem), `site_locate.py` ou módulo novo para listar campos, `esign.js` (lista de seletores), testes do motor e do navegador. O site `desmultado-teste-u2` não é alterado por esta mudança.
