release: flask db upgrade && flask ensure-admin
web: gunicorn wsgi:app -c gunicorn.conf.py
