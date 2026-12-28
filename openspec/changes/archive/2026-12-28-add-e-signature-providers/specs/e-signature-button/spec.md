## Purpose

Dá a todos os sites um botão de assinatura com a mesma aparência e o mesmo comportamento, qualquer que seja o provedor escolhido pelo dono.

## ADDED Requirements

### Requirement: Botão padronizado
O sistema SHALL renderizar um botão "Assinar documento" idêntico para todos os provedores, com rótulo, acessibilidade e estilo do tema do site, sem expor o nome do provedor no HTML estático.

#### Scenario: Qualquer provedor
- **WHEN** o site usa ZapSign, e depois o dono troca para Clicksign
- **THEN** o HTML do botão não muda

#### Scenario: Acessibilidade
- **WHEN** o botão é renderizado
- **THEN** ele é um elemento focável com rótulo textual e funciona por teclado

### Requirement: Abrir o assinador
Ao ser acionado, o botão SHALL pedir uma solicitação de assinatura ao sistema e abrir o assinador do provedor com o link devolvido, mostrando estado de carregamento e mensagem de erro.

#### Scenario: Sucesso
- **WHEN** o visitante clica no botão e a solicitação é criada
- **THEN** o assinador do provedor abre na mesma janela ou em nova janela

#### Scenario: Provedor sem link direto
- **WHEN** o provedor não devolve um link de assinatura e oferece um assinador embutido (Clicksign)
- **THEN** o botão carrega o script do assinador a partir de um endereço fixo no código da página, mostra o assinador dentro da própria página e nunca carrega script indicado pela resposta do servidor

#### Scenario: Página de assinatura embutida
- **WHEN** o provedor oferece a página de assinatura para ser exibida em um quadro (D4Sign)
- **THEN** o botão monta o quadro a partir de um host fixo no código, do id do documento validado e do nome e e-mail que o visitante digitou, aceita mensagens só da origem do quadro e mostra a conclusão, sem tratar a mensagem como prova de assinatura

#### Scenario: Falha
- **WHEN** a solicitação falha
- **THEN** o botão mostra uma mensagem clara e permite tentar de novo, sem expor detalhes internos

#### Scenario: Duplo clique
- **WHEN** o visitante clica duas vezes
- **THEN** só uma solicitação é criada

### Requirement: Botão indisponível sem provedor
O sistema SHALL mostrar o botão como indisponível, sem acionar nada, quando o site não tem provedor ativo.

#### Scenario: Site sem provedor
- **WHEN** a página é publicada sem provedor configurado
- **THEN** o botão aparece desabilitado com uma explicação

### Requirement: Inserção em páginas
O sistema SHALL permitir inserir o botão em qualquer página do site e no template `triagem`, informando o documento a assinar.

#### Scenario: Página com o botão
- **WHEN** o dono inclui o botão em uma página
- **THEN** a página publicada contém o botão e nenhum segredo do provedor

#### Scenario: Sem JavaScript
- **WHEN** o navegador não executa JavaScript
- **THEN** a página mostra um aviso de que a assinatura exige JavaScript
