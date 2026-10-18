# Superserver

Projeto de hospedagem multi-tenant com um Micro-Host Edge (C++) e um AI Landing Engine (Python).

## Componentes

- **edge-host**: Servidor HTTP multi-tenant otimizado para alta densidade. Implementa roteamento por SNI, entrega de arquivos estáticos e endpoints de administração.
- **ai-landing-engine**: Motor de geração de sites via IA. Fornece templates prontos (landing-page, imobiliária, salão), renderização server-side com geração de páginas estáticas (incluindo páginas por item de catálogo) e um agente de customização com interpretação real por LLM (Claude Haiku 4.5, fallback determinístico por regex). Veja [ai-landing-engine/LLM_SETUP.md](ai-landing-engine/LLM_SETUP.md) para configurar, integrar e testar a IA.

## Requisitos

- Linux
- CMake, g++ (para compilar o edge-host)
- Python 3.10+ com virtualenv
- curl (para testes)

## Instalação rápida

```bash
# Clonar
git clone https://github.com/robson/superserver.git
cd superserver
```

## Tutorial detalhado para deploy

Este guia cobre: geração de sites usando os novos templates, deploy do edge-host e testes.

### 1. Preparar AI Landing Engine

Crie e ative o ambiente virtual, instale dependências:

```bash
cd ai-landing-engine
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 2. Gerar um site a partir de um template

Você pode gerar um site a partir dos templates disponíveis: `landing-page`, `real-estate` (imobiliária) ou `salon`.

#### Listar templates

```bash
python3 site_render.py list
```

#### Gerar site (exemplo: imobiliária)

```bash
python3 site_render.py instantiate --template real-estate --domain imob.example.com --output output
```

O site será gerado em `output/imob.example.com/` com:
- `index.html` (catalogo/home)
- `imovel/<id>` (página de detalhe por item)
- `style.css`, `app.js`
- Dados embutidos inline no HTML (configurações e itens, quando existirem)

Para landing-page ou salão, use `--template landing-page --domain marca.example.com` ou `--template salon --domain salao.example.com`.

### 3. Customizar com o agente de IA

O agente permite editar código/dados via instruções naturais e re-renderiza as páginas afetadas.

```bash
python3 << 'PY'
import sys, os
sys.path.insert(0, 'ai-landing-engine')
import site_agent, site_render

# Carrega um site gerado anteriormente
site_dir = 'ai-landing-engine/output/imob.example.com'

# Mudar cor do cabeçalho
site_agent.apply_instruction(site_dir, "mude a cor do cabeçalho para #00ff00")

# Editar um item específico
site_agent.apply_instruction(site_dir, "altere o preço do imóvel ap-002 para R$ 999.000")
PY
```

Você também pode fazer edições direcionadas (free-form) preservando o restante do arquivo.

### 4. Compilar e fazer deploy do Edge Host

O script `deploy.sh` compila o edge-host, copia os arquivos e faz uma troca atômica usando symlink.

```bash
./deploy.sh
```

Por padrão, o deploy vai para `/tmp/superserver_deploy/current/`. O script compila o edge-host em Release (`cmake -DCMAKE_BUILD_TYPE=Release . && make`) e copia `ai-landing-engine/` e o binário `edge_host`.

### 5. Iniciar o Edge Host

Com o deploy feito:

```bash
/tmp/superserver_deploy/current/edge-host/edge_host
```

O servidor escuta na porta `8080`. Mantenha este processo rodando.

### 6. Testar o site servido

O edge-host serve arquivos estáticos por domínio (via header `Host`). Teste com curl:

```bash
curl -v -H "Host: imob.example.com" http://localhost:8080/index.html
curl -v -H "Host: imob.example.com" http://localhost:8080/imovel/ap-001
```

Os arquivos servidos são os gerados em `ai-landing-engine/output/<dominio>/`.

### 7. Rodar testes

Testes automatizados cobrem templates, renderização server-side, páginas por item e agente.

```bash
cd ai-landing-engine
python3 -m unittest discover -s tests -v
```

Também há scripts auxiliares na raiz para cenários de integração com múltiplos domínios (`create_test_pages.sh`, `test_integration.sh`, `test_e2e.sh`).

## Notas

- Os sites gerados são **HTML estático** com dados embutidos inline. Não há lógica server-side no edge em tempo de requisição; a renderização acontece na geração (no engine).
- Cada item de catálogo tem **URL própria** (`/imovel/<id>`).
- O agente faz **re-render seletivo**: páginas afetadas são re-renderizadas; edições free-form preservam conteúdo não relacionado.
- O customizador é **determinístico primeiro**: instruções simples são resolvidas por regex (custo zero); instruções fora do alcance do regex são interpretadas por um LLM com catálogo fechado de ferramentas (sem chave ou com `LLM_ENABLED=false`, o comportamento é 100% o determinístico). Ver [ai-landing-engine/LLM_SETUP.md](ai-landing-engine/LLM_SETUP.md).
