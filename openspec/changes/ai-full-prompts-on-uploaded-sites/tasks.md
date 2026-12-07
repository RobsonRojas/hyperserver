## 1. Pré-preenchimento da assinatura

- [x] 1.1 `esign.js`: `data-esign-name-from` / `data-esign-email-from` no gatilho, sem sobrescrever o que o visitante digitou, seletor inválido sem erro
- [x] 1.2 Regra no prompt: para "preencher com os dados do formulário X", acrescentar os atributos ao botão marcado (descobrir os ids em `excerpts`)
- [x] 1.3 Testes de navegador: nome copiado, não sobrescreve, seletor inválido, sem atributos

## 2. Ferramenta `insert_in_file`

- [x] 2.1 Catálogo e esquema (`file`, `anchor`, `position`, `content`) em `llm_adapter.py` e regra no prompt
- [x] 2.2 `site_agent`: aplicar com âncora única, fora do bloco da plataforma, limite `LLM_INSERT_MAX_CHARS`, validação e publicação atômica
- [x] 2.3 Resposta com resumo e trecho inserido (truncado); painel mostra (o bloco do painel só foi escrito, sem teste de navegador)
- [x] 2.4 Testes do motor: inserir antes/depois, âncora ausente/duplicada, validador recusa, limite, bloco da plataforma

## 3. Verificação

- [x] 3.1 Suíte do motor (376, ok), suíte de assinatura e CI (o job postgres falhou uma vez em test_87, reconciliação do DocuSign, alheio a esta mudança, e passou ao rodar de novo)
- [ ] 3.2 Em produção, com o dono, no `desmultado-teste-u2`: pedir o preenchimento de "Nome completo" a partir do formulário "Atendimento Empresa"/"Atendimento Pessoa Física" e conferir
