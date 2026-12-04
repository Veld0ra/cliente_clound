"""Montagem do contexto que vai no parâmetro "instructions".

O prompt leva: a personalidade (instrucoes.py), as características da SEMA
(memoria_base), a data e hora em São Paulo, o perfil de quem está
conversando e os resumos das últimas conversas. As mensagens recentes vão
separadas, como lista, no "input".
"""

import logging
import threading
import time
from datetime import datetime

import config
import humor
from db import conexao
from instrucoes import INSTRUCOES_SEMA

log = logging.getLogger("sema.memoria")

DIAS_DA_SEMANA = [
    "segunda-feira", "terça-feira", "quarta-feira", "quinta-feira",
    "sexta-feira", "sábado", "domingo",
]

# memoria_base muda raramente: guarda por alguns minutos para não consultar
# o banco a cada mensagem (e edições no banco aparecem sem reiniciar).
_BASE_TTL = 300
_base_texto = ""
_base_lida_em = 0.0
_base_trava = threading.Lock()


def memoria_base() -> str:
    global _base_texto, _base_lida_em
    with _base_trava:
        if _base_texto and time.monotonic() - _base_lida_em < _BASE_TTL:
            return _base_texto
        try:
            with conexao() as conn:
                linhas = conn.execute(
                    "SELECT chave, valor FROM memoria_base ORDER BY ordem, chave"
                ).fetchall()
        except Exception:
            log.exception("Não consegui ler memoria_base; usando a última versão")
            return _base_texto
        _base_texto = "\n".join(f"- {l['chave']}: {l['valor']}" for l in linhas)
        _base_lida_em = time.monotonic()
        return _base_texto


def agora() -> datetime:
    return datetime.now(config.FUSO)


def carregar_fatos(usuario_id: int) -> list[str]:
    with conexao() as conn:
        linhas = conn.execute(
            "SELECT fato FROM usuario_fatos WHERE usuario_id = %s ORDER BY id",
            (usuario_id,),
        ).fetchall()
    return [l["fato"] for l in linhas]


def carregar_resumos(usuario_id: int) -> list[dict]:
    """Últimos resumos do diário, do mais antigo para o mais recente."""
    with conexao() as conn:
        linhas = conn.execute(
            """
            SELECT data, conteudo FROM memoria_diario_v2
            WHERE usuario_id = %s
            ORDER BY criado_em DESC
            LIMIT %s
            """,
            (usuario_id, config.RESUMOS_NO_PROMPT),
        ).fetchall()
    return list(reversed(linhas))


def montar_instrucoes(sessao) -> str:
    momento = agora()
    partes = [
        INSTRUCOES_SEMA.strip(),
        "# Quem você é\n\nVocê é a SEMA.\n" + memoria_base(),
        (
            "# Agora\n\n"
            f"{DIAS_DA_SEMANA[momento.weekday()]}, {momento:%d/%m/%Y}, "
            f"{momento:%H:%M} (horário de Brasília). Local: São Paulo, Brasil."
        ),
    ]

    if sessao.tipo == "visitante":
        partes.append(
            "# Com quem você está falando\n\n"
            "Um visitante não identificado. Você não o conhece e nada desta "
            "conversa será lembrado depois que ela terminar."
        )
    else:
        perfil = [f"Nome: {sessao.nome}"]
        if sessao.pronome:
            perfil.append(f"Pronome: {sessao.pronome}")
        if sessao.memoria:
            perfil.append(f"O que a pessoa contou sobre si no cadastro: {sessao.memoria}")
        if sessao.fatos:
            perfil.append(
                "O que você já sabe sobre essa pessoa:\n"
                + "\n".join(f"- {f}" for f in sessao.fatos)
            )
        partes.append("# Com quem você está falando\n\n" + "\n".join(perfil))

        if sessao.resumos:
            partes.append(
                "# Conversas anteriores com essa pessoa (resumos, da mais antiga "
                "para a mais recente)\n\n"
                + "\n".join(f"- {r['data']:%d/%m/%Y}: {r['conteudo']}" for r in sessao.resumos)
                + "\n\nUse isso como lembrança natural; não recite os resumos."
            )
        else:
            partes.append("Esta é a primeira conversa registrada com essa pessoa.")

    partes.append(humor.INSTRUCOES)
    return "\n\n".join(partes)
