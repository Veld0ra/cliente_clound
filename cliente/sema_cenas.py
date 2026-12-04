"""Desenhos animados da tela inicial, em pixels.

Cada desenho recebe o número do quadro e o tamanho e devolve uma grade de números:
0 é o fundo e 1 a 7 são os tons de azul de sema_tela.AZUIS.
"""

from __future__ import annotations

import math
import random

Grade = "list[list[int]]"

# ----------------------------------------------------------------------
# Letras em pixels
# ----------------------------------------------------------------------
LETRAS = {
    "A": ("01110", "10001", "11111", "10001", "10001"),
    "C": ("01111", "10000", "10000", "10000", "01111"),
    "E": ("11111", "10000", "11110", "10000", "11111"),
    "G": ("01111", "10000", "10011", "10001", "01111"),
    "I": ("111", "010", "010", "010", "111"),
    "N": ("10001", "11001", "10101", "10011", "10001"),
    "O": ("01110", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "11110", "10000", "10000"),
    "R": ("11110", "10001", "11110", "10010", "10001"),
    "S": ("01111", "10000", "01110", "00001", "11110"),
    "U": ("10001", "10001", "10001", "10001", "01110"),
    "3": ("11110", "00001", "01110", "00001", "11110"),
    "º": ("111", "101", "111", "000", "111"),
    " ": ("00", "00", "00", "00", "00"),
}


def nova(larg: int, alt: int) -> Grade:
    return [[0] * larg for _ in range(alt)]


def ponto(g: Grade, x: int, y: int, tom: int) -> None:
    if 0 <= y < len(g) and 0 <= x < len(g[0]):
        g[y][x] = tom


def bloco(g: Grade, x: int, y: int, larg: int, alt: int, tom: int) -> None:
    for j in range(y, y + alt):
        for i in range(x, x + larg):
            ponto(g, i, j, tom)


def largura(texto: str) -> int:
    return sum(len(LETRAS[c][0]) + 1 for c in texto) - 1


def titulo(g: Grade, i: int, y: int) -> None:
    """3º CONGRESSO / UNISENAI SP, com um brilho passando."""
    larg = len(g[0])
    faixa = (i * 3) % (larg + 60) - 20
    for texto, tom in (("3º CONGRESSO", 5), ("UNISENAI SP", 4)):
        x = (larg - largura(texto)) // 2
        for c in texto:
            for j, linha in enumerate(LETRAS[c]):
                for k, p in enumerate(linha):
                    if p == "1":
                        ponto(g, x + k, y + j, 7 if 0 <= x + k + y + j - faixa < 7 else tom)
            x += len(LETRAS[c][0]) + 1
        y += 7


# ----------------------------------------------------------------------
# Gatinhos do SENAI
# c pelo, x listra, w testa, b branco, e olho, n nariz
# ----------------------------------------------------------------------
CINZA = {"c": 3, "x": 3, "w": 7, "b": 7, "e": 6, "n": 4}
RAJADO = {"c": 5, "x": 2, "w": 2, "b": 6, "e": 1, "n": 2}

CABECA = ("c.......c", "cc.....cc", "ccxcxcxcc", "cccxwxccc", "ceecwceec", "ccbbnbbcc", ".cbbbbbc.")
RABO = (("c....", "cc...", ".cc..", "..c..", "..ccc"), (".....", "..c..", ".cc..", ".c...", "..ccc"))
PERNAS = (
    ("...cc.cc...bb.bb......", "...bb.bb...bb.bb......"),
    ("..cc...cc.bb...bb.....", "..bb...bb.bb...bb....."),
    ("...cc.cc...bb.bb......", "...bb.bb...bb.bb......"),
    ("....ccc.....bbb.......", "....bbb.....bbb......."),
)


