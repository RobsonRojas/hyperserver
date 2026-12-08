## Why

No Desmultado o dono pediu que "Nome completo" da assinatura viesse do campo de nome do formulário. A IA respondeu que não achou o campo "Nome do sócio administrador". Ela estava certa: esse texto só existe dentro de um `<script>` (o script troca o rótulo do `#nome` conforme o atendimento), e os scripts são bloqueados para ela. O problema é de modelo de trabalho. O agente de hoje, para qualquer tipo de site, faz uma única chamada com até ~24 mil caracteres de trechos escolhidos antes, escolhe uma ferramenta e termina. Ele não lê sob demanda, não pergunta, não encadeia passos e não confere o resultado, o que um assistente em chat faz o tempo todo.

## What Changes

- **Vale para todos os tipos de site**: enviados (HTML próprio) e de modelo (dados estruturados). O que muda entre eles é só o catálogo de edições; leitura, pergunta, prévia e desfazer são comuns.
- **Ciclo curto de até N passos** (padrão 6) com teto de custo por pedido: a IA pode chamar ferramentas de leitura e só depois escolher a edição.
- **Leitura sob demanda**: `search_in_files` (texto ou expressão regular, inclusive dentro de scripts, só para ler) e `read_range` (um trecho de um arquivo). Os resultados voltam para a IA com limite de tamanho.
- **Perguntar**: a ferramenta `ask_user` devolve ao painel uma pergunta curta com opções; o dono responde e o ciclo continua.
- **Prévia antes de publicar**: as edições do ciclo vão para um staging; o painel mostra antes e depois de cada trecho; o dono confirma (Aplicar) ou descarta. Depois de aplicar há **Desfazer**.
- **Modelo mais forte opcional** (`LLM_AGENT_STRONG_MODEL`) quando o simples não resolveu, sempre dentro do orçamento mensal.
- Mantém todas as travas: catálogo fechado, bloco da plataforma intocável, validador de uploads, sem scripts de outros endereços, limites de tamanho, nenhum valor digitado ou dado de visitante enviado ao provedor.
- A quota só é consumida quando algo é aplicado.

## Capabilities

### Modified Capabilities
- `ai-site-customizer`: ciclo, ferramentas de leitura, pergunta, prévia e desfazer.
- `ai-site-customizer-ui`: pergunta, prévia (antes/depois), confirmar, descartar e desfazer no painel.

## Impact

`ai-landing-engine/llm_adapter.py` (conversa com ferramentas de leitura), `site_agent.py` (ciclo, sessão, staging, desfazer), novo módulo de sessão, `edge-host/src/routes.h` (respostas `question` e `preview`; rotas de confirmar, descartar e desfazer), `admin-panel/index.html` e CSS, `.env.example` e `LLM_SETUP.md` (variáveis novas), testes do motor, da borda e de navegador. Custo por pedido sobe de ~US$ 0,006 para US$ 0,02 a 0,10.
