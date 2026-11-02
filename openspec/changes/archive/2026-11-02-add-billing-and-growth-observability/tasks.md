## 1. Metrics

- [x] 1.1 Contadores de webhook, chamadas à Stripe, relatórios e fila de re-render
- [x] 1.2 Medidores de idade do evento pendente e carimbos da última reconciliação e da última passada de relatórios

## 2. Checks and docs

- [x] 2.1 `verify` avisa quando a reconciliação ou os relatórios estão atrasados e quando há evento parado (`ops/verify_payments.py`)
- [x] 2.2 Regras de alerta em `ops/DEPLOY.md`

## 3. Tests

- [x] 3.1 Rótulos limitados a classes de resultado, sem identificadores (substitui a extensão do teste C++ de cardinalidade, que cobre só a tabela de hosts)
- [x] 3.2 Os contadores se movem nos testes de Stripe e de relatórios
