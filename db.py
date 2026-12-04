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

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

log = logging.getLogger("sema.db")

_pool: ConnectionPool | None = None

SCHEMA_SQL = Path(__file__).parent / "sql" / "schema.sql"


def _usa_pgbouncer(url: str) -> bool:
    """Endereço do Neon com "-pooler" passa pelo PgBouncer (modo transação)."""
    try:
        return "-pooler" in (conninfo_to_dict(url).get("host") or "")
    except psycopg.ProgrammingError:
        return "-pooler" in url


def abrir_pool() -> None:
    """Abre o pool. Chamado uma vez quando o servidor sobe."""
    global _pool
    if _pool is not None:
        return

    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL não definida")

    kwargs = {"row_factory": dict_row}
    if _usa_pgbouncer(url):
        # Pelo PgBouncer do Neon cada transação pode cair numa conexão
        # diferente do Postgres: sem prepared statements guardados.
        kwargs["prepare_threshold"] = None

    _pool = ConnectionPool(
        conninfo=url,
        min_size=1,
        max_size=int(os.environ.get("DB_POOL_MAX", "5")),
        kwargs=kwargs,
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
    log.info(
        "Pool de conexões aberto (máx. %s, %s)",
        _pool.max_size, "pooler do Neon" if "prepare_threshold" in kwargs else "conexão direta",
    )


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
    """Cria as tabelas que faltarem (o schema.sql só cria o que não existe).

    Mudança de schema vai pela conexão direta quando ela existe
    (DATABASE_URL_UNPOOLED, como o `neon env pull` grava); senão, pelo pool.
    """
    sql = SCHEMA_SQL.read_text(encoding="utf-8")
    direta = os.environ.get("DATABASE_URL_UNPOOLED", "").strip()
    if direta:
        with psycopg.connect(direta, connect_timeout=20) as conn:
            conn.execute(sql)
    else:
        with conexao() as conn:
            conn.execute(sql)
    log.info("Schema conferido")
