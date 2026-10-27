# Proposal: harden-edge-security-p0

## Why

A análise `ANALISE_RISCOS_OPORTUNIDADES_MERCADO.md` aponta riscos de segurança P0 que continuam abertos depois da fundação operacional (`add-ops-foundation`): qualquer usuário pode sequestrar um domínio que não possui (S2), o hash de senha usa `rounds=5000` (S3), tokens de reset ficam em plaintext e são logados (S4), não há headers de segurança (S5), o parser HTTP é case-sensitive e tolera `\n` isolado (S7), o deploy aceita timestamp futuro dentro da janela (S8), a engine é invocada via shell (`popen`) (S10) e credenciais de admin vivem no working tree (S9). São correções pequenas e localizadas que fecham vetores de ataque reais e não podem esperar a produtivização.

## What Changes

- **Verificação de posse de domínio (S2/O5)**: binding de domínio customizado passa por verificação DNS por registro TXT (`_superserver.<domain>`) antes de o domínio ser servido; estados `pending`, `verified` e `failed`, rechecagem sob demanda e periódica, override administrativo auditado.
- **Custo de hashing de senha (S3)**: parâmetros de derivação elevados para `rounds >= 12000` (ou Argon2id quando disponível) com formato versionado e **re-hash transparente no login** para hashes legados.
- **Tokens de reset (S4)**: armazenar apenas o hash do token, expiração curta (15 min), uso único, invalidação de tokens anteriores e proibição de log em qualquer modo.
- **Headers de segurança (S5)**: HSTS (fora de dev), CSP compatível com o painel e o viewer de site, `X-Content-Type-Options`, `X-Frame-Options`/`frame-ancestors`, `Referrer-Policy` e `Permissions-Policy` em todas as respostas.
- **Parser HTTP (S7)**: nomes de header case-insensitive, aceitar CRLF e LF como terminador de linha, rejeitar linhas malformadas sem panic e normalizar valores antes do roteamento.
- **Replay de deploy (S8)**: rejeitar timestamp no futuro além de uma tolerância curta, além da janela de passado já existente.
- **Execução da engine sem shell (S10)**: substituir `popen()` por `fork`/`execve` com argv explícito e whitelist de argumentos; nenhuma entrada do usuário interpolada em linha de comando.
- **Higiene de segredos (S9)**: remover credenciais do `.env` versionado, exigir injeção por ambiente, eliminar senha default de admin no seeding e documentar rotação e runbook.
- **BREAKING (menor)**: domínios já vinculados passam a exigir verificação TXT para continuar sendo servidos (com período de carência configurável e override de admin).

## Capabilities

### New Capabilities

_(nenhuma)_

### Modified Capabilities

- `custom-domain`: binding passa a exigir verificação de posse por DNS TXT antes de o domínio ser servido, com estados, rechecagem e override administrativo.
- `user-auth`: custo mínimo de hashing, re-hash no login e armazenamento/expiração de tokens de reset apenas em forma hasheada.
- `edge-host`: headers de segurança globais, parser HTTP compatível, rejeição de timestamp futuro no deploy assinado e execução da engine sem shell.
- `user-management`: credenciais do super usuário deixam de vir de arquivo versionado e passam a ser injetadas por ambiente, sem senha default.

## Impact

- **Código**: `edge-host/src/main.cpp` (parser, headers), `routes.h` (rotas de domínio, reset, exec), `api.h`/`auth.h` (hashing), `deploy.h` (timestamp), novos headers de DNS/verificação.
- **Banco**: migrações para estado de verificação de domínio (token, status, timestamps) e para hash de reset com expiração; re-hash de senhas ocorre sob demanda, sem migração em massa.
- **UI**: painel de domínios exibe o registro TXT, status de verificação e botão "verificar agora"; estados de erro acionáveis.
- **Operação**: `.env.example` sem segredos reais; documentação de rotação; DNS do cliente precisa publicar o TXT.
- **Testes**: E2E de hijack bloqueado, verificação positiva/negativa, headers, parser (headers minúsculos/CRLF), replay futuro, reset token não logado/hashed e execução sem shell.
