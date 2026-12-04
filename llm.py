"""Chamada à OpenAI pela Responses API.

As instruções (personalidade + contexto) vão no parâmetro "instructions" e
a conversa vai em "input" como lista de mensagens {"role", "content"}.
"""

import json
import logging

import openai
from openai import OpenAI

import config
import semap

log = logging.getLogger("sema.llm")

# Quantas vezes a IA pode pedir buscas antes de ser obrigada a responder.
MAX_RODADAS = 4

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


def _criar(instrucoes: str, mensagens, esforco: str | None, **extra):
    try:
        return _cli().responses.create(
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


def _texto(resposta) -> str:
    texto = (resposta.output_text or "").strip()
    if not texto:
        log.warning("OpenAI: resposta sem texto (status=%s)", getattr(resposta, "status", "?"))
        raise ErroIA(502, "A IA não devolveu nenhuma resposta. Tente de novo.")
    return texto


def conversar(instrucoes: str, mensagens: list[dict], esforco: str | None = None) -> str:
    """Resposta da SEMA na conversa, com as buscas do SEMAP à disposição da IA.

    Enquanto a IA pedir buscas, roda cada uma, devolve o resultado e chama de
    novo. Lança ErroIA se algo der errado.
    """
    instrucoes = f"{instrucoes}\n\n{semap.INSTRUCOES.strip()}"
    entrada = list(mensagens)
    for rodada in range(MAX_RODADAS + 1):
        resposta = _criar(
            instrucoes,
            entrada,
            esforco,
            tools=semap.FERRAMENTAS,
            tool_choice="none" if rodada == MAX_RODADAS else "auto",
            # Com store=False, o raciocínio precisa voltar junto na chamada seguinte.
            include=["reasoning.encrypted_content"],
        )
        pedidos = [item for item in resposta.output if item.type == "function_call"]
        if not pedidos:
            break
        entrada += resposta.output
        for pedido in pedidos:
            log.info("SEMAP: %s", pedido.name)
            entrada.append({
                "type": "function_call_output",
                "call_id": pedido.call_id,
                "output": semap.executar(pedido.name, pedido.arguments),
            })
    return _texto(resposta)


def gerar_json(instrucoes: str, texto: str, nome: str, schema: dict,
               esforco: str | None = None) -> dict:
    """Resposta em JSON que segue o schema (Structured Outputs)."""
    bruto = _texto(_criar(
        instrucoes,
        [{"role": "user", "content": texto}],
        esforco,
        text={"format": {"type": "json_schema", "name": nome, "schema": schema, "strict": True}},
    ))
    try:
        return json.loads(bruto)
    except json.JSONDecodeError:
        log.warning("OpenAI: JSON inválido em %s", nome)
        raise ErroIA(502, "A IA devolveu um formato inválido.") from None
