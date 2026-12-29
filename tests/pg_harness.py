"""Adaptador SOMENTE PARA TESTES: fala com um PostgreSQL real usando o cliente `psql`.

O sistema, em produção, usa o driver `psycopg` (veja requirements.txt). Para poder testar todas as
consultas contra um servidor PostgreSQL de verdade num ambiente sem esse driver, esta classe imita a
interface mínima usada pelo sistema (execute -> cursor com fetchone/fetchall, close), enviando o
SQL exatamente como o PgDB o gera. Valores são escapados como o psycopg faria no lado do cliente.
"""
import json
import re
import subprocess


class PgHarnessError(Exception):
    pass


def _quote(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)):
        return repr(v)
    return "'" + str(v).replace("'", "''") + "'"


def _interpolate(sql, params):
    params = list(params or ())
    it = iter(params)

    def repl(m):
        if m.group(0) == "%%":
            return "%"
        try:
            return _quote(next(it))
        except StopIteration:
            raise PgHarnessError("parâmetros a menos que placeholders") from None

    out = re.sub(r"%[s%]", repl, sql)
    if next(it, StopIteration) is not StopIteration:
        raise PgHarnessError("parâmetros a mais que placeholders")
    return out


class _Cursor:
    def __init__(self, rows):
        self.rows = rows
        self.rowcount = len(rows)

    def fetchone(self):
        return self.rows.pop(0) if self.rows else None

    def fetchall(self):
        rows, self.rows = self.rows, []
        return rows


class PsqlSession:
    def __init__(self, host="localhost", port=5433, user="postgres", dbname="gmtest"):
        self.p = subprocess.Popen(
            ["psql", "-X", "-q", "-A", "-t", "-h", host, "-p", str(port), "-U", user, "-d", dbname],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1)
        self._run("SET client_min_messages = warning")

    def _run(self, stmt):
        self.p.stdin.write(stmt.rstrip().rstrip(";") + ";\n\\echo __END__\n")
        self.p.stdin.flush()
        lines = []
        while True:
            line = self.p.stdout.readline()
            if line == "":
                raise PgHarnessError("psql terminou inesperadamente")
            line = line.rstrip("\n")
            if line == "__END__":
                break
            lines.append(line)
        errors = [ln for ln in lines if ln.startswith(("ERROR:", "FATAL:"))]
        if errors:
            raise PgHarnessError(" | ".join(errors))
        return lines

    def execute(self, sql, params=()):
        stmt = _interpolate(sql, params)
        head = stmt.lstrip()[:12].upper()
        if head.startswith("INSERT") and "RETURNING" in stmt.upper():
            wrapped = f"WITH q AS ({stmt}) SELECT COALESCE(json_agg(row_to_json(q)), '[]'::json)::text FROM q"
        elif (head.startswith(("SELECT", "WITH")) and "pg_advisory" not in stmt
              and not head.startswith("SELECT PG_")):
            wrapped = f"SELECT COALESCE(json_agg(row_to_json(q)), '[]'::json)::text FROM ({stmt}) q"
        else:
            self._run(stmt)
            return _Cursor([])
        lines = self._run(wrapped)
        return _Cursor(json.loads("\n".join(lines)) if lines else [])

    def close(self):
        try:
            self.p.stdin.write("\\q\n")
            self.p.stdin.flush()
        except Exception:
            pass
        try:
            self.p.wait(timeout=5)
        except Exception:
            self.p.kill()
