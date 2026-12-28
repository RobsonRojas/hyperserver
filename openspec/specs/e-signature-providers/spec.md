# e-signature-providers Specification

## Purpose
Defines how each e-signature provider receives the document of a request and which document types it accepts.
## Requirements
### Requirement: Document per Request
O pedido de assinatura SHALL poder receber o documento a assinar junto da requisição, em vez do documento fixo do site. O nome do documento no provedor SHALL ser limitado a 120 caracteres e não SHALL conter dados além do nome informado. Os dados do pedido que ficam no CRM SHALL ser os mesmos de um pedido comum (estado, provedor, identificador externo), e o PDF assinado SHALL voltar ao registro como nos pedidos atuais.

#### Scenario: Signed copy returns to the record
- **WHEN** o signatário conclui a assinatura de um documento enviado pela página
- **THEN** o PDF assinado e o relatório de evidências (quando o provedor tem) são anexados ao registro, como nos pedidos do documento fixo

### Requirement: Document Types per Provider
Cada provedor SHALL declarar quais tipos de documento recebe. O PDF SHALL ser aceito por todos os provedores que recebem PDF hoje, exceto o gov.br manual. O Word SHALL ser aceito apenas pelos provedores cuja API o recebe, e os demais SHALL responder `422` com `esign_document_type_unsupported`, sem criar nada.

#### Scenario: ZapSign with a PDF
- **WHEN** o pedido traz um PDF e o provedor é o ZapSign
- **THEN** o documento segue em `base64_pdf`

#### Scenario: Provider without Word support
- **WHEN** o pedido traz um Word e o provedor não o aceita
- **THEN** a resposta é `422` com `esign_document_type_unsupported`, e nada é enviado

#### Scenario: gov.br manual
- **WHEN** o provedor é o gov.br manual
- **THEN** a rota responde `409` com `esign_document_type_unsupported`, porque o fluxo manual baixa o documento fixo

### Requirement: Escolha do provedor por site
O sistema SHALL permitir que o dono do site selecione exatamente um provedor entre ZapSign, Clicksign, D4Sign, Autentique, DocuSign e gov.br, e SHALL recusar qualquer outro valor.

#### Scenario: Dono seleciona um provedor
- **WHEN** o dono salva o provedor "zapsign" com credenciais válidas
- **THEN** a configuração fica ativa para o site e as solicitações seguintes usam esse provedor

#### Scenario: Provedor desconhecido
- **WHEN** o pedido traz um provedor fora da lista
- **THEN** o sistema responde 422 e não altera a configuração

#### Scenario: Outro usuário
- **WHEN** quem não é o dono tenta ler ou alterar a configuração
- **THEN** o sistema responde 403

### Requirement: Credenciais protegidas
O sistema SHALL guardar as credenciais do provedor cifradas com a chave do site e SHALL NOT devolvê-las em nenhuma resposta, log ou auditoria.

#### Scenario: Leitura da configuração
- **WHEN** o dono consulta a configuração
- **THEN** a resposta informa o provedor, o ambiente e se há credencial salva, sem o valor

#### Scenario: Chave do site rotacionada
- **WHEN** a chave do site é rotacionada
- **THEN** as credenciais continuam utilizáveis

#### Scenario: Apagar o site
- **WHEN** o site é apagado
- **THEN** a configuração e as credenciais são removidas

### Requirement: Solicitação de assinatura
O sistema SHALL criar uma solicitação de assinatura vinculada a um registro do CRM a partir de um PDF e dos dados do signatário (nome e e-mail), chamar o provedor configurado e devolver o link de assinatura.

#### Scenario: Solicitação criada
- **WHEN** o dono ou um formulário do CRM pede a assinatura de um PDF para um signatário
- **THEN** o provedor recebe o documento, a solicitação fica "pendente" e o link de assinatura é devolvido

#### Scenario: Sem provedor configurado
- **WHEN** o site não tem provedor ativo
- **THEN** o sistema responde 409 com um código que indica provedor ausente

#### Scenario: Provedor indisponível
- **WHEN** a chamada ao provedor falha ou excede o tempo limite
- **THEN** a solicitação fica em "erro", a falha é registrada sem dados do documento e o chamador recebe 502

#### Scenario: Documento inválido
- **WHEN** o arquivo não é um PDF ou excede o limite de tamanho
- **THEN** o sistema responde 422 e não chama o provedor

### Requirement: Estados da solicitação
O sistema SHALL manter para cada solicitação um dos estados pendente, assinado, recusado, expirado ou erro, e SHALL permitir só transições válidas: de pendente para assinado, recusado, expirado ou erro, e nunca a partir de um estado final.

#### Scenario: Assinatura concluída
- **WHEN** o provedor informa que todos assinaram
- **THEN** o estado passa para "assinado"

