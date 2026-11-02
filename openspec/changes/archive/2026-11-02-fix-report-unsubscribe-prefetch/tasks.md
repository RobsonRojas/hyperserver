## 1. Edge

- [x] 1.1 Página de confirmação no `GET`, cancelamento no `POST` e ação de voltar a receber
- [x] 1.2 Aceitar o `POST` de um clique do cliente de e-mail com o token assinado

## 2. Mailer

- [x] 2.1 Cabeçalhos opcionais em `mailer.py` (somente `List-Unsubscribe` e `List-Unsubscribe-Post`)
- [x] 2.2 Relatórios enviam `List-Unsubscribe`

## 3. Tests

- [x] 3.1 `GET` não muda nada
- [x] 3.2 `POST` cancela e "voltar a receber" restaura
- [x] 3.3 Cabeçalhos de um clique e token inválido
