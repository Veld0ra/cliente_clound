"""Pool de conexões com o Postgres (Neon).

Uso:
    from db import conexao

    with conexao() as conn:
        linhas = conn.execute("SELECT ...", (param,)).fetchall()

Ao sair do bloco "with", a transação é confirmada; se der exceção, é
desfeita e a conexão volta limpa para o pool. As linhas vêm como dict.
"""

import logging
import os
from contextlib import contextmanager
from pathlib import Path

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

log = logging.getLogger("sema.db")

_pool: ConnectionPool | None = None

SCHEMA_SQL = Path(__file__).parent / "sql" / "schema.sql"


def abrir_pool() -> None:
    """Abre o pool. Chamado uma vez quando o servidor sobe."""
    global _pool
    if _pool is not None:
        return

    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL não definida")

    _pool = ConnectionPool(
        conninfo=url,
        min_size=1,
        max_size=int(os.environ.get("DB_POOL_MAX", "5")),
        kwargs={"row_factory": dict_row},
        # O Neon derruba conexões paradas e "dorme" quando ninguém usa:
        # testa cada conexão antes de entregar e descarta as velhas.
        check=ConnectionPool.check_connection,
        max_idle=240,
        max_lifetime=1800,
        # Primeira conexão com o Neon acordando pode levar alguns segundos.
        timeout=20,
        name="sema",
        open=False,
    )
    _pool.open(wait=False)
    log.info("Pool de conexões aberto (máx. %s)", _pool.max_size)


def fechar_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


@contextmanager
def conexao():
    if _pool is None:
        raise RuntimeError("Pool não iniciado: chame abrir_pool() antes")
    with _pool.connection() as conn:
        yield conn


def aplicar_schema() -> None:
    """Cria as tabelas que faltarem (o schema.sql só cria o que não existe)."""
    with conexao() as conn:
        conn.execute(SCHEMA_SQL.read_text(encoding="utf-8"))
    log.info("Schema conferido")