#### Scenario: Evento fora de ordem
- **WHEN** chega um evento "pendente" depois de "assinado"
- **THEN** o estado continua "assinado"

### Requirement: Webhook autêntico e idempotente
O sistema SHALL receber o webhook de cada provedor em uma rota pública, SHALL verificar a autenticidade pelo mecanismo do provedor (segredo, assinatura ou consulta de volta à API) e SHALL tratar eventos repetidos sem efeito duplicado.

#### Scenario: Evento autêntico
- **WHEN** chega um webhook com verificação válida
- **THEN** o estado da solicitação é atualizado e o evento entra na auditoria

#### Scenario: Evento sem autenticidade
- **WHEN** a verificação falha
- **THEN** o sistema responde 401 e não altera nada

#### Scenario: Evento repetido
- **WHEN** o mesmo evento chega duas vezes
- **THEN** o documento assinado é baixado e guardado uma única vez

#### Scenario: Solicitação desconhecida
- **WHEN** o webhook cita um documento que o sistema não conhece
- **THEN** o sistema responde 404 sem criar registro

### Requirement: Documento assinado no CRM
Ao concluir, o sistema SHALL baixar o PDF assinado e o relatório de evidências do provedor, guardá-los como anexos cifrados do registro, com hash SHA-256, e SHALL registrar a conclusão na trilha de auditoria.

#### Scenario: Anexos guardados
- **WHEN** a solicitação passa para "assinado"
- **THEN** o registro ganha o PDF assinado e o relatório como anexos, baixáveis só pelo dono

#### Scenario: Falha no download
- **WHEN** o provedor marca como assinado mas o download falha
- **THEN** o estado fica "assinado", o sistema tenta de novo depois e o dono vê que o anexo está pendente

#### Scenario: Cota de armazenamento
- **WHEN** guardar os anexos excederia a cota do site
- **THEN** o estado é mantido, os anexos não são guardados e a auditoria registra o motivo

### Requirement: gov.br em modo manual
O sistema SHALL oferecer o gov.br como provedor sem integração por API: o botão leva ao Assinador gov.br e o PDF assinado volta por upload, que o sistema SHALL validar como PDF com assinatura digital antes de marcar "assinado".

#### Scenario: Upload de PDF assinado
- **WHEN** o signatário envia um PDF com assinatura digital
- **THEN** a solicitação passa para "assinado" e o arquivo vira anexo

#### Scenario: PDF sem assinatura
- **WHEN** o arquivo enviado não contém assinatura digital
- **THEN** o sistema responde 422 e a solicitação continua "pendente"

#### Scenario: Chave de envio
- **WHEN** o visitante pede a assinatura em um site com gov.br
- **THEN** o sistema devolve uma chave aleatória de 64 caracteres hexadecimais, guarda só o hash dela e a solicitação fica pendente; o documento só é entregue a quem tem a chave, e a chave só vale para o site que a emitiu e por 72 horas

#### Scenario: Envio simultâneo
- **WHEN** dois envios do mesmo pedido chegam ao mesmo tempo
- **THEN** o PDF assinado e a mudança de estado são gravados juntos, um único arquivo fica anexado e o outro envio recebe 409

#### Scenario: Conferência básica explícita
- **WHEN** o PDF assinado é aceito
- **THEN** o sistema registra na auditoria que a conferência foi só estrutural (`structure-only`) e se o arquivo contém o documento oferecido (`same_document`), e o painel avisa o dono de que a assinatura não foi verificada criptograficamente e indica `https://validar.iti.gov.br`

#### Scenario: Sem API nem consulta
- **WHEN** um pedido do gov.br está pendente
- **THEN** não há webhook nem consulta periódica, e o dono não cria pedidos gov.br pela rota do painel

### Requirement: Retenção e exclusão
O sistema SHALL apagar solicitações e anexos de assinatura junto com o registro do CRM (retenção, exclusão em lote e apagar o site).

#### Scenario: Registro excluído
- **WHEN** o registro do CRM é excluído
- **THEN** suas solicitações e anexos de assinatura são removidos

### Requirement: Documento do site
O sistema SHALL guardar, por site, um PDF escolhido pelo dono, cifrado com a chave do site, e SHALL usá-lo como o documento que o botão de assinatura apresenta. O sistema SHALL devolver ao dono só o nome e o tamanho.

#### Scenario: Dono envia o PDF
- **WHEN** o dono envia um PDF válido dentro do limite de tamanho
- **THEN** o documento fica guardado cifrado e o botão do site passa a estar disponível, se houver provedor

#### Scenario: Arquivo que não é PDF
- **WHEN** o dono envia um arquivo que não é PDF
- **THEN** o sistema responde 422 e mantém o documento anterior

#### Scenario: Remover o documento
- **WHEN** o dono remove o documento
- **THEN** o botão do site passa a aparecer indisponível

