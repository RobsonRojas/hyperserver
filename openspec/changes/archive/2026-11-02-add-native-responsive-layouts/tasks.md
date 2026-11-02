## 1. Base compartilhada

- [x] 1.1 `base.css` do motor: variáveis, tipografia fluida, imagens/vídeos contidos, grade utilitária, alvos de toque de 44 px, `prefers-reduced-motion`, áreas seguras
- [x] 1.2 Render grava `base.css` e o carrega antes do `style.css` do template, em todas as páginas; `viewport` garantido
- [x] 1.3 Menu recolhível no `page()` sem JavaScript: caixa de seleção com rótulo em vez de `<details>`, porque o `<details>` não pode ficar aberto como lista horizontal só com CSS em telas largas

## 2. Templates

- [x] 2.1 `landing-page`: cabeçalho, seções e contato adaptáveis
- [x] 2.2 `real-estate`: grade de cards 1/2/3 colunas, detalhe empilhado, imagens contidas
- [x] 2.3 `salon`: serviços e contato adaptáveis
- [x] 2.4 Guia de como criar um template responsivo em `ops/DEPLOY.md`

## 3. Elementos injetados e páginas públicas

- [x] 3.1 Selo, aviso de cookies, WhatsApp e formulário de leads com classes da base, sem estilo em linha fixo; aviso não cobre o conteúdo
- [x] 3.2 Páginas de segmento, guias e galeria responsivas

## 4. Painel

- [x] 4.1 Navegação recolhível e cabeçalho que quebra linha
- [x] 4.2 Tabelas (assinaturas, afiliados, faturas, pagamentos) em contêiner com rolagem própria (não viraram cartões)
- [x] 4.3 Grades e telas de site, editor e pré-visualização empilhadas em telas estreitas; campos e botões tocáveis
- [x] 4.4 Páginas auxiliares (moderação, privacidade, denúncia, configurações do site): já passam no teste de largura, sem alteração

## 5. Verificação

- [x] 5.1 Teste de navegador por largura (320, 375, 768, 1280): sem rolagem horizontal, `viewport`, alvos de toque; cobre os três templates, página de item, segmentos e painel
- [x] 5.2 Testes do motor: `base.css` presente, menu em `<details>`, ordem dos estilos
- [x] 5.3 `rerender-all` e documentação em `ops/DEPLOY.md`

## Observações da implementação

- O painel garante alvos de 44px até 1023px de largura; em telas maiores mantém o tamanho compacto.
- O aviso de cookies reserva espaço no fim da página enquanto está visível, para não cobrir o conteúdo.
- Os templates ganharam só a correção das grades (`minmax(min(100%, …))`); o restante vem de `base.css`.
- Corrigido de passagem: `badge-set` re-renderizava sites que nunca tiveram selo (valor igual ao padrão).
