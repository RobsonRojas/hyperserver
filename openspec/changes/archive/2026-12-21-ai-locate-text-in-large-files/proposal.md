## Why

Em produção, o agente de IA não consegue editar páginas grandes enviadas por upload. Teste real no site `desmultado-teste-u2` (`Desmultado.html`, 355 KB): a instrução "no título principal, que começa com Multa injusta, acrescente (teste)" voltou com "o texto não foi encontrado no inventário ou no preview dos arquivos". O provedor, a chave e o modelo estavam certos (resposta do `claude-haiku-4-5`, 14 062 tokens de entrada). O problema é o que o modelo enxerga.

Para um site de upload, `llm_adapter.build_inventory` manda ao modelo só os **primeiros 12 000 caracteres** de cada arquivo (`fh.read(12000)`). O título está no byte 32 726, e 317 KB do arquivo são scripts, então a parte útil da página nunca chega ao modelo. A ferramenta de edição (`replace_in_file`) exige um trecho literal que exista no arquivo, e o modelo não pode inventá-lo.

Isso atinge justamente o caso comum de quem sobe um site pronto: arquivos grandes, com muito script e CSS embutidos, onde o texto editável fica longe do começo. Hoje o resultado é uma recusa que o usuário não tem como contornar.

Há um segundo defeito no mesmo caminho: `replace_in_uploaded_file` troca a **primeira** ocorrência do trecho. Numa página grande, "Assinar" aparece em vários lugares, e a IA pode alterar o lugar errado sem avisar.

## What Changes

- **Localização local antes da chamada ao modelo (uma única chamada, sem rodada extra).** Para cada arquivo HTML/CSS/JS do site, a plataforma monta, sem custo de IA, duas coisas e as envia no lugar do corte de 12 000 caracteres:
  - um **mapa do texto visível** (tag, texto resumido e posição) dos elementos que carregam texto, sem o conteúdo de `<script>` e `<style>` e sem URIs `data:`;
  - **trechos do código-fonte original** em volta de cada ocorrência dos termos da instrução (textos entre aspas primeiro, depois palavras relevantes, sem diferenciar acento nem caixa), ordenados por relevância e limitados.
- **Orçamento fixo por chamada.** O contexto de arquivos tem teto total em caracteres, para o custo por instrução não crescer com o tamanho do site.
- **Edição só se o trecho for único.** `replace_in_uploaded_file` passa a recusar com uma mensagem clara quando o trecho aparece mais de uma vez no arquivo, pedindo mais contexto, em vez de trocar a primeira ocorrência. O modelo é instruído a incluir contexto suficiente para o trecho ser único.
- **Resposta honesta quando não acha.** Se nada for localizado, o agente responde com `code: "not_understood"` e orienta o usuário a citar o texto exato entre aspas, em vez de `code: "invalid"` com a explicação crua do modelo.
- Sem **BREAKING**: sites de template e o interpretador determinístico não mudam; o formato do `422` é o mesmo.

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities

- `uploaded-static-ai-editing`: o agente passa a localizar o trecho a editar em arquivos grandes e só aplica uma edição quando o trecho é inequívoco.

## Impact

- `ai-landing-engine/llm_adapter.py` (`build_inventory`, prompt do sistema) e um módulo novo de localização (mapa de texto e trechos), sem dependência nova.
- `ai-landing-engine/site_agent.py` (`replace_in_uploaded_file`, tratamento do `noop`).
- `ai-landing-engine/prompt_compression.py`: conferir que o novo contexto passa pela compressão sem perder os trechos.
- Custo: o contexto de arquivos fica limitado e, para páginas grandes, tende a ser menor ou igual ao de hoje (hoje 12 000 caracteres por arquivo, sem teto total).
- Privacidade: o que vai ao provedor continua sendo conteúdo do próprio site do dono, agora recortado; conteúdo de `<script>` embutido deixa de ser enviado.
- Testes: engine (páginas sintéticas grandes, teto, acento, scripts excluídos, trecho ambíguo), integração, e uma verificação manual em produção no site de teste.
