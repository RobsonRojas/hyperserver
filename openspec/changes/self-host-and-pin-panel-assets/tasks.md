## 1. Assets

- [x] 1.1 Vue 3.5.13 fixo e servido pela própria plataforma (`admin-panel/vendor/`)
- [x] 1.2 CSS do Tailwind 3.4.17 gerado só com as classes usadas, nomeado pelo hash do conteúdo
- [ ] 1.3 Cabeçalho de cache longo e imutável para arquivos com hash (hoje saem com o cache padrão de 1 hora)

## 2. CSP

- [ ] 2.1 Pré-compilar os templates do painel (hoje o Vue compila no navegador)
- [ ] 2.2 Retirar `unsafe-eval` da política do painel (depende de 2.1)
- [x] 2.3 Retirar os hosts de CDN da política do painel

## 3. Pipeline and tests

- [x] 3.1 `admin-panel/build/build.sh` e `--check` no CI (os resultados são versionados, então deploy e Docker não precisam de node)
- [x] 3.2 A suíte de navegador roda contra o painel com os ativos locais
- [x] 3.3 Teste de que a política do painel não tem host de terceiros (o teste de `unsafe-eval` fica para 2.2)
