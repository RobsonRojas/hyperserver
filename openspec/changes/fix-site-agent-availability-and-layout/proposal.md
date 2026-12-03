## Why

No painel de produção, o botão "Aplicar" do agente de IA falha com `POST /api/agent 422`. O 422 é uma resposta de negócio, não um defeito do edge: o agente não entendeu a instrução e a IA não pôde ajudar (`llm_unavailable`).

A causa está no servidor, não no código: a chave `ANTHROPIC_API_KEY` configurada em `/etc/superserver/edge.env` é recusada pela API da Anthropic com `401 invalid x-api-key` (testado com três ids de modelo diferentes, todos 401). O adaptador trata qualquer 4xx como "IA indisponível" e cai para o interpretador determinístico, que só entende frases simples ("mude a cor do cabeçalho para #0a7"). Em site enviado por upload, entende menos ainda. Resultado: quase toda instrução em linguagem natural dá 422.

Dois problemas de produto agravam isso:
- A mensagem do painel diz que a IA está "desligada ou sem chave", o que é falso aqui (a IA está ligada e a chave existe, mas é inválida), e ninguém no painel consegue ver o motivo real. O motivo só existe no log de uso da IA.
- A área do agente fica dentro de uma coluna lateral que o layout empurra para depois do CRM e do SEO. No topo, ao lado da visualização do site, sobra um espaço em branco, e o agente (a ação principal da tela) fica fora da primeira dobra.

## What Changes

- **Operação (sem código):** substituir a chave da Anthropic no servidor por uma válida e confirmar o id do modelo (`LLM_MODEL_PRIMARY`, hoje `claude-haiku-4.5`, com ponto) contra a API. Entra como tarefa de verificação, porque não dá para validar o modelo enquanto a chave estiver inválida.
- **Mensagem de erro honesta:** o agente passa a distinguir "IA desligada ou sem chave" de "a IA recusou as credenciais ou está fora do ar". Para o usuário, a mensagem fica fixa e sem detalhes do provedor ("A IA está indisponível no momento"). Para a administração, o motivo (status HTTP do provedor, sem a chave) fica no log estruturado e é lido por quem opera.
- **Verificação de saúde da IA:** um comando de operação (`ops/`) faz uma chamada mínima ao provedor e imprime OK ou o motivo, sem mostrar a chave, para o deploy e o operador saberem se a IA funciona.
- **Layout da tela do site:** a área do agente sobe para o topo e fica lado a lado com a visualização do site, ocupando a coluna que hoje fica em branco. As demais configurações (galeria, relatório, rastreamento, WhatsApp) continuam numa coluna lateral abaixo. Em telas estreitas, o agente aparece logo acima da visualização.
- Sem **BREAKING**: o contrato `422` com `error` e `code` não muda, só a mensagem exibida e a posição na tela.

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities

- `ai-site-customizer-ui`: o painel mostra a causa correta quando a IA está indisponível e posiciona o agente no topo, ao lado da visualização.

## Impact

- `ai-landing-engine/site_agent.py` e `ai-landing-engine/llm_adapter.py`: classificar a falha do provedor (credencial recusada, fora do ar, desligada) e propagar o código.
- `edge-host/src/routes.h` (`/api/agent`): repassar o código novo no 422.
- `admin-panel/index.html` (layout e mensagens) e CSS compilado, se surgirem classes novas.
- `ops/` (verificação de saúde da IA) e `ops/DEPLOY.md`.
- Servidor: chave e modelo em `/etc/superserver/edge.env` (ação do dono da conta, não do código).
- Testes: engine (classificação das falhas), E2E do `/api/agent`, verificação de navegador (posição do agente ao lado da visualização, mensagem exibida).
