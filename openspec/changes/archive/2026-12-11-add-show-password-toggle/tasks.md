## 1. Componente

- [x] 1.1 Em `admin-panel/index.html`, criar o componente `PasswordField` (`v-model`, `label`, `id`, `autocomplete`) com campo e botão "Mostrar"/"Ocultar"
- [x] 1.2 Dar ao botão `type="button"`, `aria-pressed`, `aria-controls` e foco por teclado, sem enviar o formulário
- [x] 1.3 Redefinir a visibilidade ao enviar o formulário e ao sair da tela

## 2. Aplicar nos campos

- [x] 2.1 Login: trocar o campo de senha pelo componente (`autocomplete="current-password"`)
- [x] 2.2 Alterar senha: senha atual (`current-password`) e nova senha (`new-password`), cada uma com seu botão
- [x] 2.3 Criação de conta e nova senha da recuperação (`new-password`)

## 3. Testes

- [x] 3.1 Em `tests/browser/`, caso do login: campo oculto por padrão, "Mostrar" revela, "Ocultar" mascara, e o formulário não é enviado
- [x] 3.2 Caso da alteração de senha: revelar a senha atual não revela a nova
- [x] 3.3 Caso de redefinição: depois de enviar ou trocar de tela, o campo volta oculto
- [x] 3.4 Rodar `tests/browser/run.sh` e a suíte `tests/` completa

## 4. Release

- [ ] 4.1 Fazer o deploy e validar no navegador em `https://usuario.ideiasemacao.com.br` (login, alterar senha, criar conta, recuperação)