### Requirement: Pedido público de assinatura
O sistema SHALL aceitar o pedido de assinatura vindo do botão do site apenas com um token de uso único e curta duração, com o consentimento do visitante e com origem no próprio site, SHALL limitar a quantidade de pedidos por IP e por site em uma hora, e SHALL registrar o visitante como registro no CRM do site, com o consentimento.

#### Scenario: Pedido válido
- **WHEN** o visitante envia nome, e-mail, consentimento e um token válido
- **THEN** o sistema cria o registro no CRM, inicia a solicitação no provedor e devolve só o link de assinatura e o estado

#### Scenario: Token reutilizado ou forjado
- **WHEN** o token já foi usado, expirou ou não foi emitido pelo sistema
- **THEN** o sistema recusa o pedido e não chama o provedor

#### Scenario: Sem consentimento
- **WHEN** o visitante não aceita o uso dos dados
- **THEN** o sistema responde 422 e não guarda nada

#### Scenario: Limite por hora
- **WHEN** o site já recebeu o máximo de pedidos na última hora
- **THEN** o sistema responde 429 e registra a recusa na auditoria

#### Scenario: Falha do provedor
- **WHEN** o provedor falha
- **THEN** o visitante recebe uma mensagem genérica, sem detalhes do provedor, e o dono vê a solicitação com estado "erro"

### Requirement: Gestão no painel
O painel SHALL permitir ao dono escolher o provedor e o ambiente, informar o token da API sem nunca exibi-lo de volta, escolher as páginas do botão, enviar o documento, ver o endereço do webhook e ver as solicitações de cada registro com o estado.

#### Scenario: Salvar provedor
- **WHEN** o dono salva o provedor com o token
- **THEN** o painel mostra o endereço do webhook e não mostra o token

#### Scenario: Solicitações no registro
- **WHEN** o dono abre um registro com solicitações de assinatura
- **THEN** o painel lista cada solicitação com o estado e indica quando o documento assinado ainda está sendo baixado

### Requirement: Clicksign
O sistema SHALL integrar o Clicksign pela API v3 de envelopes: criar o envelope, o documento, o signatário e os dois requisitos (qualificação "agree"/"sign" e autenticação "embedded_signature") e ativar o envelope, devolvendo à página os dados do assinador embutido (id do signatário e endereço do ambiente) em vez de um link. O sistema SHALL NOT consultar o Clicksign periodicamente: o estado de uma solicitação pendente só muda por webhook, e o estado vem sempre da API depois do evento.

#### Scenario: Envelope montado e ativado
- **WHEN** o visitante pede a assinatura em um site com Clicksign
- **THEN** o sistema cria envelope, documento, signatário (sem e-mail de solicitação) e os dois requisitos, ativa o envelope e devolve o id do signatário e o endereço do ambiente

#### Scenario: Falha no meio da montagem
- **WHEN** uma etapa depois da criação do envelope falha
- **THEN** o envelope em rascunho é removido, a solicitação fica em "error" e o visitante não vê detalhe do provedor

#### Scenario: Envelope fechado sem arquivo assinado
- **WHEN** o webhook chega e o envelope está "closed" mas não há arquivo assinado
- **THEN** a solicitação continua pendente (um envelope também fecha no prazo, possivelmente sem assinatura)

#### Scenario: Sem consulta periódica
- **WHEN** uma solicitação do Clicksign fica pendente além do intervalo de reconciliação
- **THEN** a reconciliação não consulta o Clicksign; só os anexos devidos de solicitações já assinadas são baixados

### Requirement: D4Sign
O sistema SHALL integrar o D4Sign pela API v1: enviar o PDF ao cofre informado pelo dono, cadastrar o signatário (autenticação por e-mail, sem e-mail de solicitação) e enviar o documento para assinatura, devolvendo à página os dados da página de assinatura embutida (endereço do ambiente e id do documento). As credenciais (token, chave de criptografia opcional e UUID do cofre) SHALL ser guardadas cifradas e as credenciais, que o D4Sign recebe na URL, SHALL NOT aparecer em logs, erros ou respostas. O sistema SHALL aceitar o webhook do D4Sign em form-data (urlencoded ou multipart) ou JSON.

#### Scenario: Documento enviado e signatário cadastrado
- **WHEN** o visitante pede a assinatura em um site com D4Sign
- **THEN** o sistema envia o PDF ao cofre, cadastra o signatário, envia o documento e devolve o endereço do ambiente e o id do documento

#### Scenario: Configuração exige o cofre
- **WHEN** o dono salva o D4Sign sem o UUID do cofre, com um UUID inválido ou com credencial desconhecida
- **THEN** o sistema recusa com 422

#### Scenario: Falha depois do envio do PDF
- **WHEN** o cadastro do signatário ou o envio para assinatura falha
- **THEN** o documento enviado é cancelado, a solicitação fica em "error" e o visitante não vê detalhe do provedor