def _gato_andando(i: int) -> list[str]:
    rabo = RABO[i // 3 % 2]
    corpo = ["." * 8] * 4 + ["cxccxccx"]
    linhas = [r + c + h for r, c, h in zip(rabo, corpo, CABECA)]
    linhas += ["...cxccxccxcc" + CABECA[5], "...cxccxccxccc" + CABECA[6][1:],
               "...cxccxccxccbbbb.....", "....cccccccbbbbbb....."]
    return linhas + list(PERNAS[i % 4])


def _gato_sentado(i: int, pata: bool = False) -> list[str]:
    cabeca = list(CABECA)
    if i % 22 in (0, 1):
        cabeca[4] = "cxxcwcxxc"  # pisca
    rabo = ("....", "...c", "cccc") if i // 4 % 2 else ("...c", "..cc", "ccc.")
    corpo = [".cbbbbbc.....", "ccbbbbbcc" + rabo[0], "xcbbbbbcx" + rabo[1], "ccbbbbbcc" + rabo[2],
             ".bbb.bbb....."]
    if pata:  # bate na bolinha
        corpo[0], corpo[1] = ".cbbbbbbbbb..", "ccbbbbbcc" + rabo[0]
    return [l.ljust(13, ".") for l in cabeca] + [l[:13] for l in corpo]


def _gato_deitado(i: int) -> list[str]:
    cabeca = list(CABECA)
    cabeca[4] = "cxxcwcxxc"  # dormindo
    sobe = "....." + ("ccccccc." if i // 6 % 2 else "........")
    return ["............." + cabeca[0], "............." + cabeca[1], "............." + cabeca[2],
            sobe + cabeca[3], "...cxccxccxcc" + cabeca[4], "..ccxccxccxcc" + cabeca[5],
            "c.ccxccxccxccc" + cabeca[6][1:], "ccccccccccccbbbbbbbb.."]


def _por(g: Grade, desenho: list[str], x: int, chao: int, cores: dict, espelho: bool = False) -> None:
    y = chao - len(desenho)
    for j, linha in enumerate(desenho):
        for k, p in enumerate(linha[::-1] if espelho else linha):
            if p != ".":
                ponto(g, x + k, y + j, cores[p])


ALTURA_GATOS = 14


def gatos(i: int, larg: int) -> Grade:
    """Entram atrás da bolinha, brincam, tiram um cochilo e vão embora."""
    g = nova(larg, ALTURA_GATOS)
    chao = ALTURA_GATOS
    meio = larg // 2
    anda = (meio + 40) // 2  # quadros para chegar ao meio, 2 pixels por vez
    brinca, dorme = 96, 50
    i %= anda * 2 + brinca + dorme + 10

    def bola(x: float, altura: float = 0) -> None:
        x, y = int(x), chao - 3 - int(altura)
        bloco(g, x, y, 3, 3, 4)
        ponto(g, x + (0, 2, 2, 0)[i % 4], y + (0, 0, 2, 2)[i % 4], 7)  # brilho girando

    if i < anda or i >= anda + brinca + dorme:  # andando
        fora = i >= anda + brinca + dorme
        x = (i - anda) * 2 if not fora else (i - anda - brinca - dorme) * 2
        _por(g, _gato_andando(i), meio - 32 + x, chao, CINZA)
        _por(g, _gato_andando(i + 2), meio + 6 + x, chao, RAJADO)
        bola(meio + 34 + x, abs(math.sin(i / 3)) * 5)
    elif i < anda + brinca:  # bolinha de um para o outro
        t = i - anda
        ida, passo = (t // 12) % 2 == 0, t % 12
        pulo = 1 if passo < 3 else 0
        _por(g, _gato_sentado(t, ida and passo < 3), meio - 27, chao - (pulo if ida else 0), CINZA)
        _por(g, _gato_sentado(t + 9, not ida and passo < 3), meio + 14, chao - (0 if ida else pulo),
             RAJADO, True)
        f = passo / 11
        bola(meio - 15 + (f if ida else 1 - f) * 25, math.sin(f * math.pi) * 9)
    else:  # cochilo
        t = i - anda - brinca
        _por(g, _gato_sentado(t), meio - 27, chao, CINZA)
        _por(g, _gato_deitado(t), meio + 6, chao, RAJADO)
        bola(meio - 6)
        for k in range(2):  # zzz
            a = (t // 3 + k * 5) % 10
            bx, by = meio + 30 + a, 5 - a
            for dy, linha in enumerate(("1111", "0010", "0100", "1111")):
                for dx, p in enumerate(linha):
                    if p == "1":
                        ponto(g, bx + dx + 1, by + dy, 5)
    return g


# ----------------------------------------------------------------------
# Decoração do quadro do menu
# ----------------------------------------------------------------------
def circuito(i: int, larg: int, alt: int) -> Grade:
    """Placa de circuito com pulsos de luz chegando ao chip do congresso."""
    g = nova(larg, alt)
    cw, ch = largura("3º CONGRESSO") + 8, 17
    cx, cy = (larg - cw) // 2, (alt - ch) // 2
    sorteio = random.Random(7)
    for n in range(0, ch - 2, 3):
        for lado in (0, 1):
            y, x = cy + 1 + n, cx - 1 if not lado else cx + cw
            dx = -1 if not lado else 1
            curva, desvio = sorteio.randint(5, 18), (n - ch // 2) // 2
            fim = sorteio.randint(0, 9)
            caminho = []
            while 0 <= x < larg and len(caminho) < cx - fim:
                caminho.append((x, y))
                if curva <= len(caminho) < curva + abs(desvio):
                    y += 1 if desvio > 0 else -1
                x += dx
            for px, py in caminho:
                ponto(g, px, py, 2)
            if caminho:
                fx, fy = caminho[-1]
                bloco(g, fx - 1, fy - 1, 3, 3, 3)
                pulso = len(caminho) - (i * 2 + sorteio.randint(0, 60)) % (len(caminho) + 25)
                for k in range(5):
                    if 0 <= pulso + k < len(caminho):
                        px, py = caminho[pulso + k]
                        ponto(g, px, py, (7, 6, 5, 4, 3)[k])
    bloco(g, cx, cy, cw, ch, 3)
    bloco(g, cx + 1, cy + 1, cw - 2, ch - 2, 1)
    t = nova(cw, ch)
    titulo(t, i, 2)
    for y, linha in enumerate(t):
        for x, tom in enumerate(linha):
            if tom:
                ponto(g, cx + x, cy + y, tom)
    return g
