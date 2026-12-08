## 1. Provedores no motor

- [x] 1.1 `llm_adapter`: chave por provedor, apelido `gemini`, modelo padrão por provedor, deduplicação e nomes desconhecidos ignorados
- [x] 1.2 Preços por modelo e padrão por provedor; `estimate_cost` considera o provedor
- [x] 1.3 Testes: combinações de variáveis (só Google, só Anthropic, as duas em ordens diferentes, nome desconhecido, modelo de outro provedor)

## 2. Ciclo com o Gemini

- [x] 2.1 Histórico neutro da sessão e conversão por provedor
- [x] 2.2 Conversa Google (`functionCall` e `functionResponse`) e escolha do provedor do ciclo
- [x] 2.3 Testes do ciclo com um Gemini simulado: ler, perguntar, prévia, aplicar, e falha do provedor com motivo fixo

## 3. Operação

- [x] 3.1 `ops/check-llm.sh` para os dois provedores, chave fora da linha de comando e da URL
- [x] 3.2 Testes do script (Anthropic, Google, chave recusada, sem chave)
- [x] 3.3 `.env.example`, `LLM_SETUP.md` e `ops/DEPLOY.md`: como trocar para o Gemini e o que muda no custo

## 4. Verificação

- [x] 4.1 Suíte do motor (452), do script (15), da API e do ciclo de ponta a ponta; CI a confirmar
- [ ] 4.2 Em produção, com a chave do Google do dono: trocar o `.env`, rodar `check-llm.sh` e fazer um pedido no site de teste
