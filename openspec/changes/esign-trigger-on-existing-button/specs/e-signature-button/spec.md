## ADDED Requirements

### Requirement: Owner Button As Signature Trigger
Um elemento da página do dono marcado com `data-esign-trigger` SHALL abrir e fechar o formulário de assinatura do bloco da plataforma. Quando a página contém esse marcador, a plataforma SHALL inserir o bloco sem o seu próprio botão "Assinar documento". Sem marcador, o comportamento atual SHALL ser mantido.

#### Scenario: Owner button opens the form
- **WHEN** a página tem `<button data-esign-trigger>Assinar procuração</button>` e a assinatura está ativa
- **THEN** o bloco da plataforma não mostra o botão "Assinar documento"
- **AND** clicar no botão do dono mostra o formulário (nome, e-mail, consentimento)

#### Scenario: No marker keeps the platform button
- **WHEN** a página não tem `data-esign-trigger`
- **THEN** o bloco traz o botão "Assinar documento" como antes

#### Scenario: Marker added after the block exists
- **WHEN** o dono adiciona o marcador a uma página que já tem o bloco e a assinatura é republicada
- **THEN** o bloco é regravado sem o botão próprio, e repetir a operação não muda a página

#### Scenario: Agent adds the marker
- **WHEN** o dono pede ao agente que o botão "Assinar procuração" abra a assinatura
- **THEN** o agente adiciona `data-esign-trigger` a esse botão, sem editar o bloco da plataforma
