## Why

Sites criados por upload de HTML, CSS e JavaScript já podem ser publicados, mas ficam fora do fluxo de customização por IA disponível para sites gerados por templates. Isso força o proprietário a editar arquivos manualmente e impede que o mesmo agente execute alterações simples ou avançadas no site carregado.

## What Changes

- Permitir que o agente de IA abra e edite sites estáticos criados por upload.
- Disponibilizar o chat de customização na tela de todos os sites carregados por HTML/CSS/JS.
- Editar diretamente os arquivos HTML, CSS e JavaScript permitidos, preservando arquivos não relacionados e a estrutura de caminhos validada no upload.
- Aplicar novamente a validação de segurança após cada edição gerada pela IA antes de publicar os arquivos.
- Manter autorização por propriedade do site e reportar os arquivos alterados após uma instrução concluída.

## Capabilities

### New Capabilities
- `uploaded-static-ai-editing`: Customização por linguagem natural de sites criados com arquivos HTML, CSS e JavaScript estáticos.

### Modified Capabilities
- `custom-html-site-upload`: Uploaded sites SHALL participate in the AI customization workflow after creation.
- `ai-site-customizer`: The customizer SHALL support both structured generated sites and validated uploaded static file trees.
- `ai-site-customizer-ui`: The customizer chat SHALL be shown and usable for uploaded static sites owned by the current user.

## Impact

- **Admin panel**: exposes the existing AI chat for uploaded sites and refreshes the rendered preview after edits.
- **Edge Host API**: the `/api/agent` and site mutation paths SHALL resolve ownership and execute customization for uploaded static sites.
- **AI Landing Engine**: add static-file editing operations with path allowlists, post-edit threat validation, and no unintended re-rendering of template-only data.
- **Storage**: edits SHALL remain inside `ai-landing-engine/output/<domain>/` and SHALL not alter uploaded files outside the validated package.
- **Tests**: add unit and end-to-end coverage for AI instructions on uploaded HTML/CSS/JS, ownership, security rejection, and preview updates.
