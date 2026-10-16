## Why

Hoje a geração de sites só entrega uma única página estática, com o conteúdo montado no navegador, sem estrutura de navegação, catálogo ou forma fácil de o usuário customizar o resultado. O usuário precisa de templates prontos e reconhecíveis (landing page, site de imobiliária, site de salão), de páginas renderizadas no servidor (com URLs próprias e conteúdo indexável, inclusive para cada item de catálogo) e de um agente de IA capaz de aplicar customizações diretamente no código e nos dados do site. Sem isso, as páginas de detalhe dependem de JavaScript no navegador, não têm URL própria e cada ajuste depende de regenerar o site inteiro do zero.

## What Changes

- Adicionar um conjunto de **templates básicos** prontos para uso: `landing-page`, `real-estate` (imobiliária) e `salon` (salão), cada um com cabeçalho, menu e conteúdo estruturado.
- Adicionar um template de **catálogo com páginas de detalhe**: o site de imobiliária exibe cabeçalho, menu e um catálogo de imóveis; cada item do catálogo abre uma página de detalhes própria.
- Introduzir **renderização server-side na geração**: o motor renderiza no servidor o HTML de todas as páginas (home, catálogo e uma página por item de catálogo), publicando HTML estático. Cada item recebe uma URL própria. O edge host permanece somente estático.
- Embutir as **configurações do site e os itens de catálogo diretamente no código gerado do site** (HTML/JS inline), quando existirem, servindo de fonte para a renderização server-side.
- Adicionar um **agente de IA de customização** que recebe comandos em linguagem natural e aplica as alterações diretamente no código e nos dados embutidos do site, re-renderizando as páginas afetadas (mudar textos, cor do cabeçalho, dados de um imóvel específico, etc.).
- Permitir que o agente de IA customize livremente o site, além dos campos estruturados do modelo de dados.

## Capabilities

### New Capabilities

- `site-templates`: Catálogo de templates básicos (`landing-page`, `real-estate`, `salon`) e a estrutura de páginas/componentes de cada um, incluindo catálogo e páginas de detalhe.
- `site-data-model`: Configurações do site e itens de catálogo embutidos diretamente no código gerado do site, servindo de fonte para a renderização e editáveis de forma estruturada.
- `site-rendering`: Renderização server-side das páginas na geração do site, produzindo HTML estático (home, catálogo e uma página por item) com URLs próprias.
- `ai-site-customizer`: Agente de IA que interpreta comandos em linguagem natural e aplica customizações diretamente no código e nos dados embutidos do site.

### Modified Capabilities

<!-- Nenhuma capacidade existente tem seus requisitos alterados: openspec/specs/ está vazio. -->

## Impact

- **ai-landing-engine**: passa a ter um diretório de templates, um renderizador server-side de páginas e um fluxo de scaffold de site a partir de um template, reaproveitando a compilação/entrega estática já existente.
- **Estrutura do site gerado**: cada site passa a ter um `index.html`, uma página de catálogo (quando houver) e uma página HTML estática por item, além de CSS/JS, com as configurações e itens embutidos no código.
- **Edge host**: inalterado; continua servindo apenas arquivos estáticos, agora com URLs por item.
- **Customização**: agente de IA que lê e escreve o código/dados embutidos do site e dispara a re-renderização das páginas afetadas, substituindo a necessidade de regenerar tudo manualmente.
- **Compatibilidade**: sites gerados anteriormente continuam válidos.
