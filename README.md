# GM FINANÇAS

Sistema web de controle financeiro pessoal para acompanhar **pessoas que te devem dinheiro**: empréstimos, pagamentos parciais, quitação automática, dashboard com gráficos e relatórios em PDF, Excel e CSV.

Feito em **Python + Flask + PostgreSQL**, pronto para Render, Railway, Fly.io ou uma VPS Linux.

---

## Sumário

1. [O que o sistema faz](#1-o-que-o-sistema-faz)
2. [Estrutura das pastas](#2-estrutura-das-pastas)
3. [Instalar no seu computador](#3-instalar-no-seu-computador)
4. [Configurar o banco de dados](#4-configurar-o-banco-de-dados)
5. [Configurar as variáveis de ambiente](#5-configurar-as-variáveis-de-ambiente)
6. [Executar no computador](#6-executar-no-computador)
7. [Criar o primeiro usuário administrador](#7-criar-o-primeiro-usuário-administrador)
8. [Publicar no Render (passo a passo)](#8-publicar-no-render-passo-a-passo)
9. [Outras hospedagens (Railway, Fly.io, VPS)](#9-outras-hospedagens)
10. [Configurar o e-mail de recuperação de senha](#10-configurar-o-e-mail-de-recuperação-de-senha)
11. [Backup e recuperação dos dados](#11-backup-e-recuperação-dos-dados)
12. [Trocar o banco de dados futuramente](#12-trocar-o-banco-de-dados-futuramente)
13. [Segurança: o que já vem pronto](#13-segurança-o-que-já-vem-pronto)
14. [Testes automatizados](#14-testes-automatizados)
15. [Problemas comuns](#15-problemas-comuns)

---

## 1. O que o sistema faz

| Área | Funcionalidades |
|---|---|
| **Login** | Criar conta, entrar, sair, "manter conectado", recuperar senha por e-mail, trocar senha, bloqueio após 5 tentativas erradas |
| **Dashboard** | A receber, já recebido, total emprestado, pessoas, dívidas abertas/quitadas/vencidas, pagamentos recentes, próximos vencimentos, gráfico mensal e gráfico comparativo |
| **Pessoas que me devem** | Cadastro (nome, telefone, CPF opcional, descrição, observações, valor, data do empréstimo, data prevista), página individual, edição, exclusão com confirmação, vários empréstimos por pessoa |
| **Pagamentos** | Parcial ou total ("Quitar total" já preenche o saldo), data, observação, histórico, edição e exclusão. **Saldo = valor original − pagamentos**. Saldo zero ⇒ **QUITADA** automaticamente. Valor acima do saldo só com confirmação explícita |
| **Gerenciamento** | Pesquisa por nome, filtro abertas/quitadas, ordenar por maior dívida (e outros), pagamentos por período |
| **Relatórios** | Lista de devedores e pagamentos em **PDF, Excel (.xlsx) e CSV**; extrato individual em PDF |
| **Administração** | O 1º usuário cadastrado vira administrador e pode ativar/desativar contas. O admin **não** vê dados financeiros de outros usuários |

Cada usuário vê **somente os próprios dados**. Se alguém tentar abrir o endereço de um registro de outra pessoa, o sistema responde "Página não encontrada".

---

## 2. Estrutura das pastas

```
gm-financas/
├── app/                      ← código do sistema
│   ├── __init__.py           ← monta a aplicação (segurança, erros, comandos)
│   ├── models.py             ← tabelas do banco (usuários, devedores, dívidas, pagamentos)
│   ├── auth.py               ← login, cadastro, recuperação de senha, perfil
│   ├── debtors.py            ← pessoas, empréstimos e pagamentos
│   ├── main.py               ← dashboard e consulta de pagamentos
│   ├── reports.py            ← PDF, Excel e CSV
│   ├── admin.py              ← área do administrador
│   ├── services.py           ← cálculos e consultas financeiras
│   ├── security.py           ← limite de tentativas, tokens, cabeçalhos de segurança
│   ├── forms.py              ← validação dos formulários
│   ├── utils.py, email.py, extensions.py
│   ├── templates/            ← páginas HTML
│   └── static/               ← CSS, JavaScript, fontes, ícones e biblioteca de gráficos
├── migrations/               ← estrutura do banco (versões)
├── tests/                    ← testes automatizados
├── scripts/                  ← start.sh, backup.sh, restore.sh
├── deploy/                   ← Nginx, systemd e cron para VPS
├── config.py                 ← configurações (lidas das variáveis de ambiente)
├── wsgi.py                   ← ponto de entrada do servidor
├── requirements.txt          ← bibliotecas Python
├── Procfile, gunicorn.conf.py, runtime.txt, .python-version
├── render.yaml, railway.json, fly.toml, Dockerfile
└── .env.example              ← modelo das variáveis de ambiente
```

Nenhuma biblioteca é carregada de sites externos: fontes, ícones e gráficos estão dentro do projeto.

---

## 3. Instalar no seu computador

### 3.1 Instale o Python

Baixe o **Python 3.12 ou 3.13** em <https://www.python.org/downloads/>.
No Windows, na primeira tela do instalador marque **"Add Python to PATH"**.

Confira no terminal (Prompt de Comando / PowerShell no Windows, Terminal no Mac/Linux):

```bash
python --version
```

> No Mac/Linux pode ser `python3` em vez de `python`.

### 3.2 Abra a pasta do projeto no terminal

Descompacte o arquivo `.zip` e entre na pasta:

```bash
cd caminho/para/gm-financas
```

### 3.3 Crie um ambiente virtual e instale as bibliotecas

```bash
python -m venv .venv
```

Ative o ambiente (faça isso **toda vez** que abrir um terminal novo):

- **Windows:** `.venv\Scripts\activate`
- **Mac/Linux:** `source .venv/bin/activate`

Aparece `(.venv)` no começo da linha. Agora instale:

```bash
pip install -r requirements.txt
```

---

## 4. Configurar o banco de dados

O sistema usa **PostgreSQL hospedado na nuvem**, para os dados nunca se perderem quando o servidor reiniciar. Recomendação (gratuito e permanente): **Neon**.

### Opção recomendada: Neon (grátis)

1. Crie uma conta em <https://neon.tech>.
2. Clique em **Create project**, dê um nome (ex.: `gm-financas`) e escolha a região **São Paulo (aws-sa-east-1)** se disponível.
3. Na tela do projeto, clique em **Connect** e copie a **connection string**. Ela parece com:
   ```
   postgresql://usuario:senha@ep-xxxx.sa-east-1.aws.neon.tech/neondb?sslmode=require
   ```
4. Essa é a sua **DATABASE_URL**. Guarde-a (ela é uma senha — não compartilhe).

### Outras opções que funcionam igual

- **Supabase** (<https://supabase.com>): Project Settings → Database → Connection string (URI). Use a de "Session pooler" se tiver problemas de conexão.
- **Render PostgreSQL**: funciona, mas **o plano gratuito expira após 30 dias** — use o pago ou prefira Neon/Supabase.
- **Railway PostgreSQL**: crie o serviço "PostgreSQL" e copie a `DATABASE_URL`.
- **PostgreSQL no seu computador ou VPS**: `postgresql://usuario:senha@localhost:5432/gmfinancas`.

### Criar as tabelas

Depois de configurar o `.env` (próxima seção), rode **uma vez**:

```bash
flask db upgrade
```

Isso cria todas as tabelas. Sempre que o sistema for atualizado com mudanças no banco, rode o mesmo comando (nas hospedagens ele roda sozinho a cada deploy).

Para testar a conexão:

```bash
flask check-db
```

---

## 5. Configurar as variáveis de ambiente

As senhas **nunca** ficam no código. Elas ficam em variáveis de ambiente.

**No computador:** copie o modelo e edite:

- Windows: `copy .env.example .env`
- Mac/Linux: `cp .env.example .env`

Abra o `.env` num editor de texto e preencha:

| Variável | O que colocar |
|---|---|
| `APP_ENV` | `development` no computador, `production` na hospedagem |
| `SECRET_KEY` | Uma chave aleatória longa. Gere com: `python -c "import secrets; print(secrets.token_hex(32))"` |
| `DATABASE_URL` | A URL do banco (seção 4) |
| `APP_BASE_URL` | Endereço do sistema. No computador: `http://127.0.0.1:5000` |
| `APP_TIMEZONE` | `America/Sao_Paulo` |
| `ADMIN_EMAIL` | **Seu e-mail de login.** A conta é criada sozinha na primeira inicialização |
| `ADMIN_PASSWORD` | **Sua senha** (8+ caracteres, letras e números) |
| `ADMIN_NAME` | Seu nome |
| `ALLOW_REGISTRATION` | `false` (padrão): só a sua conta existe. `true`: outras pessoas podem criar conta pelo site |
| `MAIL_*` | Dados do e-mail (seção 10). Opcional no computador |

> ⚠️ O arquivo `.env` **não deve** ir para o GitHub (já está no `.gitignore`).

**Na hospedagem:** as mesmas variáveis são cadastradas no painel do serviço (seção 8).

---

## 6. Executar no computador

Com o ambiente virtual ativado e o `.env` preenchido:

```bash
flask db upgrade     # só na primeira vez (ou após atualizações)
flask run
```

Abra no navegador: **<http://127.0.0.1:5000>**

Para parar: `Ctrl + C` no terminal.

> Em modo de desenvolvimento, se o e-mail não estiver configurado, o link de recuperação de senha aparece no próprio terminal.

---

## 7. Criar o primeiro usuário administrador

### Jeito mais fácil: definido uma vez, fica para sempre ⭐

Coloque no `.env` (ou nas variáveis da hospedagem):

```
ADMIN_EMAIL=seuemail@gmail.com
ADMIN_PASSWORD=SuaSenha123
ADMIN_NAME=Seu Nome
```

Pronto. Toda vez que o sistema inicia ele roda `flask ensure-admin`, que:

- **cria** sua conta de administrador se ela ainda não existir;
- **não faz nada** se ela já existir — a conta nunca é apagada nem sobrescrita em reinícios ou novos deploys. Se você trocar a senha pelo site (Perfil e segurança), vale a senha nova.

No computador, rode uma vez depois do `flask db upgrade`:

```bash
flask ensure-admin
```

Ao entrar, o **"Manter conectado"** já vem marcado e vale por **1 ano** (`REMEMBER_DAYS`), então você não precisa ficar digitando a senha. Para sair de vez, use o botão de sair no menu.

Com `ALLOW_REGISTRATION=false` (padrão) ninguém mais consegue criar conta. Se o banco estiver vazio e você não definir `ADMIN_EMAIL`, a tela **Criar conta** fica liberada só para a primeira conta, que vira administradora.

### Outros jeitos

**Pelo terminal (pergunta e-mail, nome e senha):**

```bash
flask create-admin
```

Ele pergunta e-mail, nome e senha. Se o e-mail já existir, a conta é promovida a administradora e a senha é atualizada.

**Esqueceu a senha e o e-mail não está configurado?**

```bash
flask reset-password
```

(No Render, rode esse comando na aba **Shell** do serviço, disponível nos planos pagos — ou use a recuperação por e-mail.)

---

## 8. Publicar no Render (passo a passo)

### 8.1 Coloque o projeto no GitHub

1. Crie uma conta em <https://github.com> e um repositório **privado** chamado `gm-financas`.
2. Envie os arquivos. O jeito mais simples: na página do repositório, **Add file → Upload files**, arraste o **conteúdo** da pasta `gm-financas` (não envie o `.env`, nem a pasta `.venv`) e clique em **Commit changes**.

   Ou pelo terminal, se tiver o Git instalado:
   ```bash
   git init
   git add .
   git commit -m "GM FINANÇAS"
   git branch -M main
   git remote add origin https://github.com/SEU_USUARIO/gm-financas.git
   git push -u origin main
   ```

### 8.2 Crie o banco

Crie o banco no **Neon** (seção 4) e copie a `DATABASE_URL`.

### 8.3 Crie o serviço no Render

1. Crie uma conta em <https://render.com> e conecte o GitHub.
2. Clique em **New → Blueprint**, escolha o repositório `gm-financas`. O Render lê o arquivo `render.yaml` e já configura tudo.
   - Ele vai pedir os valores marcados como secretos: cole a `DATABASE_URL`, coloque **seu e-mail e senha** em `ADMIN_EMAIL` e `ADMIN_PASSWORD` (e seu nome em `ADMIN_NAME`), e em `APP_BASE_URL` coloque `https://gm-financas.onrender.com` (ou o endereço que o Render mostrar — você pode corrigir depois). Os campos de e-mail podem ficar vazios por enquanto.
   - A `SECRET_KEY` é gerada automaticamente.
3. Clique em **Apply**. O Render instala tudo, aplica as migrations e inicia o sistema.

**Alternativa sem Blueprint:** New → **Web Service** → escolha o repositório e configure:

| Campo | Valor |
|---|---|
| Runtime | Python 3 |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `bash scripts/start.sh` |
| Health Check Path | `/healthz` |

Em **Environment**, adicione: `APP_ENV=production`, `SECRET_KEY` (gerada como na seção 5), `DATABASE_URL`, `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `ADMIN_NAME`, `APP_BASE_URL`, `APP_TIMEZONE=America/Sao_Paulo` e as de e-mail.

### 8.4 Primeiro acesso

Abra o endereço `https://....onrender.com` e entre com o `ADMIN_EMAIL` e `ADMIN_PASSWORD` que você definiu. A conta já foi criada automaticamente e continua existindo em todos os deploys seguintes.

**HTTPS** é automático no Render. O sistema redireciona `http://` para `https://` e só envia o cookie de login por conexão segura.

> No plano gratuito o Render "dorme" após 15 minutos sem uso; o primeiro acesso depois disso demora ~1 minuto. **Os dados não se perdem**, pois ficam no banco externo.

### 8.5 Atualizar o sistema depois

Envie os arquivos novos para o GitHub. O Render faz o deploy sozinho e roda `flask db upgrade` automaticamente.

---

## 9. Outras hospedagens

Todas usam as mesmas variáveis de ambiente da seção 5 (com `APP_ENV=production`).

### Railway

1. <https://railway.app> → **New Project → Deploy from GitHub repo**.
2. Opcional: **+ New → Database → PostgreSQL** (ou use o Neon).
3. Em **Variables**, adicione as variáveis. Se usar o Postgres do Railway, em `DATABASE_URL` use a referência `${{Postgres.DATABASE_URL}}`.
4. O arquivo `railway.json` já define o Dockerfile, o comando de início e o health check.
5. Em **Settings → Networking → Generate Domain** para ganhar um endereço HTTPS.

### Fly.io

```bash
fly launch --no-deploy        # aceite usar o fly.toml existente; troque o nome do app se pedir
fly secrets set SECRET_KEY=... DATABASE_URL=... APP_BASE_URL=https://SEU-APP.fly.dev
fly deploy
```

### VPS Linux (Ubuntu/Debian)

```bash
sudo apt update && sudo apt install -y python3-venv nginx postgresql-client certbot python3-certbot-nginx
sudo useradd -m -d /opt/gm-financas gmfinancas
# copie os arquivos do projeto para /opt/gm-financas
cd /opt/gm-financas
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env && nano .env              # APP_ENV=production e demais valores
sudo chown -R gmfinancas:gmfinancas /opt/gm-financas
sudo cp deploy/gm-financas.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now gm-financas
sudo cp deploy/nginx-gm-financas.conf /etc/nginx/sites-available/gm-financas   # edite o domínio
sudo ln -s /etc/nginx/sites-available/gm-financas /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d financas.seudominio.com.br                             # HTTPS grátis
```

### Docker (qualquer lugar)

```bash
docker build -t gm-financas .
docker run -p 8000:8000 --env-file .env gm-financas
```

---

## 10. Configurar o e-mail de recuperação de senha

O sistema envia e-mail por **SMTP**, que funciona com Gmail, Outlook, Brevo, SendGrid, Mailgun etc.

### Com Gmail

1. Ative a **verificação em duas etapas** na sua conta Google.
2. Acesse <https://myaccount.google.com/apppasswords>, crie uma senha de app chamada "GM Financas" e copie os 16 caracteres.
3. Configure:
   ```
   MAIL_SERVER=smtp.gmail.com
   MAIL_PORT=587
   MAIL_USE_TLS=true
   MAIL_USERNAME=seuemail@gmail.com
   MAIL_PASSWORD=a-senha-de-app-de-16-letras
   MAIL_DEFAULT_SENDER=GM FINANÇAS <seuemail@gmail.com>
   ```
4. `APP_BASE_URL` precisa estar correto, pois o link do e-mail usa esse endereço.

O link de recuperação vale por 1 hora, só pode ser usado uma vez e, ao trocar a senha, todas as sessões abertas são encerradas. Por segurança, a tela sempre mostra a mesma mensagem, exista ou não o e-mail informado.

---

## 11. Backup e recuperação dos dados

### Backups automáticos do provedor

- **Neon:** guarda o histórico e permite restaurar o banco a um ponto no tempo (*Branches → Restore*). O período depende do plano.
- **Supabase / Render / Railway:** têm backups no painel (verifique o que seu plano inclui).

Mesmo assim, **faça backups próprios** regularmente.

### Backup manual (recomendado 1x por semana)

Você precisa do programa `pg_dump` (vem com o PostgreSQL: <https://www.postgresql.org/download/>, instale a mesma versão principal do seu banco ou maior).

**Mac/Linux** (lê a `DATABASE_URL` do `.env`):

```bash
bash scripts/backup.sh
```

Cria `backups/gmfinancas-AAAAMMDD-HHMMSS.dump` e mantém os 30 mais recentes.

**Windows (PowerShell):**

```powershell
pg_dump --format=custom --no-owner --no-privileges --dbname="SUA_DATABASE_URL" --file="gmfinancas-backup.dump"
```

Guarde os arquivos em um lugar seguro (Google Drive, HD externo). Eles contêm todos os seus dados financeiros.

Na VPS, há um exemplo de backup diário automático em `deploy/backup-cron.txt`.

### Recuperar um backup

> ⚠️ A restauração **substitui** os dados do banco de destino.

**Mac/Linux:**

```bash
bash scripts/restore.sh backups/gmfinancas-20261210-030000.dump
```

O script pede para você digitar `RESTAURAR` para confirmar.

**Windows:**

```powershell
pg_restore --clean --if-exists --no-owner --no-privileges --dbname="SUA_DATABASE_URL" "gmfinancas-backup.dump"
```

Dica: para testar um backup sem arriscar o banco principal, crie um banco novo vazio (ex.: outro projeto no Neon) e restaure nele.

Além disso, as telas **Exportar → Excel/CSV** geram planilhas legíveis dos seus dados a qualquer momento.

---

## 12. Trocar o banco de dados futuramente

### Mudar para outro PostgreSQL (ex.: Render → Neon)

1. Crie o banco novo e copie a nova URL.
2. Faça um backup do banco atual (seção 11).
3. Restaure o backup no banco novo:
   ```bash
   pg_restore --no-owner --no-privileges --dbname="URL_DO_BANCO_NOVO" backups/arquivo.dump
   ```
4. Troque a variável `DATABASE_URL` na hospedagem para a URL nova e faça um novo deploy.
5. Confira se tudo aparece e só então apague o banco antigo.

Nada no código precisa mudar.

### Mudar para MySQL / MariaDB

O projeto usa SQLAlchemy e migrations portáveis, então também funciona com MySQL 8+:

1. No `requirements.txt`, descomente a linha `PyMySQL`.
2. Use `DATABASE_URL=mysql://usuario:senha@servidor:3306/gmfinancas` (o sistema converte para o driver certo).
3. Rode `flask db upgrade` para criar as tabelas.
4. Os dados precisam ser migrados com uma ferramenta de conversão (ex.: exportar CSV e importar), pois backups do PostgreSQL não são compatíveis com MySQL.

> SQLite **não é permitido** em produção (o sistema se recusa a iniciar), porque arquivos locais são apagados quando a hospedagem reinicia.

---

## 13. Segurança: o que já vem pronto

- **Senhas** guardadas com hash **scrypt** (nunca em texto puro).
- **Bloqueio de força bruta:** 5 senhas erradas para um e-mail (ou 30 por IP) bloqueiam por 15 minutos. O controle fica no banco, então vale mesmo com vários servidores.
- **Recuperação de senha** com link assinado, que expira em 1 hora e serve para um único uso; limite de pedidos por hora.
- **Sessões protegidas:** cookies `HttpOnly`, `SameSite`, `Secure` em produção; expiram em 8 horas; troca de senha encerra as sessões em outros aparelhos.
- **CSRF:** todos os formulários (inclusive sair e excluir) têm token.
- **SQL Injection:** todas as consultas usam o ORM com parâmetros.
- **XSS:** escape automático do HTML + Content-Security-Policy rígida (sem scripts de terceiros).
- **Isolamento total por usuário:** toda consulta filtra pelo dono; acessar registro alheio retorna 404.
- **HTTPS obrigatório em produção** (redirecionamento + HSTS).
- **Cabeçalhos de segurança:** X-Frame-Options, nosniff, Referrer-Policy, Permissions-Policy, no-store em páginas com dados.
- **Erros** mostram mensagem genérica; os detalhes vão só para o log do servidor.
- **Logs** sem senhas, sem valores financeiros e sem parâmetros de busca.
- **Planilhas exportadas** protegidas contra injeção de fórmulas.
- **Configuração insegura bloqueada:** em produção o sistema não inicia sem `SECRET_KEY` forte nem com SQLite.

---

## 14. Testes automatizados

```bash
pip install -r requirements-dev.txt
pytest
```

Para rodar os testes contra um PostgreSQL de verdade (use um banco **separado**, pois os testes apagam as tabelas):

```bash
TEST_DATABASE_URL=postgresql://usuario:senha@localhost/gm_test pytest
```

São 29 testes cobrindo: cadastro e login, bloqueio por tentativas, recuperação e troca de senha, cadastro/edição/exclusão de devedores, pagamentos parciais (o exemplo 5.000 − 1.000 − 500 = 3.500), quitação automática, reabertura ao excluir pagamento, confirmação de pagamento acima do saldo, separação de dados entre usuários, filtros, relatórios, CSRF, XSS e redirecionamentos, criação automática da conta do dono e login persistente.

---

## 15. Problemas comuns

| Mensagem / sintoma | Solução |
|---|---|
| Log: `password authentication failed for user "postgres"` (tela "Banco de dados indisponível") | A senha dentro da `DATABASE_URL` está errada. Veja a seção **Supabase passo a passo** abaixo |
| `DATABASE_URL não foi definida` | Crie o `.env` (seção 5) ou cadastre a variável na hospedagem |
| `SECRET_KEY ausente ou curta demais` | Gere uma chave com o comando da seção 5 (64 caracteres) |
| `flask: command not found` | Ative o ambiente virtual (`.venv`) |
| Erro de SSL ao conectar no banco | Adicione `?sslmode=require` ao final da `DATABASE_URL` |
| "relation users does not exist" | Rode `flask db upgrade` |
| E-mail de recuperação não chega | Confira `MAIL_*`, use senha de app (Gmail), veja o spam e o log do servidor |
| "Sua sessão expirou ou o formulário é inválido" | A página ficou aberta muito tempo; recarregue e envie de novo |
| Login bloqueado | Aguarde 15 minutos (ou ajuste `LOGIN_LOCK_MINUTES`) |
| Render demora a abrir | Plano gratuito "acorda" em ~1 minuto; os dados continuam salvos |

### Supabase passo a passo (corrige "password authentication failed")

1. No Supabase, abra o projeto → **Project Settings → Database → Reset database password**. Crie uma senha **só com letras e números** (ex.: `GmFinancas2026abc`) e anote.
2. Clique em **Connect** (topo da página) → aba **Connection string** → escolha **Session pooler** (o Render não consegue usar a "Direct connection").
3. Copie a URL. Ela tem este formato (repare no usuário `postgres.` + o código do projeto):
   ```
   postgresql://postgres.abcdefghijklmno:[YOUR-PASSWORD]@aws-0-us-west-2.pooler.supabase.com:5432/postgres
   ```
4. Troque `[YOUR-PASSWORD]` pela senha do passo 1, **apagando também os colchetes**:
   ```
   postgresql://postgres.abcdefghijklmno:GmFinancas2026abc@aws-0-us-west-2.pooler.supabase.com:5432/postgres
   ```
5. No Render → seu serviço → **Environment** → edite `DATABASE_URL`, cole a URL e salve. O Render reinicia sozinho; no log deve aparecer `Conta do administrador ... criada`.

> Se a sua senha tiver símbolos (`@ # / ? % :`), eles quebram a URL. Troque por uma senha só com letras e números.

### Banco preparado automaticamente (nunca mais criar tabelas à mão)

Toda vez que o site inicia (Render, Railway, Fly, VPS), o sistema roda `flask prepare-db` sozinho:

1. espera o banco responder e explica no log erros de senha/endereço;
2. aplica as migrations pendentes (com um "cadeado" para dois servidores não migrarem juntos);
3. cria tabelas e índices que estiverem faltando, sem apagar nada;
4. confere tabelas e colunas; se algo estiver errado, **o site não sobe** e o log do Render mostra `O SITE NÃO FOI INICIADO` com a causa;
5. cria sua conta (`ADMIN_EMAIL`/`ADMIN_PASSWORD`) se ainda não existir.

Pode rodar quantas vezes quiser: é idempotente e nunca apaga dados. Para rodar manualmente: `flask prepare-db`. Após mudar os modelos no futuro: `flask db migrate -m "descrição"` e publique; a migration é aplicada sozinha.
