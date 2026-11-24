## Why

A área de domínio próprio do painel hoje informa apenas alternativas genéricas de registros A/CNAME. Ela não mostra de forma completa os registros necessários para cada domínio, não apresenta o estado da verificação e não permite iniciar a verificação DNS diretamente pela interface.

Isso obriga o usuário a consultar a API ou adivinhar o procedimento, além de dificultar distinguir registros pendentes de domínios já ativos.

## What Changes

- Exibir em cada domínio próprio os registros DNS necessários de forma separada e copiável: TXT de verificação, A ou CNAME para apontamento do domínio, nomes exatos e valores atuais.
- Mostrar o estado da verificação de cada domínio: pendente, verificado ou falhou.
- Adicionar um botão para solicitar a verificação imediata pelo registro TXT do domínio.
- Atualizar o painel após a tentativa de verificação e apresentar resultados claros para sucesso, registro ausente, divergência, DNS indisponível e tentativa limitada.
- Preservar o suporte existente para domínios raiz, subdomínios de domínio próprio e subdomínios controlados pela plataforma.

## Capabilities

### New Capabilities
- None.

### Modified Capabilities
- `custom-domain`: the panel SHALL present complete, exact DNS instructions for every configured domain and SHALL let the owner trigger ownership verification and observe the returned status.

## Impact

- **Admin panel**: update the custom-domain section in `admin-panel/index.html` with status labels, exact TXT/A/CNAME records, copy actions and a verification button.
- **Edge Host API**: reuse `GET /api/domains` and `POST /api/domains/{domain}/verify`; no new verification protocol is required.
- **Domain verification**: preserve existing TXT lookup, rate limiting and verification states.
- **Tests**: add browser/API coverage for pending, verified, failed and DNS-unavailable states and exact rendered DNS values.
