"""Configuração lida das variáveis de ambiente (no Render: Environment).

Nenhuma chave fica no código: tudo vem do ambiente.
"""

import os
from zoneinfo import ZoneInfo

FUSO = ZoneInfo("America/Sao_Paulo")


def _int(nome: str, padrao: int) -> int:
    try:
        return int(os.environ.get(nome, padrao))
    except ValueError:
        raise RuntimeError(f"{nome} precisa ser um número inteiro") from None


OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "").strip()
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
SEMA_API_KEY = os.environ.get("SEMA_API_KEY", "").strip()

MODELO = os.environ.get("SEMA_MODELO", "gpt-5-mini")
# Esforço de raciocínio do gpt-5-mini: minimal, low, medium ou high.
# "low" responde rápido e basta para conversa.
ESFORCO = os.environ.get("SEMA_ESFORCO", "low")

# Minutos sem mensagem até a sessão ser encerrada sozinha. Fica abaixo dos
# 15 minutos em que o plano grátis do Render põe o servidor para dormir.
INATIVIDADE_MIN = _int("SEMA_INATIVIDADE_MIN", 10)
# Quantas mensagens recentes vão para a IA a cada resposta.
MENSAGENS_NO_PROMPT = _int("SEMA_MENSAGENS_NO_PROMPT", 20)
# Quantos resumos de conversas anteriores vão para o prompt.
RESUMOS_NO_PROMPT = _int("SEMA_RESUMOS_NO_PROMPT", 5)
# Tamanho máximo de uma mensagem do usuário, em caracteres.
TEXTO_MAX = _int("SEMA_TEXTO_MAX", 4000)


def validar() -> None:
    """Falha ao subir o servidor se faltar alguma variável obrigatória."""
    faltando = [
        nome
        for nome, valor in (
            ("OPENAI_API_KEY", OPENAI_API_KEY),
            ("DATABASE_URL", DATABASE_URL),
            ("SEMA_API_KEY", SEMA_API_KEY),
        )
        if not valor
    ]
    if faltando:
        raise RuntimeError("Variáveis de ambiente faltando: " + ", ".join(faltando))
    if len(SEMA_API_KEY) < 24:
        raise RuntimeError("SEMA_API_KEY muito curta: use pelo menos 24 caracteres aleatórios")
