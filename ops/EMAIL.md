# E-mail transacional (SMTP) — configuração e checklist de entregabilidade

O Superserver envia e-mails transacionais (recuperação de senha) através de um cliente SMTP mínimo, invocado pelo `edge-host` por meio do wrapper Python `ai-landing-engine/mailer.py`.

## Variáveis de ambiente

Configure-as em `.env` (desenvolvimento) ou no drop-in do systemd (produção). Nunca commite segredos.

| Variável | Obrigatório | Padrão | Descrição |
|---|---|---|---|
| `SMTP_HOST` | Sim (fora do dev) | — | Host SMTP (ex.: `smtp.resend.com`, `smtp.mailgun.org`, `email-smtp.us-east-1.amazonaws.com`) |
| `SMTP_PORT` | Não | `587` | Porta (587 STARTTLS, 465 SSL, 25 muitas vezes bloqueado) |
| `SMTP_USERNAME` | Depende do provedor | — | Usuário de autenticação |
| `SMTP_PASSWORD` | Depende do provedor | — | Senha/chave de API SMTP |
| `SMTP_FROM_EMAIL` | Sim (fora do dev) | — | E-mail remetente (ex.: `no-reply@seudominio.com`) |
| `SMTP_FROM_NAME` | Não | — | Nome exibido (ex.: `Superserver`) |
| `SMTP_TLS` | Não | `starttls` | `starttls` ou `none` (usar com cautela) |
| `SMTP_USE_SSL` | Não | `false` | `true` para porta 465 (SMTP sobre SSL) |

Sem `SMTP_HOST` + `SMTP_FROM_EMAIL`: `mailer.py` retorna código **10** (`not configured`). O `edge-host` passa a registrar erro observável e, em produção, responde à recuperação de senha **sem vazar o token**, mantendo o comportamento de ack uniforme (espec `transactional-email`).

## Exemplos de provedores

| Provedor | HOST | PORT | TLS | Observação |
|---|---|---|---|---|
| [Resend](https://resend.com/docs/smtp) | `smtp.resend.com` | 587 | STARTTLS | Username = `resend`, Password = API key |
| [Mailgun](https://www.mailgun.com/smtp/) | `smtp.mailgun.org` | 587 | STARTTLS | Credenciais SMTP de domínio |
| [AWS SES](https://docs.aws.amazon.com/ses/latest/dg/send-email-smtp.html) | `email-smtp.<região>.amazonaws.com` | 587/465 | STARTTLS/SSL | SMTP credentials (IAM) |
| SMTP próprio (Postfix/Exim) | `smtp.seudominio.com` | 587/25/465 | conforme | Validar restrições de IP/retransmissão |

## Entregabilidade: SPF, DKIM, DMARC

Para evitar caixa de spam, configure DNS no domínio remetente (`SMTP_FROM_EMAIL` pertence a esse domínio):

- **SPF**: autorize os IPs do provedor SMTP a enviar em nome do domínio
- **DKIM**: habilite e publique a chave DKIM (o provedor fornece os registros TXT)
- **DMARC**: defina política (ex.: `v=DMARC1; p=none; rua=mailto:dmarc@seudominio.com`) e monitore relatórios

Verifique com ferramentas como `mxtoolbox.com` após publicação.

## Modo dev

Em desenvolvimento, sem SMTP configurado, o fluxo de recuperação mantém o **ack uniforme** ao cliente e **não** registra o token em stderr (agora entregue por e-mail). Para obter o token localmente durante desenvolvimento, mantenha `EDGE_DEV_MODE=1` no `.env`: o `edge-host` responde com o token para testes E2E — **nunca use `EDGE_DEV_MODE=1` em produção**.

## Segurança

- Nunca imprima corpo ou token no stdout/stderr (garantido por `mailer.py`).
- Use credenciais por ambiente; não versione chaves.
- Em produção, prefira service drop-in do systemd com `Environment=` (não `.env` acessível por outros usuários).
- Revogue chaves SMTP comprometidas imediatamente.
- O `mailer.py` tem timeout de 10s e não faz retry agressivo; falhas retornam 12 para permitir observação sem duplicação.
