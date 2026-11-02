## 1. Backend

- [x] 1.1 Tabela `site_settings_cache` válida enquanto o `mtime` da página inicial do site não muda (em vez de gravação em cascata)
- [x] 1.2 Endpoint combinado `GET /api/sites/{domínio}/settings`
- [x] 1.3 Resumo de SEO das páginas em cache: renderiza uma vez após cada mudança, não a cada abertura (o caminho das páginas depende do template)

## 2. Panel

- [x] 2.1 A tela do site usa o endpoint combinado (de seis chamadas de configuração para uma)

## 3. Tests

- [x] 3.1 A segunda leitura vem do cache (prova por valor adulterado no banco) e uma publicação a renova
- [x] 3.2 Sinalizadores do banco (galeria, relatório) são sempre atuais; site anterior ao cache preenche na primeira leitura
