## 1. Base compartilhada

- [ ] 1.1 `base.css` do motor: variáveis, tipografia fluida, imagens/vídeos contidos, grade utilitária, alvos de toque de 44 px, `prefers-reduced-motion`, áreas seguras
- [ ] 1.2 Render grava `base.css` e o carrega antes do `style.css` do template, em todas as páginas; `viewport` garantido
- [ ] 1.3 Menu em `<details>` no `page()` (recolhido em telas estreitas, horizontal em largas), sem JavaScript

## 2. Templates

- [ ] 2.1 `landing-page`: cabeçalho, seções e contato adaptáveis
- [ ] 2.2 `real-estate`: grade de cards 1/2/3 colunas, detalhe empilhado, imagens contidas
- [ ] 2.3 `salon`: serviços e contato adaptáveis
- [ ] 2.4 Guia curto em `ops/` ou no template de como criar um template responsivo

## 3. Elementos injetados e páginas públicas

- [ ] 3.1 Selo, aviso de cookies, WhatsApp e formulário de leads com classes da base, sem estilo em linha fixo; aviso não cobre o conteúdo
- [ ] 3.2 Páginas de segmento, guias e galeria responsivas

## 4. Painel

- [ ] 4.1 Navegação recolhível e cabeçalho que quebra linha
- [ ] 4.2 Tabelas (assinaturas, afiliados, faturas, pagamentos) em contêiner com rolagem própria
- [ ] 4.3 Grades e telas de site, editor e pré-visualização empilhadas em telas estreitas; campos e botões tocáveis
- [ ] 4.4 Páginas auxiliares (moderação, privacidade, denúncia, configurações do site)

## 5. Verificação

- [ ] 5.1 Teste de navegador por largura (320, 375, 768, 1280): sem rolagem horizontal, `viewport`, alvos de toque; cobre os três templates, página de item, segmentos e painel
- [ ] 5.2 Testes do motor: `base.css` presente, menu em `<details>`, ordem dos estilos
- [ ] 5.3 `rerender-all` e documentação em `ops/DEPLOY.md`
