# Funcionalidades de crescimento: flags e rollback

Mudança: `add-growth-features`. Três chaves de ambiente desligam cada parte sem migração e sem perda de dados.
Todas aceitam `true/false`, `on/off`, `yes/no` ou `1/0`. Sem valor, a funcionalidade fica ligada.

| Chave | Quando `false` | O que continua |
| --- | --- | --- |
| `LEAD_FORMS_ENABLED` | o formulário sai das páginas no próximo render; `POST /forms/<host>` responde 404 | os leads já guardados continuam no painel, exportáveis e apagáveis |
| `ANALYTICS_ENABLED` | nenhuma visita nova é registrada | os agregados já gravados continuam consultáveis |
| `SEO_GENERATION_ENABLED` | o próximo render não gera `sitemap.xml`, `robots.txt`, canonical nem metadados | o `robots.txt` personalizado do dono não é mais publicado enquanto a chave estiver desligada |

## Como reverter

1. Defina a chave no ambiente do serviço (`ops/superserver-edge.service` ou `docker-compose.yml`), sem mexer no `.env` real.
2. Reinicie o edge. A mudança vale para as próximas requisições e para os renders feitos depois.
3. Para tirar o formulário das páginas já publicadas, o próximo re-render do site é necessário; nada acontece sozinho.

## Retenção

- Leads: apagados no prazo configurado pelo dono (30 a 3650 dias), pelo runner de hora em hora.
- Eventos de analytics brutos: apagados após 48 horas. Os agregados diários não têm identificador de visitante.

## Verificação

`tests/test_growth_settings.py` sobe um edge com as três chaves desligadas e confirma que o formulário não aparece, que as submissões são recusadas, que nada é coletado e que nenhum sitemap é gerado.
