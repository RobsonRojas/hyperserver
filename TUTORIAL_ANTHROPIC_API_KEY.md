# Tutorial — Obter e Configurar a API Key da Anthropic

Passo a passo para criar a conta na Anthropic, gerar a chave de API do **Claude Haiku 4.5** e configurá-la no Superserver para ativar a interpretação por IA do customizador de sites.

> Contexto: sem a chave, o customizador funciona 100% no modo determinístico (regex) — nada quebra. A chave é opcional, mas é ela que habilita a customização por linguagem livre. Detalhes da integração: [`ai-landing-engine/LLM_SETUP.md`](ai-landing-engine/LLM_SETUP.md).

---

## 1. Criar a conta (1x)

1. Acesse **<https://console.anthropic.com>**.
2. Clique em **Sign Up** e cadastre com e-mail corporativo (ou Google/GitHub, conforme a opção disponível).
3. Confirme o e-mail pelo link de verificação.
4. Complete o cadastro (nome, país). Para uso de empresa, prefira conta organizacional (permite faturamento corporativo e DPA).

## 2. Ativar billing / créditos (1x)

A API da Anthropic é **pré-paga por créditos** — sem saldo, as chamadas retornam erro `400 insufficient_credit`.

1. No console, vá em **Billing** (ou **Plans → Credits**).
2. Adicione um método de crédito/cartão e compre créditos iniciais.
   - Para testar o customizador, **US$ 5–10 são mais que suficientes**: o custo estimado do Haiku 4.5 é ~US$ 0,001 por customização (ver tabela em [`ESPECIFICACAO_LLM_CUSTOMIZADOR.md`](ESPECIFICACAO_LLM_CUSTOMIZADOR.md) §3.3).
3. Opcional: configure **auto top-up** para o serviço não parar por falta de saldo — o budget guard local (`LLM_MONTHLY_BUDGET_USD`) continua valendo no seu lado.

## 3. Gerar a API key (1x)

1. No console, vá em **API Keys** (menu lateral).
2. Clique em **Create Key**, dê um nome descritivo (ex.: `superserver-prod`).
3. **Copie a chave imediatamente** — formato `sk-ant-api03-...`. Ela é exibida **uma única vez**; se perder, gere outra (a antiga pode ser revogada).
4. Recomendado: crie chaves separadas por ambiente (`superserver-staging`, `superserver-prod`) para revogar uma sem afetar a outra.

## 4. Configurar no sistema

### 4.1 No `.env` (rápido, para desenvolvimento)

Na raiz do repositório, edite o `.env` (baseado no [.env.example](.env.example)):

```bash
LLM_ENABLED=true
ANTHROPIC_API_KEY=sk-ant-api03-coloque-sua-chave-aqui
LLM_MODEL_PRIMARY=claude-haiku-4.5
```

O edge host carrega o `.env` na inicialização e repassa o ambiente ao engine — **reinicie o `edge_host`** após editar.

### 4.2 No systemd (produção)

Em produção, a chave não deve viver em arquivo de deploy versionado. Opção recomendada — unit drop-in:

```bash
sudo mkdir -p /etc/systemd/system/edge_host.service.d
sudo editor /etc/systemd/system/edge_host.service.d/llm.conf
```

```ini
[Service]
Environment=LLM_ENABLED=true
Environment=ANTHROPIC_API_KEY=sk-ant-api03-coloque-sua-chave-aqui
Environment=LLM_MONTHLY_BUDGET_USD=20
Environment=LLM_LOG_PROMPTS=false
```

```bash
sudo systemctl daemon-reload
sudo systemctl restart edge_host
```

### 4.3 Regras de segurança da chave

- **Nunca commite** a chave (`.env` está no `.gitignore` — mantenha assim).
- **Nunca exponha** em logs, prompts ou respostas de API. O adaptador já garante isso; não desligue `LLM_LOG_PROMPTS=false` em produção.
- Restrinja a chave no console se houver opção (escopo/permissões) e **revogue** a qualquer sinal de vazamento (botão Revoke em API Keys — a revogação é imediata).
- Circule a chave periodicamente (gere nova, atualiza o ambiente, revoga a antiga).

## 5. Verificar que funcionou

### 5.1 Teste mínimo (CLI)

```bash
cd ai-landing-engine
python3 site_render.py instantiate --template real-estate --domain chave.local --output output

# Instrução fora do alcance do regex => deve resolver via LLM:
python3 site_agent.py apply --site-dir output/chave.local \
    --instruction "adicione uma entrada Blog no menu com link /blog"

grep -o 'Blog' output/chave.local/index.html   # deve aparecer no menu
```

Saída esperada: `{"ok": true, "files": [...], "summary": "entrada 'Blog' adicionada ao menu (interpretado por IA)"}`.

### 5.2 Auditoria de uso e custo

```bash
tail -n 3 ai-landing-engine/llm_usage.jsonl | python3 -m json.tool --json-lines
```

Cada linha confirma `provider: "anthropic"`, `ok: true`, latência, tokens e `cost_estimate_usd`.

### 5.3 Corte de teste: chave errada

```bash
ANTHROPIC_API_KEY=sk-ant-invalida python3 site_agent.py apply \
    --site-dir output/chave.local --instruction "qualquer instrução fora do regex"
```

Deve responder o erro determinístico antigo (`instruction not understood`) **sem vazar nada** — é assim que o sistema se comporta em qualquer falha do provider.

## 6. Configurações recomendadas no console Anthropic

- **Data Controls** (Configurações da conta): mantenha o uso de dados conforme a política de retenção disponível no seu plano; para dados de tenants (LGPD), avalie o plano Enterprise com *zero data retention* e DPA — ver `LLM_SETUP.md` §1.2.
- **Spend limit** (limite de gasto) no console: uma segunda trava além do budget local — ex.: US$/mês igual a 2× o `LLM_MONTHLY_BUDGET_USD`.
- **Modelo**: confirme em <https://www.anthropic.com/pricing> que `claude-haiku-4.5` segue disponível; a lista de modelos também aparece no console. Se o identificador mudar, basta atualizar `LLM_MODEL_PRIMARY` — nenhuma mudança de código.

## 7. Solução de problemas

| Erro/sintoma | Causa | Solução |
|---|---|---|
| `401 authentication_error` | Chave inexistente, revogada ou com espaço/quebra de linha | Gere nova chave; confira o `.env` sem aspas extras |
| `400 insufficient_credit` | Créditos esgotados/conta sem billing | Adicione créditos em Billing |
| `429 rate_limit` | Limite de requisições do plano | O adaptador já retry e cai para determinístico; reduza volume ou aumente limite no console |
| IA nunca aciona (só regex) | `LLM_ENABLED=false` ou chave não herdada pelo processo do edge | Confira o ambiente do serviço (`systemctl show edge_host -p Environment`) |
| `orçamento mensal de LLM atingido` | `LLM_MONTHLY_BUDGET_USD` estourado | Zere `ai-landing-engine/.llm_budget_state.json` ou suba o teto |

---

**Próximo passo:** com a chave configurada, rode o eval real para validar o modelo contra o golden set (gate ≥95%):

```bash
cd ai-landing-engine && python3 tests/run_eval.py --mode live
```

Isso conclui as tasks 6.1/6.2 da change `add-llm-customizer`.
