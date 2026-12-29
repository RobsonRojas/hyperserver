# ai-esign-page-wiring Specification

## Purpose
Permitir que o agente de edição monte, em uma página do dono, o fluxo "preencher, gerar o documento, anexar arquivos e assinar" usando só declarações verificáveis, sem escrever código de montagem de Word nem de envio.
## Requirements
### Requirement: Inventário dos modelos e das ligações
O inventário que o agente recebe SHALL listar os modelos de documento do site (id, nome e marcadores), os campos da página, os campos de arquivo e as ligações já feitas (campo→marcador, arquivo→anexo, botão de envio).

#### Scenario: O agente vê o que existe
- **WHEN** o site tem o modelo "procuracao" com os marcadores NOME, CPF e RUA e a página tem os campos `#nome`, `#cpf` e `#rua`
- **THEN** o inventário mostra o modelo com seus três marcadores e os três campos da página, sem os valores digitados

#### Scenario: Sem modelo
- **WHEN** o site não tem nenhum modelo
- **THEN** o inventário diz que não há modelo e a ligação de marcadores é recusada com esse motivo

### Requirement: Ligar campos da página aos marcadores do modelo
O agente SHALL poder ligar um campo da página a um marcador do modelo, com transformação opcional de caixa alta, e ligar um valor fixo a um marcador. A ligação SHALL ser gravada como atributos na página do dono e SHALL ser executada pelo script da plataforma, não por código escrito pelo agente.

#### Scenario: Ligação válida
- **WHEN** o agente liga `#nome` ao marcador NOME em caixa alta
- **THEN** a página recebe a declaração da ligação
- **AND** ao enviar, o Word gerado traz o NOME em caixa alta, com `&`, `<` e `>` escapados

#### Scenario: Seletor inexistente
- **WHEN** o agente liga um seletor que não existe na página
- **THEN** a ferramenta recusa, informa o seletor e os campos que existem, e nada é gravado

#### Scenario: Marcador inexistente
- **WHEN** o agente liga um campo a um marcador que o modelo não tem
- **THEN** a ferramenta recusa e lista os marcadores do modelo

### Requirement: Ligar campos de arquivo aos anexos do CRM
O agente SHALL poder declarar que um campo de arquivo da página é um anexo do pedido, com um nome (por exemplo `cnh`, `crlv`) e a condição de aparecer só em um modo da página. O envio SHALL respeitar os limites e os tipos aceitos da plataforma.

#### Scenario: Anexo declarado
- **WHEN** o agente declara `#f1` como o anexo `cnh`
- **THEN** o arquivo escolhido nesse campo vai junto com o pedido e aparece no cartão do CRM com esse nome

#### Scenario: Arquivo acima do limite
- **WHEN** o visitante escolhe um arquivo acima do limite
- **THEN** a página mostra a mensagem de arquivo grande antes de enviar, sem chamar a plataforma

### Requirement: Botão de envio do documento
O agente SHALL poder marcar um botão do dono como o que gera o documento e abre a assinatura, indicando o modelo. A plataforma SHALL usar o endereço do próprio site e NUNCA aceitar um endereço informado pelo agente.

#### Scenario: Botão marcado
- **WHEN** o agente marca `#assinar` com o modelo "procuracao"
- **THEN** o clique valida os campos obrigatórios, gera o documento, envia e leva o visitante à assinatura

#### Scenario: Endereço inventado
- **WHEN** o agente tenta informar um endereço de envio
- **THEN** a ferramenta recusa, porque o destino é sempre o do site

### Requirement: Verificação antes de responder
Depois de qualquer edição de assinatura, a plataforma SHALL conferir que todo marcador do modelo tem campo ou valor fixo, todo seletor ligado existe, todo anexo tem campo e há exatamente um botão de envio. Se algo falhar, o agente SHALL receber a lista do que falta e tentar corrigir; se não corrigir, a edição SHALL ser recusada sem gravar nada e a mensagem ao dono SHALL listar o que falta.

#### Scenario: Marcador sem campo
- **WHEN** o modelo tem o marcador RENAVAM e nenhum campo ou valor fixo foi ligado a ele
- **THEN** a verificação falha e informa "RENAVAM sem campo"

#### Scenario: Tudo ligado
- **WHEN** todos os marcadores, anexos e o botão estão ligados a elementos existentes
- **THEN** a edição é gravada e a resposta ao dono resume o que foi ligado

### Requirement: Marcador de chaves duplas fora do código do dono
Nenhum arquivo escrito pela IA no site SHALL conter marcadores de modelo em chaves duplas, que o validador de envio recusa; a construção do marcador SHALL ficar no script da plataforma.

#### Scenario: Página com marcador em texto
- **WHEN** a edição colaria um marcador em chaves duplas no código do dono
- **THEN** a ferramenta recusa e orienta a usar a ligação por atributo

### Requirement: O painel mostra o que a página liga
O painel MUST mostrar, na aba Assinatura e só para leitura, o que cada página do site declara sobre o documento (campos ligados, textos fixos, anexos, leitura de documentos, botão de envio e modelo) e o que ainda falta, calculado pela mesma verificação que a IA usa; o consumo da leitura de documentos MUST aparecer ao lado do seu interruptor.

#### Scenario: Página com ligação incompleta
- **WHEN** a página declara um botão de envio para um modelo que não existe
- **THEN** o painel lista a página com a contagem de campos e o botão, e a lista do que falta em vermelho

#### Scenario: Site sem ligação
- **WHEN** nenhuma página declara ligação
- **THEN** o painel diz que nenhuma página declara ligação com um modelo

