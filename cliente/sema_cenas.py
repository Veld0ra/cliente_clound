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
LETRAS = {letra: desenho.split() for letra, desenho in {
    "0": "01110 10011 10101 11001 01110",
    "1": "010 110 010 010 111",
    "2": "11110 00001 01110 10000 11111",
    "3": "11110 00001 01110 00001 11110",
    "4": "10010 10010 11111 00010 00010",
    "5": "11111 10000 11110 00001 11110",
    "6": "01110 10000 11110 10001 01110",
    "7": "11111 00001 00010 00100 00100",
    "8": "01110 10001 01110 10001 01110",
    "9": "01110 10001 01111 00001 01110",
    "A": "01110 10001 11111 10001 10001",
    "B": "11110 10001 11110 10001 11110",
    "C": "01111 10000 10000 10000 01111",
    "D": "11110 10001 10001 10001 11110",
    "E": "11111 10000 11110 10000 11111",
    "F": "11111 10000 11110 10000 10000",
    "G": "01111 10000 10011 10001 01111",
    "H": "10001 10001 11111 10001 10001",
    "I": "111 010 010 010 111",
    "J": "00111 00010 00010 10010 01100",
    "K": "10001 10010 11100 10010 10001",
    "L": "10000 10000 10000 10000 11111",
    "M": "10001 11011 10101 10001 10001",
    "N": "10001 11001 10101 10011 10001",
    "O": "01110 10001 10001 10001 01110",
    "P": "11110 10001 11110 10000 10000",
    "Q": "01110 10001 10101 10010 01101",
    "R": "11110 10001 11110 10010 10001",
    "S": "01111 10000 01110 00001 11110",
    "T": "11111 00100 00100 00100 00100",
    "U": "10001 10001 10001 10001 01110",
    "V": "10001 10001 10001 01010 00100",
    "W": "10001 10001 10101 11011 10001",
    "X": "10001 01010 00100 01010 10001",
    "Y": "10001 01010 00100 00100 00100",
    "Z": "11111 00010 00100 01000 11111",
    "º": "111 101 111 000 111",
    "?": "1110 0001 0110 0000 0100",
    "-": "000 000 111 000 000",
    ".": "0 0 0 0 1",
    " ": "00 00 00 00 00",
}.items()}
# Acentos, desenhados uma linha acima da letra (a cedilha, embaixo).
ACENTOS = {"\u0301": "00010", "\u0300": "01000", "\u0302": "00100", "\u0303": "01010", "\u0327": "00100"}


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
    return sum(len(LETRAS[c][0]) + 1 for c in texto if c not in ACENTOS) - 1


def escrever(g: Grade, texto: str, x: int, y: int, tom) -> None:
    """tom pode ser um número ou uma função (x, y) -> número."""
    def pinta(px: int, py: int) -> None:
        ponto(g, px, py, tom(px, py) if callable(tom) else tom)

    anterior = x
    for c in texto:
        if c in ACENTOS:
            for k, p in enumerate(ACENTOS[c]):
                if p == "1":
                    pinta(anterior + k - (c == "\u0327"), y + (5 if c == "\u0327" else -1))
            continue
        for j, linha in enumerate(LETRAS[c]):
            for k, p in enumerate(linha):
                if p == "1":
                    pinta(x + k, y + j)
        anterior = x
        x += len(LETRAS[c][0]) + 1


def titulo(g: Grade, i: int, y: int) -> None:
    """3º CONGRESSO / UNISENAI SP, com um brilho passando."""
    larg = len(g[0])
    faixa = (i * 3) % (larg + 60) - 20
    for n, (texto, tom) in enumerate((("3º CONGRESSO", 5), ("UNISENAI SP", 4))):
        escrever(g, texto, (larg - largura(texto)) // 2, y + 7 * n,
                 lambda px, py, tom=tom: 7 if 0 <= px + py - 7 * n - faixa < 7 else tom)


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


# ----------------------------------------------------------------------
# Descanso
# ----------------------------------------------------------------------
def dormindo(i: int, larg: int, alt: int) -> Grade:
    """A SEMA dormindo: o rosto sobe e desce, a bolha enche e esvazia."""
    g = nova(larg, alt)
    e = max(1, min(larg // 36, alt // 20))  # tamanho de cada pixel do rosto
    ar = (1 - math.cos(i / 6)) / 2  # 0 = soltou o ar, 1 = encheu o peito
    cx = larg // 2 - 3 * e  # um pouco para a esquerda, por causa do zzz
    y = (alt - ALTURA_GATOS) // 2 - 3 * e - round(ar * e * 1.5)

    for x in (cx - 10 * e, cx + 3 * e):  # olhos fechados
        for dy, linha in enumerate(("#.....#", "##...##", ".#####.")):
            for dx, p in enumerate(linha):
                if p == "#":
                    bloco(g, x + dx * e, y + dy * e, e, e, 4)
    for dx, dy, n in ((-2, 6, 1), (-1, 7, 2), (1, 6, 1)):  # boca
        bloco(g, cx + dx * e, y + dy * e, n * e, e, 5)

    raio = e * (0.8 + 2.2 * ar)
    bx, by = round(cx + 3 * e + raio), y + 7 * e
    for py in range(int(by - raio) - 1, int(by + raio) + 2):
        for px in range(int(bx - raio) - 1, int(bx + raio) + 2):
            d = math.hypot(px - bx, py - by)
            if d < raio:
                ponto(g, px, py, 6 if d > raio - 1.2 else 1)
    bloco(g, int(bx + raio * 0.3), int(by - raio * 0.5), max(1, e // 2), max(1, e // 2), 7)

    for k in range(2):  # zz
        f = (i / 60 + k / 2) % 1
        t = 1 + int(f * e * 0.6)
        zx, zy = cx + int((11 + 8 * f) * e), int(y - f * (y - 2))
        for dy, linha in enumerate(LETRAS["Z"]):
            for dx, p in enumerate(linha):
                if p == "1":
                    bloco(g, zx + dx * t, zy + dy * t, t, t, 6 - int(f * 4))

    if alt >= 50:
        _por(g, _gato_deitado(i), larg // 2 - 27, alt, CINZA)
        _por(g, _gato_deitado(i + 6), larg // 2 + 5, alt, RAJADO, True)
    return g
