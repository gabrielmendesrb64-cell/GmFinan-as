# GM Finanças

Sistema web privado para controlar dívidas e valores a receber. Backend em Python (Flask), banco de dados SQLite (arquivo real em disco), login único de administrador.

## 1. Instalar e abrir (computador)

Requisito: Python 3.10 ou mais novo.

```bash
cd gm-financas
python -m venv venv
# Windows:  venv\Scripts\activate        Mac/Linux:  source venv/bin/activate
pip install -r requirements.txt

python manage.py criar-admin      # cria o SEU e-mail e senha (só existe 1 usuário)
python app.py                     # inicia em http://127.0.0.1:5000
```

Abra `http://127.0.0.1:5000` e entre com o e-mail e a senha criados.
Para conhecer o sistema com dados fictícios: `python manage.py dados-demo` (só funciona com o banco vazio).

## 2. Colocar na internet (acesso de qualquer lugar)

Use um servidor/VPS ou serviço como Railway, Render ou Fly.io, **sempre com HTTPS**, e **com disco persistente** para a pasta `data/` (senão os dados se perdem a cada reinício).

```bash
pip install gunicorn
GM_HTTPS=1 GM_TRUST_PROXY=1 GM_BASE_URL=https://seu-dominio.com.br \
gunicorn -w 1 --threads 4 -b 0.0.0.0:8000 "app:create_app()"
```

Use `-w 1` (um processo): o banco é SQLite e o bloqueio de tentativas fica em memória.

| Variável | Para que serve |
|---|---|
| `GM_DATA_DIR` | Pasta do banco, backups e chave secreta (padrão: `./data`) |
| `GM_HTTPS=1` | Cookie de sessão só por HTTPS (use em produção) |
| `GM_TRUST_PROXY=1` | Quando estiver atrás de proxy/HTTPS do provedor |
| `GM_BASE_URL` | Endereço público, usado no link de recuperação de senha |
| `GM_SECRET_KEY` | Chave de sessão (se omitida, é gerada em `data/secret.key`) |
| `GM_SMTP_HOST`, `GM_SMTP_PORT`, `GM_SMTP_USER`, `GM_SMTP_PASSWORD`, `GM_SMTP_FROM` | E-mail para recuperação de senha |

## 3. Recuperação de senha

- Tela "Esqueci minha senha" gera um link de uso único, válido por 30 minutos.
- Com SMTP configurado, o link vai por e-mail. **Sem SMTP**, o link é gravado em `data/links_recuperacao.log` e mostrado no terminal do servidor.
- Alternativa sempre disponível: `python manage.py redefinir-senha`.

## 4. Segurança implementada

Login por e-mail e senha (hash scrypt) · cadastro público inexistente · todas as rotas internas exigem login · bloqueio de 15 min após 5 senhas erradas e limite por IP · sessão expira em 4 h · proteção CSRF · cabeçalhos de segurança (CSP, X-Frame-Options etc.) · páginas internas sem cache · tudo validado no servidor (valor, data, forma, saldo) · transações no banco (sem saldo corrompido) · textos escapados contra injeção · exportação Excel protegida contra injeção de fórmulas · `robots.txt` bloqueando buscadores.

## 5. Backups e registro de alterações

- Backup automático 1x por dia e antes de excluir qualquer devedor (guarda os 60 mais recentes em `data/backups/`).
- Tela **Segurança**: criar backup na hora e baixar qualquer backup.
- Toda criação, edição e exclusão (valores antes/depois), logins, falhas de acesso e exportações ficam em **Histórico → Registro de alterações**.
- **Faça cópia da pasta `data/` com frequência** (é todo o seu banco). Para restaurar um backup: pare o sistema e copie o arquivo `.db` escolhido para `data/gm_financas.db`.

## 6. Testes

```bash
python tests/test_app.py
```
40 testes automatizados: login, bloqueio, recuperação de senha, cadastro, pagamentos (inclusive o exemplo R$ 10.000 → 2.000 → 8.000 → 7.000), quitação, edição/exclusão, filtros, relatórios PDF/Excel, backups e o `manage.py`.

## 7. Estrutura

```
app.py        regras de negócio, rotas, relatórios
manage.py     criar-admin | redefinir-senha | backup | dados-demo
templates/    páginas        static/   CSS, JS, gráficos
tests/        testes         data/     banco, backups, chave (criada ao iniciar; NÃO compartilhar)
```
