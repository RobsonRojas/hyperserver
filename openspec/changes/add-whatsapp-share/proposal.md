## Why

O WhatsApp é o canal dominante para pequenos negócios no Brasil. Facilitar o compartilhamento do site no WhatsApp leva o endereço a clientes e a outros donos de negócio.

## Changes

- No painel: botão "Compartilhar no WhatsApp" para o dono enviar o link do site publicado com uma mensagem pronta e editável.
- No site: botão opcional de compartilhar para visitantes (ligado/desligado pelo dono).
- Mensagem inclui o endereço do site e, no painel, pode incluir o link de indicação do dono.

## Capabilities

### New Capabilities

- `whatsapp-share`: compartilhamento do site pelo dono e por visitantes via link `wa.me`.

### Modified Capabilities

(nenhuma)

## Impact

- `admin-panel/index.html` (botão na tela do site), motor de render (botão opcional e flag `site.share.whatsapp`), editor de conteúdo (chave de liga/desliga).
- Sem API de terceiros: apenas link `https://wa.me/?text=…`. Nenhum dado enviado à plataforma.
