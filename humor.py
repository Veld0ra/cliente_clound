"""Expressão do rosto da SEMA: a IA marca o humor no começo da resposta."""

import re

HUMORES = ("neutra", "deboche", "riso", "brava", "triste", "surpresa")

INSTRUCOES = (
    "# Seu rosto\n\n"
    "Comece toda resposta com a sua expressão entre colchetes, uma destas: "
    + ", ".join(f"[{h}]" for h in HUMORES)
    + '. Use [riso] quando fizer uma piada e [triste] quando o assunto for sério. '
    'Exemplo: "[deboche] Tava ótimo. Aí você chegou." Nunca comente essa marcação.'
)

_MARCA = re.compile(r"^\s*\[(\w+)\]\s*")


def separar(texto: str) -> tuple[str, str]:
    """'[riso] Boa.' -> ('riso', 'Boa.')"""
    achado = _MARCA.match(texto)
    if achado and achado[1].lower() in HUMORES and texto[achado.end():].strip():
        return achado[1].lower(), texto[achado.end():].strip()
    return "neutra", texto
