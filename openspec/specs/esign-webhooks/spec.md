# esign-webhooks Specification

## Purpose
Tornar o recebimento de webhooks dos provedores de assinatura confiável e observável: o dono sabe o endereço a cadastrar, vê se chegaram avisos, e cada aviso vira, no máximo uma vez, a mudança de estado que dispara as automações.

## Requirements

### Requirement: Every Webhook Delivery Is Recorded
A plataforma SHALL registrar no audit cada entrega recebida em `/api/esign/webhook/<domínio>/<token>` com o resultado (`accepted`, `ignored`, `denied`, `unknown_document`, `provider_unconfirmed`, `invalid`), o provedor e o instante, sem gravar o corpo recebido, o token nem dados de pessoas. Entregas repetidas e inválidas SHALL ser contadas, não gravadas uma a uma, quando passarem de um limite por minuto, para que um ataque não encha o audit.

#### Scenario: Webhook accepted
- **WHEN** o ZapSign avisa que um documento foi assinado
- **THEN** o audit registra `accepted` com o provedor, e o estado do pedido muda uma vez

#### Scenario: Wrong token
- **WHEN** a entrega usa um token errado
- **THEN** a resposta é `401`, o audit registra `denied` e nada muda

#### Scenario: Flood of invalid deliveries
- **WHEN** chegam centenas de entregas inválidas em um minuto
- **THEN** o audit grava um resumo com a contagem e a plataforma segue respondendo

### Requirement: State Is Confirmed with the Provider
O corpo do webhook SHALL servir só como indicação de qual documento mudou. A plataforma SHALL confirmar o estado consultando o provedor antes de mudá-lo, e SHALL NOT aceitar estado, PDF ou dados vindos do corpo. Quando o provedor assina o aviso (cabeçalho ou segredo), a plataforma SHALL verificar essa assinatura antes da consulta.

#### Scenario: Forged "signed" notice
- **WHEN** alguém que conhece a URL envia "documento assinado" para um pedido ainda pendente
- **THEN** a consulta ao provedor mostra `pending` e o estado não muda

#### Scenario: Provider unreachable during a webhook
- **WHEN** a consulta de confirmação falha
- **THEN** a resposta é `502` para o provedor repetir, e a conferência periódica cobre o caso se ele não repetir

### Requirement: Idempotent and Order-Safe Handling
Entregas duplicadas, fora de ordem ou simultâneas com a conferência periódica SHALL levar ao mesmo resultado: um estado final nunca é desfeito, e a coleta do PDF e as automações rodam uma única vez por mudança. Webhooks de provedores que reenviam SHALL receber `200` quando o estado já era o esperado.

#### Scenario: Same notice twice
- **WHEN** o provedor entrega o mesmo aviso de assinatura duas vezes
- **THEN** a segunda entrega responde `200`, não repete automações e não baixa o PDF de novo

#### Scenario: Late "pending" after "signed"
- **WHEN** um aviso atrasado diz `pending` depois de o pedido ter sido assinado
- **THEN** o estado continua `signed`

### Requirement: Webhook Address Is Shown and Checked
O painel do CRM SHALL mostrar o endereço completo (com o domínio público da plataforma) a cadastrar no provedor, as instruções por provedor e o resultado da última entrega (instante e resultado). Para ZapSign, a plataforma SHALL poder cadastrar o webhook na conta do provedor pela API, aceitando só o endereço secreto do próprio site, e SHALL avisar quando houver pedidos `pending` com mais de uma hora e nenhuma entrega recebida.

#### Scenario: Owner copies the address
- **WHEN** o dono abre a configuração de assinatura
- **THEN** vê a URL completa do webhook e o passo a passo do provedor escolhido

#### Scenario: Webhook never arrived
- **WHEN** existem pedidos pendentes há mais de uma hora e nenhuma entrega foi registrada
- **THEN** o painel avisa que o webhook parece não estar cadastrado e que a conferência periódica está cobrindo

### Requirement: Provider-Specific Delivery Rules
Cada provedor SHALL ter sua leitura de webhook documentada e testada (campo do documento, assinatura, formato do corpo). Para provedores que não permitem consulta periódica, SHALL ficar claro no painel que a mudança de estado depende do webhook. Um provedor sem webhook confirmado em produção SHALL ser marcado como "webhook não verificado".

#### Scenario: Provider without polling
- **WHEN** o provedor configurado só muda de estado por webhook
- **THEN** o painel explica que sem o webhook o pedido não avança

### Requirement: Refusal and Expiry Are Handled Like Signature
Uma entrega sobre documento que não é do site, ou sem efeito, SHALL ser respondida com `200` e ignorada quando o provedor repete tudo que não for `200` (ZapSign); token errado SHALL continuar `401`. Os estados `refused` e `expired` SHALL seguir o mesmo caminho de confirmação, registro e automações do estado `signed`. Uma recusa SHALL parar os lembretes e permitir criar um novo pedido para a mesma ficha.

#### Scenario: Signer refuses
- **WHEN** o assinante recusa o documento na página do provedor
- **THEN** o pedido passa a `refused`, as automações de recusa rodam e os lembretes param
