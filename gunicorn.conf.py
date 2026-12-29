# Configuração do gunicorn do GM Finanças (o gunicorn lê este arquivo sozinho).
# Substitui o gunicorn.conf.py do projeto antigo, que quebrava a inicialização.
workers = 1          # 1 só: o limitador de tentativas de login fica em memória
threads = 4
timeout = 60
