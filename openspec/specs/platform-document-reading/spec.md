# platform-document-reading Specification

## Purpose
Ler documentos pessoais brasileiros (CNH, CRLV, cartão CNPJ e QSA) no servidor da plataforma para preencher formulários de qualquer site, sem depender de recursos do navegador de terceiros.
## Requirements
### Requirement: Rota pública de leitura por tipo de documento
O site com assinatura ativa SHALL oferecer uma rota que recebe uma imagem ou PDF e um tipo (`cnh`, `crlv`, `cnpj`, `qsa`) e devolve apenas os campos lidos desse tipo, com os valores vazios para o que estiver ilegível. A rota SHALL seguir a mesma regra de origem do site das demais rotas públicas.

#### Scenario: CNH legível
- **WHEN** o visitante envia a foto de uma CNH com o tipo `cnh`
- **THEN** a resposta traz nome, CPF, nascimento, número de registro, categoria e validade
- **AND** o que não foi lido vem como texto vazio, nunca inventado

#### Scenario: Tipo desconhecido
- **WHEN** o tipo não é um dos quatro
- **THEN** a rota responde 422 com código estável

#### Scenario: Origem diferente do site
- **WHEN** a chamada vem de uma origem que não é a do site
- **THEN** a rota responde 404

### Requirement: Limites, custo e orçamento
A leitura SHALL respeitar o orçamento mensal de IA, um limite por visitante e por site, o tamanho máximo do arquivo e os tipos aceitos (JPG, PNG, PDF; Word só para texto). Quando a IA estiver desligada, sem chave ou sem orçamento, a rota SHALL responder 503 com código estável e a página SHALL mostrar que o preenchimento é manual.

#### Scenario: IA desligada
- **WHEN** a IA está desligada na plataforma
- **THEN** a rota responde 503 e o formulário continua funcionando com digitação

#### Scenario: Limite do visitante
- **WHEN** o mesmo visitante passa do limite de leituras por hora
- **THEN** a rota responde 429 e não chama o provedor

### Requirement: Privacidade dos documentos lidos
A plataforma SHALL NOT gravar a imagem lida, nem os valores extraídos, nem partes deles em log ou audit. O registro SHALL conter apenas o site, o tipo, o resultado e o custo. O visitante SHALL ser informado, na própria página, de que a imagem é enviada a um provedor de IA, e a leitura SHALL exigir o aceite dessa informação.

#### Scenario: Registro sem dados pessoais
- **WHEN** uma leitura é feita
- **THEN** o audit mostra site, tipo, resultado e custo, sem nenhum valor lido

#### Scenario: Sem aceite
- **WHEN** a chamada chega sem o aceite do visitante
- **THEN** a rota responde 422 e não chama o provedor

### Requirement: Preenchimento declarativo da página
Um campo de arquivo marcado com o tipo de leitura SHALL preencher os campos ligados a ele, sem sobrescrever o que o visitante já digitou, e SHALL permitir revisar antes de enviar.

#### Scenario: Campos vazios são preenchidos
- **WHEN** a CNH é lida e os campos nome e CPF estão vazios
- **THEN** os dois são preenchidos e destacados para revisão

#### Scenario: Valor digitado é mantido
- **WHEN** o visitante já digitou o nome
- **THEN** a leitura não o substitui

