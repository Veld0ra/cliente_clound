"""Chamada à OpenAI pela Responses API.

As instruções (personalidade + contexto) vão no parâmetro "instructions" e
a conversa vai em "input" como lista de mensagens {"role", "content"}.
"""

import json
import logging

import openai
from openai import OpenAI

import config

log = logging.getLogger("sema.llm")

_cliente: OpenAI | None = None


class ErroIA(Exception):
    """Falha ao falar com a OpenAI, já com o status HTTP a devolver."""

    def __init__(self, status: int, mensagem: str):
        super().__init__(mensagem)
        self.status = status
        self.mensagem = mensagem


def _cli() -> OpenAI:
    global _cliente
    if _cliente is None:
        _cliente = OpenAI(api_key=config.OPENAI_API_KEY, timeout=60, max_retries=2)
    return _cliente


def _chamar(instrucoes: str, mensagens, esforco: str | None, **extra) -> str:
    try:
        resposta = _cli().responses.create(
            model=config.MODELO,
            instructions=instrucoes,
            input=mensagens,
            reasoning={"effort": esforco or config.ESFORCO},
            # Não deixa a conversa guardada na OpenAI.
            store=False,
            **extra,
        )
    except openai.APITimeoutError:
        log.warning("OpenAI: tempo esgotado")
        raise ErroIA(504, "A IA demorou demais para responder. Tente de novo.") from None
    except openai.APIConnectionError:
        log.warning("OpenAI: falha de conexão")
        raise ErroIA(502, "Não consegui falar com a IA agora. Tente de novo.") from None
    except openai.RateLimitError:
        log.warning("OpenAI: limite de uso atingido")
        raise ErroIA(503, "Limite de uso da IA atingido. Tente daqui a pouco.") from None
    except openai.AuthenticationError:
        log.error("OpenAI: OPENAI_API_KEY recusada")
        raise ErroIA(502, "A IA recusou a chave configurada no servidor.") from None
    except openai.APIStatusError as e:
        log.warning("OpenAI: erro HTTP %s", e.status_code)
        raise ErroIA(502, "A IA respondeu com erro. Tente de novo.") from None

    texto = (resposta.output_text or "").strip()
    if not texto:
        log.warning("OpenAI: resposta sem texto (status=%s)", getattr(resposta, "status", "?"))
        raise ErroIA(502, "A IA não devolveu nenhuma resposta. Tente de novo.")
    return texto


def gerar(instrucoes: str, mensagens: list[dict], esforco: str | None = None) -> str:
    """Resposta da SEMA na conversa. Lança ErroIA se algo der errado."""
    return _chamar(instrucoes, mensagens, esforco)


def gerar_json(instrucoes: str, texto: str, nome: str, schema: dict,
               esforco: str | None = None) -> dict:
    """Resposta em JSON que segue o schema (Structured Outputs)."""
    bruto = _chamar(
        instrucoes,
        [{"role": "user", "content": texto}],
        esforco,
        text={"format": {"type": "json_schema", "name": nome, "schema": schema, "strict": True}},
    )
    try:
        return json.loads(bruto)
    except json.JSONDecodeError:
        log.warning("OpenAI: JSON inválido em %s", nome)
        raise ErroIA(502, "A IA devolveu um formato inválido.") from None
