## 1. Inventário da assinatura

- [x] 1.1 `page_fields` (id, nome, tipo, rótulo, formulário), sem valores, sem hidden/password, fora do bloco da plataforma, até 60 campos
- [x] 1.2 `esign` no inventário: assinatura ativa, botões do dono que a abrem, existência do botão da plataforma
- [x] 1.3 Testes do motor para os dois, incluindo o Desmultado de `Desmultado.html`

## 2. Ferramenta `set_esign_prefill`

- [x] 2.1 Catálogo, esquema e regra no prompt (`llm_adapter.py`)
- [x] 2.2 Execução em `site_agent.py`: acha o botão, garante `data-esign-trigger`, grava os atributos, recusa seletor inexistente ou dentro do bloco, repetível
- [x] 2.3 `esign.js`: lista de seletores separados por vírgula
- [x] 2.4 Testes do motor e de navegador (dois formulários, só um preenchido)

## 3. Mensagem honesta

- [x] 3.1 `_apply_llm` mantém o motivo do `noop` em sites enviados; borda e painel o mostram com os exemplos
- [x] 3.2 Mensagem genérica só quando a instrução cita texto que não existe
- [x] 3.3 Testes: motivo mostrado; texto citado inexistente continua pedindo o texto exato

## 4. Verificação

- [ ] 4.1 Suíte do motor, suíte de assinatura e CI
- [ ] 4.2 Em produção, no `desmultado-teste-u2`: repetir o pedido do "Nome completo" e conferir o formulário