#### Scenario: Webhook em form-data
- **WHEN** o D4Sign envia o evento em form-data com o uuid do documento
- **THEN** o sistema confere o estado na API (4 = finalizado, 6 = cancelado), guarda o PDF assinado uma única vez e responde 200

#### Scenario: Credenciais na URL
- **WHEN** qualquer chamada ao D4Sign falha
- **THEN** o token e a chave de criptografia não aparecem no log do edge nem na resposta

### Requirement: Autentique
O sistema SHALL integrar o Autentique pela API GraphQL v2: enviar o PDF em uma chamada multipart (com `sandbox: true` no ambiente de teste), cadastrar o signatário por e-mail e devolver à página o link de assinatura (o do próprio retorno do documento ou o de `createLinkToSignature`). O estado SHALL ser lido das assinaturas do documento (assinado quando todas assinaram, recusado quando alguma foi rejeitada), pois a API não tem estado do documento. Uma resposta HTTP 200 com `errors` SHALL ser tratada como falha, sem repetir o texto do provedor.

#### Scenario: Documento criado e link devolvido
- **WHEN** o visitante pede a assinatura em um site com Autentique
- **THEN** o sistema envia o PDF por multipart GraphQL, obtém o link de assinatura e o devolve à página

#### Scenario: Ambiente de teste
- **WHEN** o provedor está no ambiente sandbox
- **THEN** o documento é criado com `sandbox: true`, e no ambiente de produção o argumento não é enviado

#### Scenario: Erro dentro de uma resposta 200
- **WHEN** o Autentique responde 200 com `errors`
- **THEN** a solicitação fica em "error", o visitante não vê detalhe do provedor e o token não aparece em log

#### Scenario: Sem link de assinatura
- **WHEN** o documento foi criado mas nenhum link pode ser obtido
- **THEN** o documento é removido e a solicitação fica em "error"

#### Scenario: Estado pelas assinaturas
- **WHEN** chega o evento `document.finished`, `signature.accepted` ou `signature.rejected`
- **THEN** o sistema consulta as assinaturas na API; todas assinadas resultam em "signed", qualquer rejeição em "refused" e o restante continua pendente

#### Scenario: Identificador seguro
- **WHEN** o webhook traz um identificador de documento com caracteres fora do alfabeto seguro
- **THEN** o sistema o ignora e nenhuma consulta é montada com ele

### Requirement: DocuSign
O sistema SHALL integrar a DocuSign pela API eSignature v2.1 com autenticação JWT por dono de site: o dono informa a chave de integração, o ID do usuário, a chave privada RSA (e, opcionalmente, o ID da conta), o sistema assina o JWT (RS256), troca por um token de acesso e consulta o endereço da API da conta. O token de acesso SHALL ficar apenas em memória, e a chave privada SHALL ser guardada cifrada e SHALL NOT aparecer em respostas, logs ou erros. O token de acesso SHALL ser enviado somente a um endereço https de `docusign.net` devolvido pela própria DocuSign. A assinatura SHALL ser embutida (signatário com `clientUserId`), e o link de assinatura SHALL ser gerado no momento do clique.

#### Scenario: Envelope criado e link de assinatura
- **WHEN** o visitante pede a assinatura em um site com DocuSign
- **THEN** o sistema cria o envelope com o signatário embutido e o texto-âncora `/sn1/`, pede a visão do signatário com retorno ao site e devolve esse link

#### Scenario: Token reaproveitado
- **WHEN** duas solicitações do mesmo dono acontecem dentro da validade do token
- **THEN** só uma troca de JWT é feita, e um 401 faz uma nova troca e repete a chamada uma vez

#### Scenario: Chave inválida
- **WHEN** o dono salva credenciais sem chave de integração GUID, sem ID de usuário GUID, com credencial desconhecida ou com chave que não seja RSA de 2048 bits ou mais
- **THEN** o sistema recusa com 422 e nada é guardado

#### Scenario: Endereço de API fora da DocuSign
- **WHEN** a consulta de conta devolve um endereço que não seja https em docusign.net
- **THEN** nenhuma chamada de API é feita a ele e a solicitação fica em "error"

#### Scenario: Consentimento ausente
- **WHEN** a DocuSign recusa o JWT por falta de consentimento do usuário
- **THEN** a solicitação fica em "error" e o visitante não vê detalhe

#### Scenario: Envelope concluído
- **WHEN** o estado do envelope é "completed"
- **THEN** o PDF combinado e o Certificado de Conclusão ficam anexados ao registro uma única vez, e "declined" vira "refused" e "voided" vira "expired"

#### Scenario: Falha depois do envelope
- **WHEN** a visão do signatário falha depois de o envelope ser criado
- **THEN** o envelope é anulado e a solicitação fica em "error"

