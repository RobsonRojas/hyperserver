## 1. Painel

- [x] 1.1 Botão "Abrir o WhatsApp" na tela do site, com mensagem editável (até 300 caracteres) e codificação segura. Não há checagem de "publicado": todo site criado já está no ar
- [x] 1.2 Opção de incluir o link de indicação, só quando o programa de indicação está ativo

## 2. Site gerado

- [x] 2.1 Chave `site.share.whatsapp` (padrão desligada) por `POST/GET /api/sites/{domínio}/share`, com a caixa na tela do site
- [x] 2.2 O motor insere um link estático nas páginas quando ligada (`share.py`), sem script e com estilo discreto

## 3. Validação

- [x] 3.1 Testes do motor (`ai-landing-engine/tests/test_share.py`, 6) e do edge (`tests/test_share.py`, 2): com/sem botão, codificação, limite, dono
- [x] 3.2 Checagem de navegador do botão e das opções no painel
