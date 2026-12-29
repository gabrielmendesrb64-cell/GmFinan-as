# GM Finanças

Sistema pessoal para controlar dívidas a receber e seus próprios gastos (cartão de crédito, débito, PIX, dinheiro). Painel, devedores, pagamentos parciais, histórico, relatórios (PDF/Excel), tema claro e escuro, cobrança por WhatsApp. Dados guardados em **PostgreSQL (Supabase)**.

---

## Passo a passo (iniciante)

### 1) Subir o projeto no GitHub
1. Abra seu repositório no GitHub → **Add file → Upload files**.
2. Arraste **o conteúdo** desta pasta (inclusive `.gitignore`, `render.yaml`, `requirements.txt`, `templates/`, `static/`, `tests/`). Se já existir uma pasta `__pycache__`, apague-a.
3. Clique em **Commit changes**.
> Se o repositório já tinha arquivos de outro projeto, não precisa apagar nada: ao subir estes arquivos por cima, `gunicorn.conf.py`, `Procfile` e `wsgi.py` são substituídos pelos corretos. Só confirme que **não existe uma pasta chamada `app`** no repositório.
> Nunca coloque senhas ou a URL do banco em arquivos do GitHub. Elas vão só no painel do Render (passo 3).

### 2) Criar o banco no Supabase
1. Em supabase.com → **New project**. Anote a **senha do banco** que você escolher.
2. Com o projeto aberto, clique no botão **Connect** (topo da tela).
3. Escolha **Session pooler** e copie a URL. Ela parece com:
   `postgresql://postgres.SEUREF:[YOUR-PASSWORD]@aws-0-REGIAO.pooler.supabase.com:5432/postgres`
4. Troque `[YOUR-PASSWORD]` pela sua senha. Se a senha tiver símbolos (`@ # / : ? %`), troque-os por código: `@`→`%40`, `#`→`%23`, `/`→`%2F`, `:`→`%3A`, `?`→`%3F`, `%`→`%25` (ou crie uma senha só com letras e números).
> Use o **pooler**, não a "Direct connection": o Render só tem IPv4 e a conexão direta do Supabase é IPv6.
As tabelas são criadas sozinhas na primeira vez que o sistema inicia.

### 3) Publicar no Render
1. render.com → **New → Web Service** → conecte o repositório.
2. **Build Command:** `pip install -r requirements.txt`
3. **Start Command:** `gunicorn --workers 1 --threads 4 --bind 0.0.0.0:$PORT "app:create_app()"`
4. Em **Environment**, crie:

| Variável | Valor |
|---|---|
| `DATABASE_URL` | a URL do passo 2 (com sua senha) |
| `GM_SECRET_KEY` | um texto longo e aleatório (mantém você logado após reiniciar) |
| `GM_BASE_URL` | o endereço do site, ex.: `https://gm-financas.onrender.com` |
| `GM_HTTPS` | `1` |
| `GM_TRUST_PROXY` | `1` |
| `GM_SETUP_CODE` | (opcional, recomendado) um código seu para liberar a criação do administrador |

5. **Create Web Service** e espere o deploy terminar.

### 4) Criar seu administrador
1. Abra `https://SEU-SITE.onrender.com` — ele leva direto para **/setup**.
2. Informe e-mail, senha (mínimo 10 caracteres, com letras e números) e o código, se definiu `GM_SETUP_CODE`.
3. Pronto: a tela `/setup` **se bloqueia sozinha** e ninguém mais consegue criar administradores. Entre e cadastre seus devedores.

### Atualizações futuras
Altere os arquivos no GitHub; o Render publica sozinho. Os dados ficam no Supabase e não são afetados.

---

## Backup
Em **Segurança → Baixar backup completo** você baixa todos os dados em JSON. O Supabase também mantém backups do banco no próprio painel.

## Conferir a conexão com o banco (opcional)
No seu computador, com Python instalado:
```
pip install -r requirements.txt
set DATABASE_URL=sua-url        (Windows)   |   export DATABASE_URL=sua-url   (Mac/Linux)
python manage.py verificar-banco
```
Ele testa o banco de verdade e não deixa nenhum dado de teste gravado.

## Esqueci a senha
Na tela de login há "Esqueci minha senha". Sem e-mail configurado, o link aparece nos **Logs** do Render. Também funciona: `python manage.py redefinir-senha` (com `DATABASE_URL` definida).

## Rodar localmente (sem Supabase)
`pip install -r requirements.txt` e `python app.py` — usa um arquivo SQLite local em `data/` quando `DATABASE_URL` não existe. Acesse `/setup` para criar o administrador.

## Testes
`python -m unittest discover -s tests` (SQLite).
