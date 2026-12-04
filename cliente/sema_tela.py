"""Aparência do cliente: cores ANSI, símbolos, indicador de espera e textos.

Só biblioteca padrão. No console puro da Raspberry (TERM=linux, sem
interface gráfica) a fonte não tem todos os símbolos Unicode, então usa
versões ASCII. Defina NO_COLOR=1 para desligar as cores.
"""

from __future__ import annotations

import itertools
import os
import shutil
import sys
import textwrap
import threading
import time

COR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
CONSOLE_PURO = os.environ.get("TERM", "") in ("linux", "vt100", "vt220")


def _c(codigo: str):
    return (lambda t: f"\033[{codigo}m{t}\033[0m") if COR else (lambda t: t)


negrito = _c("1")
fraco = _c("2")
ciano = _c("1;36")
verde = _c("1;32")
amarelo = _c("1;33")
vermelho = _c("1;31")
magenta = _c("1;35")
azul = _c("1;34")

if CONSOLE_PURO:
    OK, ERRO, AVISO, SETA, PONTO = "+", "x", "!", ">", "-"
    QUADROS = ["[    ]", "[=   ]", "[==  ]", "[=== ]", "[ ===]", "[  ==]", "[   =]"]
else:
    OK, ERRO, AVISO, SETA, PONTO = "✓", "✗", "!", "›", "·"
    QUADROS = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]

LOGO = r"""
   ____  _____ __  __    _
  / ___|| ____|  \/  |  / \
  \___ \|  _| | |\/| | / _ \
   ___) | |___| |  | |/ ___ \
  |____/|_____|_|  |_/_/   \_\
"""


def largura() -> int:
    return max(40, min(shutil.get_terminal_size((80, 24)).columns, 100))


def limpar() -> None:
    if sys.stdout.isatty():
        sys.stdout.write("\033[2J\033[H")
        sys.stdout.flush()


def linha() -> None:
    print(fraco(("-" if CONSOLE_PURO else "─") * (largura() - 2)))


def titulo(texto: str) -> None:
    print()
    print(negrito(texto.upper()))
    linha()


def logo() -> None:
    print(ciano(LOGO))


def ok(texto: str) -> None:
    print(f"  {verde(OK)} {texto}")


def aviso(texto: str) -> None:
    print(f"  {amarelo(AVISO)} {texto}")


def erro(texto: str) -> None:
    print(f"  {vermelho(ERRO)} {texto}")


def info(texto: str) -> None:
    print(f"  {fraco(texto)}")


def opcao(tecla: str, texto: str, detalhe: str = "") -> None:
    extra = f"  {fraco(detalhe)}" if detalhe else ""
    print(f"  {ciano('[' + tecla + ']')} {texto}{extra}")


def fala_sema(texto: str) -> None:
    """Mostra a resposta da SEMA quebrada na largura da tela."""
    rotulo = "SEMA " + SETA + " "
    recuo = " " * len(rotulo)
    paragrafos = texto.strip().split("\n")
    saida = []
    for i, p in enumerate(paragrafos):
        if not p.strip():
            saida.append("")
            continue
        linhas = textwrap.wrap(p, width=largura() - len(rotulo) - 1) or [""]
        saida.extend(linhas)
    print()
    for i, l in enumerate(saida):
        prefixo = magenta(rotulo) if i == 0 else recuo
        print(prefixo + l)
    print()


def prompt_usuario() -> str:
    # Sequências \001 \002 avisam o readline que as cores não ocupam espaço.
    if COR:
        return "\001\033[1;32m\002você " + SETA + "\001\033[0m\002 "
    return "você " + SETA + " "


def perguntar(texto: str) -> str:
    rotulo = f"  {texto} " if not COR else f"  \001\033[1m\002{texto}\001\033[0m\002 "
    return input(rotulo).strip()


class Esperando:
    """Indicador animado enquanto espera o servidor.

    with Esperando("SEMA está pensando") as e:
        ...
        e.mensagem = "outra coisa"   # pode trocar o texto no meio
    """

    def __init__(self, mensagem: str):
        self.mensagem = mensagem
        self._parar = threading.Event()
        self._thread = threading.Thread(target=self._girar, daemon=True)
        self._animado = sys.stdout.isatty()

    def __enter__(self):
        if self._animado:
            sys.stdout.write("\033[?25l")  # esconde o cursor
            self._thread.start()
        else:
            print(f"  {self.mensagem}...")
        return self

    def __exit__(self, *exc):
        if self._animado:
            self._parar.set()
            self._thread.join()
            sys.stdout.write("\r\033[2K\033[?25h")
            sys.stdout.flush()
        return False

    def _girar(self):
        inicio = time.monotonic()
        for quadro in itertools.cycle(QUADROS):
            if self._parar.is_set():
                break
            segundos = int(time.monotonic() - inicio)
            tempo = f" {fraco(str(segundos) + 's')}" if segundos >= 3 else ""
            texto = f"\r\033[2K  {ciano(quadro)} {self.mensagem}{tempo}"
            sys.stdout.write(texto)
            sys.stdout.flush()
            self._parar.wait(0.12)
