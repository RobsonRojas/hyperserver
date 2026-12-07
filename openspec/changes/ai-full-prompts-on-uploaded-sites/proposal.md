## Why

Em um site enviado o dono pede ao agente coisas que são comportamento, não troca de texto: por exemplo, que o campo "Nome completo" do formulário de assinatura venha preenchido com o que a pessoa digitou no formulário "Atendimento Empresa" ou "Atendimento Pessoa Física" da página. Hoje a IA só tem `replace_in_file` e `noop`; ela não acrescenta código e responde "não encontrei". O dono espera que um site enviado suporte pedidos completos, como um site gerado por modelo.

## What Changes

- **Camada 1, pré-preenchimento da assinatura**: o botão marcado com `data-esign-trigger` pode ter `data-esign-name-from` e `data-esign-email-from` com um seletor CSS. Ao abrir o formulário, `esign.js` copia o valor desses campos da página para "Nome completo" e "E-mail" (só se o campo da assinatura estiver vazio; o visitante pode corrigir). Sem os atributos, nada muda. O agente só acrescenta atributos.
- **Camada 2, inserir código**: nova ferramenta `insert_in_file(file, anchor, position, content)` que acrescenta HTML, CSS ou JS antes ou depois de um trecho existente (`anchor` copiado de `excerpts`, único no arquivo). O resultado passa pelo mesmo validador dos uploads, tem limite de tamanho, é publicado de forma atômica, e a resposta diz o que foi inserido.
- O bloco `data-esign-button` da plataforma continua fora do alcance da IA.

## Capabilities

### Modified Capabilities
- `e-signature-button`: pré-preenchimento do formulário a partir de campos da página.
- `ai-site-customizer`: ferramenta de inserção para sites enviados.

## Impact

`ai-landing-engine/esign.js`, `llm_adapter.py` (catálogo e prompt), `site_agent.py` (aplicação e validação), `site_upload_validator` (reuso), painel (resumo da inserção), testes do motor e do navegador. O site de teste `desmultado-teste-u2` não é alterado por esta mudança.
