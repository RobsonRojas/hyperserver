# Tutorial de Teste Manual: Micro-Host & AI Landing Engine

Este guia fornece o passo a passo para testar manualmente todo o ciclo de vida do MVP: desde a inicialização do Edge Host (C++) até a geração estática da landing page via Python (AI Engine) e o serviço final provido pelo servidor host.

## 1. Preparação do Edge Host (C++)

O **Edge Host** é responsável por aguardar requisições de deploy na API e por servir os arquivos de forma otimizada utilizando roteamento $O(1)$ e "zero-copy".

### Passos:
1. Abra um terminal e navegue para o diretório raiz do projeto.
2. Compile o Edge Host:
   ```bash
   cd edge-host
   cmake .
   make
   ```
3. Antes de inicializar o servidor, garanta que os diretórios necessários existam e possuam os assets para teste (nosso host possui mock para servir as rotas configuradas):
   ```bash
   mkdir -p /var/www/example.com
   mkdir -p /var/www/ai-landing.com
   
   # Opcional: Para evitar Erro 404 localmente antes do deploy, você pode criar os arquivos vazios
   touch /var/www/example.com/index.html.br
   touch /var/www/ai-landing.com/index.html.br
   ```
   *(Nota: O uso de `/var/www` pode exigir privilégios `sudo` em algumas máquinas. Caso queira rodar puramente sem root, altere os paths da `domain_routing_table` no `main.cpp` para uma pasta `/tmp/www/` e recompile).*
4. Execute o servidor Master/Worker. Ele vai atrelar ao porto `8080`:
   ```bash
   ./edge_host
   ```
   *Deixe essa janela do terminal aberta.*

---

## 2. Configuração do AI Landing Engine (Python)

O **AI Landing Engine** simula as chamadas de Large Language Models, montando os arquivos `HTML` (Assembly) de forma semântica segundo um Schema restrito e então dispara a geração do deploy via webhook assinado em HMAC.

### Passos:
1. Em um **novo terminal**, acesse a pasta do Engine:
   ```bash
   cd ai-landing-engine
   ```
2. Configure um ambiente virtual para que as dependências (`jsonschema` etc.) sejam isoladas:
   ```bash
   python3 -m venv venv
   source venv/bin/activate
   ```
3. Instale os requerimentos listados no arquivo do scaffold:
   ```bash
   pip install -r requirements.txt
   ```

---

## 3. Disparando a Geração de Landing Page & Deploy

Agora, executaremos o pipeline que injeta os valores no schema, converte em HTML e realiza a assinatura HMAC.

1. Com o ambiente virtual ativado, rode o arquivo principal:
   ```bash
   python main.py
   ```
2. **O que observar:**
   - O console vai exibir que o site foi formatado corretamente em HTML respeitando o `seo` e o `branding`.
   - Você verá a mensagem "Deploying to host with signature: [HMAC-HASH]".
   *(O script atualmente imprime a intenção de envio com as `headers` preparadas).*

---

## 4. Testando as Requisições do Usuário Final

Como o servidor HTTP C++ já está rodando na porta `8080` (Terminal 1), você pode testar o seu comportamento final "zero-copy".

1. Em um terminal, simule o request normal ao site passando o header apropriado para requisitar arquivos `.br` se suportado:
   ```bash
   curl -v http://localhost:8080
   ```
2. **O que observar:**
   - O master repassará a conexão e o worker te responderá com cabeçalhos HTTP formatados manualmente contendo o payload e encerramento.
   - Em caso de rotas ativadas via SNI o sistema responderá com os metadados gerados (atualmente estubados com `Hello world` ou roteados para o `/index.html.br`).

## Resumo da Arquitetura Mockada

Durante os testes deste MVP em sua máquina local, certas operações avançadas (como desafios reais `ACME HTTP-01` e chamadas ao modelo LLM) estão **estubadas (mock)** para simplificar a prova de conceito dos fluxos de arquitetura que garantem resiliência (Master-worker, `sigaltstack`) e o pipeline atômico entre os dois sistemas (`JSON` e `HMAC`).
