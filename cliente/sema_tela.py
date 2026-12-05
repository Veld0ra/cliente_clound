"""Aparência do cliente, toda em azul e em tela cheia.

* Tela inicial ("holograma"): logo, menu e sugestões de perguntas.
* Conversa: o quadro em tela cheia. Com /rosto, o rosto da SEMA aparece em cima
  e muda de expressão.

Só biblioteca padrão. As figuras são espaços com cor de fundo, que funcionam
em qualquer fonte, inclusive no console puro da Raspberry (TERM=linux).
"""

from __future__ import annotations

import ctypes
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
from itertools import groupby
from pathlib import Path

import sema_cenas as cenas

CONSOLE = os.environ.get("TERM") == "linux"

# Do mais escuro (0, o fundo) ao branco (7).
AZUIS = ("020817", "0d2f78", "1452cc", "1f74f5", "419dff", "7cc8ff", "b8e6ff", "ffffff")

SUGESTOES = ("Salas do SENAI", "Professores", "Horários", "Arduino e CLP", "Sensores", "Robótica")

# Cada letra do logo, em "pixels".
LETRAS = {
    "S": ("11111", "10000", "11111", "00001", "11111"),
    "E": ("11111", "10000", "11110", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10001", "10001"),
    "A": ("01110", "10001", "11111", "10001", "10001"),
}

# ----------------------------------------------------------------------
# Rosto: "#" olho, "o" pupila, "=" sobrancelha, "m" boca
# ----------------------------------------------------------------------
OLHOS = {
    "aberto": ("       ", " ##### ", "###oo##", "###oo##", " ##### "),
    "meio": (" ======", "       ", "#######", "###oo##", " ##### "),
    "feliz": ("       ", "  ###  ", " ## ## ", "##   ##", "       "),
    "fechado": ("       ", "       ", "       ", "#######", "       "),
    "grande": ("       ", "#######", "##ooo##", "##ooo##", "#######"),
    "cima": ("       ", " ##oo# ", "###oo##", "#######", " ##### "),
    "bravo": ("===    ", "  ==== ", "####   ", "###oo##", " ##### "),
    "triste": ("    ===", " ====  ", "   ####", "##oo###", " ##### "),
}
BOCAS = {
    "reta": ("          ", " mmmmmmmm "),
    "deboche": ("      mm  ", " mmmmm    "),
    "riso": ("mmmmmmmmmm", "  mmmmmm  "),
    "triste": ("  mmmmmm  ", "mm      mm"),
    "redonda": ("   mmmm   ", "   mmmm   "),
    "falando": ("  mmmmmm  ", "  mmmmmm  "),
}
# humor: (olho esquerdo, olho direito, boca)
ROSTOS = {
    "neutra": ("aberto", "aberto", "reta"),
    "deboche": ("aberto", "meio", "deboche"),
    "riso": ("feliz", "feliz", "riso"),
    "brava": ("bravo", "bravo", "reta"),
    "triste": ("triste", "triste", "triste"),
    "surpresa": ("grande", "grande", "redonda"),
    "pensando": ("cima", "cima", "reta"),
    "piscando": ("fechado", "fechado", "reta"),
}
COR_PIXEL = {"#": 4, "o": 7, "=": 3, "m": 5}


def desenho_rosto(humor: str, falando: bool = False, piscando: bool = False) -> list[str]:
    """As 7 linhas do rosto, com 26 pixels de largura."""
    esq, dire, boca = ROSTOS.get(humor, ROSTOS["neutra"])
    if piscando:
        esq = dire = "fechado"
    olho_dir = OLHOS[dire]
    if dire in ("bravo", "triste"):  # o lado direito é espelhado
        olho_dir = tuple(l[::-1] for l in olho_dir)
    linhas = [f"  {a}        {b}  " for a, b in zip(OLHOS[esq], olho_dir)]
    linhas += [f"        {b}        " for b in BOCAS["falando" if falando else boca]]
    return linhas


# ----------------------------------------------------------------------
# Terminal: pixels, cores e posição
# ----------------------------------------------------------------------
class _Fonte(ctypes.Structure):  # struct console_font_op do Linux
    _fields_ = [("op", ctypes.c_uint), ("flags", ctypes.c_uint), ("width", ctypes.c_uint),
                ("height", ctypes.c_uint), ("charcount", ctypes.c_uint), ("data", ctypes.c_void_p)]


KDFONTOP, GRAVAR, LER = 0x4B72, 0, 1
METADE = "▀"  # metade de cima na cor da letra, metade de baixo na cor do fundo
FONTES = {8: "16", 10: "20x10", 12: "24x12", 14: "28x14", 16: "32x16"}  # largura: nome
COLUNAS = 125  # no máximo quantas letras por linha
_trocou = False
_original = os.path.join(tempfile.gettempdir(), f"sema-fonte-{os.getpid()}.psf")


def _setfont(*args: str) -> bool:
    try:
        return subprocess.run(["setfont", *args], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


class Monitor:
    """Pinta os desenhos direto no monitor da Raspberry.

    Assim eles têm pixels pequenos mesmo com a letra grande: cada letra ocupa
    2 por 4 pixels de desenho.
    """

    def __init__(self, letra: int, pasta: str = "/sys/class/graphics/fb0", tela: str = "/dev/fb0"):
        def info(nome: str) -> str:
            return Path(pasta, nome).read_text().strip()

        self.linha = int(info("stride"))
        self.altura = int(info("virtual_size").split(",")[1])
        self.letra = letra  # largura; a altura é o dobro
        self.px = letra // 2
        self.bytes = int(info("bits_per_pixel")) // 8
        if self.bytes not in (2, 4):
            raise ValueError("formato de tela desconhecido")
        self.cores = []
        for r, g, b in map(bytes.fromhex, AZUIS):
            cor16 = (r >> 3 << 11 | g >> 2 << 5 | b >> 3).to_bytes(2, "little")
            self.cores.append((cor16 if self.bytes == 2 else bytes((b, g, r, 255))) * self.px)
        self.arq = open(tela, "r+b", buffering=0)
        self.apagar()  # se não der para pintar, descobre aqui

    def pintar(self, g, linha: int, coluna: int, antes: dict) -> None:
        topo = (linha - 1) * self.letra * 2
        esq = (coluna - 1) * self.letra * self.bytes
        for n, tons in enumerate(g):
            if antes.get((linha, n)) == tons:
                continue
            antes[linha, n] = tons
            faixa = b"".join([self.cores[t] for t in tons])
            for y in range(topo + n * self.px, min(topo + (n + 1) * self.px, self.altura)):
                self.arq.seek(y * self.linha + esq)
                self.arq.write(faixa)

    def apagar(self) -> None:
        self.arq.seek(0)
        fundo = self.cores[0][:self.bytes] * (self.linha // self.bytes)
        for _ in range(self.altura):
            self.arq.write(fundo)


_monitor: "Monitor | None" = None


def _escala() -> tuple[int, int]:
    """Quantos pixels de desenho cabem em cada letra (largura, altura)."""
    return (2, 4) if _monitor else (1, 2)


def _usar_fonte() -> None:
    """Letra grande no console da Raspberry."""
    global _trocou, _monitor
    if _trocou:
        return
    _trocou = True
    _setfont("-O", _original)  # guarda a letra de antes, para devolver ao sair
    try:
        tela = int(Path("/sys/class/graphics/fb0/virtual_size").read_text().split(",")[0])
    except (OSError, ValueError):
        tela = 1920
    for larg, fonte in FONTES.items():
        if tela // larg <= COLUNAS and _setfont(f"Lat15-TerminusBold{fonte}"):
            try:
                _monitor = Monitor(larg)
            except (OSError, ValueError):
                pass  # sem acesso: desenha com letras mesmo
            break
    _criar_metade()


def _criar_metade() -> None:
    """A letra da Raspberry não tem "▀": redesenha o "█" dela como "▀"."""
    global METADE
    METADE = ""  # se não der, cada linha de texto mostra um pixel só
    try:
        import fcntl

        dados = ctypes.create_string_buffer(65536)
        f = _Fonte(LER, 0, 32, 32, 512, ctypes.addressof(dados))
        fcntl.ioctl(sys.stdin.fileno(), KDFONTOP, f)
        tam = (f.width + 7) // 8  # bytes por linha
        letra = 32 * tam  # o Linux reserva 32 linhas para cada letra
        cheia = (((1 << f.width) - 1) << (tam * 8 - f.width)).to_bytes(tam, "big") * f.height
        bruto = dados.raw
        for n in range(0, f.charcount * letra, letra):
            if bruto[n:n + len(cheia)] == cheia:
                meio = f.height // 2 * tam
                dados[n + meio:n + letra] = bytes(letra - meio)
                f.op, f.flags, f.data = GRAVAR, 0, ctypes.addressof(dados)
                fcntl.ioctl(sys.stdin.fileno(), KDFONTOP, f)
                METADE = "█"
                return
    except (ImportError, OSError, ValueError):
        pass


def tamanho() -> tuple[int, int]:
    """(colunas, linhas)"""
    t = shutil.get_terminal_size((80, 24))
    return max(30, t.columns), max(14, t.lines)


def cor(letra: int, fundo: int = 0, forte: bool = False) -> str:
    peso = "1;" if forte else ""
    if CONSOLE:  # usa a paleta azul definida em iniciar()
        return f"\033[0;{peso}{30 + letra};{40 + fundo}m"
    r, g, b = bytes.fromhex(AZUIS[letra])
    fr, fg, fb = bytes.fromhex(AZUIS[fundo])
    return f"\033[0;{peso}38;2;{r};{g};{b};48;2;{fr};{fg};{fb}m"


def _em(linha: int, coluna: int = 1) -> str:
    return f"\033[{linha};{coluna}H"


def _escrever(*partes: str) -> None:
    sys.stdout.write("".join(partes))
    sys.stdout.flush()


def _limpar() -> None:
    if _monitor:
        _monitor.apagar()
    _escrever(cor(7), "\033[2J", _em(1))


def iniciar() -> None:
    if CONSOLE:
        _usar_fonte()
        # Troca as 16 cores do console pelos tons de azul.
        _escrever(*(f"\033]P{i:x}{AZUIS[i % 8]}" for i in range(16)))
    _limpar()


def restaurar() -> None:
    """Devolve o terminal ao normal, com a fonte e as cores de antes."""
    global _trocou, _monitor
    if _monitor:
        _monitor.apagar()
        _monitor.arq.close()
        _monitor = None
    if _trocou:
        _setfont(_original)
        Path(_original).unlink(missing_ok=True)
        _trocou = False
    _escrever("\033]R" if CONSOLE else "", "\033[0m\033[2J\033[H\033[?25h")


def _so_texto(texto: str) -> str:
    """Tira emojis e símbolos que desalinham ou não existem na fonte."""
    texto = texto.translate({0x2014: "-", 0x2013: "-", 0x2026: "...", 0x2018: "'",
                             0x2019: "'", 0x201C: '"', 0x201D: '"', 0x2022: "-", 0x2192: ">"})
    return "".join(c for c in texto if c == "\n" or " " <= c < "ɐ")


# ----------------------------------------------------------------------
# Peças das telas
# ----------------------------------------------------------------------
def _pixels(linha: str, px: int, cores) -> str:
    """Linha de pixels (espaço = vazio) no centro da tela, de ponta a ponta."""
    colunas, _ = tamanho()
    margem = " " * max(0, (colunas - len(linha) * px) // 2)
    corpo = "".join(cor(7, 0 if p == " " else cores(p)) + " " * (px * len(list(g)))
                    for p, g in groupby(linha))
    return cor(7) + margem + corpo + cor(7)


def _grade(g, linha: int, coluna: int, antes: dict) -> str:
    """Desenha uma grade de sema_cenas, só onde mudou."""
    if _monitor:
        _monitor.pintar(g, linha, coluna, antes)
        return ""
    partes = []
    for n, (cima, baixo) in enumerate(zip(g[::2], g[1::2])):
        texto = ""
        for (a, b), iguais in groupby(zip(cima, baixo)):
            q = len(list(iguais))
            if a == b or not METADE:
                texto += cor(7, b or a) + " " * q
            else:
                texto += cor(a, b) + METADE * q
        if antes.get(linha + n) != texto:
            antes[linha + n] = texto
            partes += [_em(linha + n, coluna), texto]
    return "".join(partes)


def _caixa(topo: int, esq: int, altura: int, larg: int, tom: int, nome: str = "") -> None:
    titulo = f" {nome} " if nome else ""
    partes = [_em(topo, esq), cor(tom), "┌─", cor(7, 0, True), titulo, cor(tom),
              "─" * (larg - 3 - len(titulo)), "┐"]
    for i in range(1, altura - 1):
        partes += [_em(topo + i, esq), "│", " " * (larg - 2), "│"]
    partes += [_em(topo + altura - 1, esq), "└" + "─" * (larg - 2) + "┘"]
    _escrever(*partes)


def ler(animacao=None) -> str:
    """Lê uma linha na caixa de baixo.

    animacao(i) devolve o texto do quadro i ("" = nada muda), desenhado a cada
    0,15s enquanto a pessoa digita, sem tirar o cursor do lugar.
    """
    colunas, linhas = tamanho()
    _caixa(linhas - 2, 1, 3, colunas, 4)
    _escrever(_em(linhas - 1), "\033[?25h")
    # \001 e \002 avisam o readline que as cores não ocupam espaço.
    parar = threading.Event()

    def animar() -> None:
        i = 0
        while not parar.wait(0.15):
            quadro = animacao(i)
            if i == 0:  # ao trocar a letra, o readline apaga a borda da caixa
                quadro += _em(linhas - 1, colunas) + cor(4) + "│"
            if quadro:
                _escrever("\0337\033[?25l" + quadro + "\0338\033[?25h")
            i += 1

    thread = threading.Thread(target=animar, daemon=True) if animacao else None
    if thread:
        thread.start()
    try:
        return input(f"\001{cor(4)}\002│ \001{cor(5, 0, True)}\002> \001{cor(7, 0, True)}\002").strip()
    finally:
        parar.set()
        if thread:
            thread.join()


def tela_inicial(titulo: str, itens=(), aviso: str = ""):
    """Holograma: logo em degradê, menu e sugestões de perguntas.

    Em tela grande tem os gatinhos em cima do menu e o circuito do congresso dentro
    dele. Devolve essa animação, para passar ao ler() (None se não couber).
    """
    _limpar()
    colunas, linhas = tamanho()
    base = len("SEMA") * 5 + 3
    for px, py, minimo in ((4, 2, 37), (2, 1, 15), (1, 1, 0)):
        if base * px + 2 <= colunas and linhas >= minimo:
            break
    y = 2
    for i in range(5):
        pixels = "0".join(LETRAS[letra][i] for letra in "SEMA").replace("0", " ")
        for _ in range(py):
            _escrever(_em(y), _pixels(pixels, px, lambda p: 6 - i))
            y += 1
    y += 1
    gatos = y if linhas >= 32 else 0  # linha onde começam, em cima do menu
    ex, ey = _escala()
    if gatos:
        alt_gatos = -(-cenas.ALTURA_GATOS // ey)
        sobra = alt_gatos * ey - cenas.ALTURA_GATOS  # pixels vazios em cima deles
        y += alt_gatos

    altura = linhas - 2 - y
    lateral = 22 if colunas >= 70 else 0
    larg = colunas - lateral - (1 if lateral else 0)
    _caixa(y, 1, altura, larg, 4, titulo)
    if lateral:
        _caixa(y, larg + 2, altura, lateral, 2, "PERGUNTE SOBRE")
        for i, s in enumerate(SUGESTOES[: altura - 3]):
            _escrever(_em(y + 2 + i, larg + 4), cor(5), "· ", s)

    # Listas compridas (muitos usuários) ocupam até 3 colunas.
    cabem = max(1, altura - (4 if aviso else 3))
    folga = 2 if altura >= 18 and len(itens) < cabem else 1
    grupos = min(3, max(1, -(-len(itens) // cabem)))
    largo = (larg - 4) // grupos
    for i, (tecla, texto) in enumerate(itens[: cabem * grupos]):
        marca = f" {tecla} " if tecla else ""
        texto = _so_texto(texto)[: max(1, largo - len(marca) - 2)]
        _escrever(_em(y + folga + i % cabem,
                      3 + (i // cabem) * largo),
                  cor(7, 2, True), marca, cor(7, 0, True), " " if marca else "", texto)
    if aviso:
        _escrever(_em(y + altura - 2, 3), cor(5), _so_texto(aviso)[: larg - 4])

    # O circuito fica entre os itens e o aviso.
    placa = y + folga + 1 + min(len(itens), cabem)
    alt_placa = y + altura - 2 - placa
    com_placa = larg * ex >= 90 and alt_placa * ey >= 18
    if not (gatos or com_placa):
        return None
    antes: dict = {}

    def quadro(i: int) -> str:
        texto = ""
        if gatos:
            vazias = [[0] * (colunas * ex)] * sobra
            texto = _grade(vazias + cenas.gatos(i, colunas * ex), gatos, 1, antes)
        if com_placa:
            texto += _grade(cenas.circuito(i, (larg - 4) * ex, alt_placa * ey), placa, 3, antes)
        return texto

    _escrever(quadro(0))
    return quadro


def dormir() -> None:
    """A SEMA dorme até alguém apertar uma tecla."""
    import select
    import termios
    import tty

    _limpar()
    colunas, linhas = tamanho()
    aviso = "Aperte qualquer tecla para me acordar"
    _escrever("\033[?25l", _em(linhas - 1, (colunas - len(aviso)) // 2 + 1), cor(5), aviso)
    entrada = sys.stdin.fileno()
    modo = termios.tcgetattr(entrada)
    antes: dict = {}
    ex, ey = _escala()
    i = 0
    tty.setcbreak(entrada)
    try:
        while not select.select([entrada], [], [], 0.15)[0]:
            _escrever(_grade(cenas.dormindo(i, colunas * ex, (linhas - 3) * ey), 1, 1, antes))
            i += 1
    finally:
        termios.tcsetattr(entrada, termios.TCSAFLUSH, modo)  # esquece a tecla apertada
        _escrever("\033[?25h")


# ----------------------------------------------------------------------
# Conversa
# ----------------------------------------------------------------------
class TelaConversa:
    def __init__(self, nome: str):
        self.nome = nome
        self.humor = "neutra"
        self.com_rosto = False
        self.falas: list[tuple[str, str]] = []

    def _medidas(self):
        colunas, linhas = tamanho()
        px, py = (4, 2) if colunas >= 106 and linhas >= 34 else (2, 1) if colunas >= 54 else (1, 1)
        topo_caixa = 7 * py + (2 if linhas >= 20 else 1) if self.com_rosto else 1
        return colunas, linhas, px, py, topo_caixa

    def _pintar(self, desenho: list[str]) -> str:
        _, _, px, py, topo = self._medidas()
        y = topo - 7 * py
        partes = []
        for linha in desenho:
            for _ in range(py):
                partes += [_em(y), _pixels(linha, px, COR_PIXEL.get)]
                y += 1
        return "".join(partes)

    def rosto(self, humor: str | None = None, falando: bool = False) -> None:
        if self.com_rosto:
            _escrever(self._pintar(desenho_rosto(humor or self.humor, falando)))

    def parado(self, i: int) -> str:
        """Animação enquanto espera a pessoa digitar: pisca de vez em quando."""
        if not self.com_rosto or i % 26 not in (24, 25):
            return ""
        return self._pintar(desenho_rosto(self.humor, piscando=i % 26 == 24))

    def despedida(self) -> None:
        """Fica com raiva, balança a cabeça e some."""
        if not self.com_rosto:
            return
        _escrever("\033[?25l")
        bravo = desenho_rosto("brava")
        for passo in (0, 1, 0, -1, 0, 1, 0, -1, 0):
            _escrever(self._pintar([l[passo:] + l[:passo] for l in bravo]))
            time.sleep(0.12)
        pontos = [(y, x) for y, l in enumerate(bravo) for x, p in enumerate(l) if p != " "]
        random.shuffle(pontos)
        while pontos:
            pontos = pontos[12:]
            resta = set(pontos)
            _escrever(self._pintar(["".join(p if (y, x) in resta else " " for x, p in enumerate(l))
                                    for y, l in enumerate(bravo)]))
            time.sleep(0.09)

    def texto(self) -> None:
        """Preenche o quadro com as últimas falas."""
        colunas, linhas, _, _, topo = self._medidas()
        larg, altura = colunas - 4, linhas - 4 - topo
        saida: list[tuple[str, str, int, bool]] = []
        for quem, fala in self.falas:
            if quem == "VOCÊ" and saida:
                saida.append(("", "", 7, False))
            tom, forte = {"SEMA": (7, True), "VOCÊ": (6, False)}.get(quem, (5, False))
            recuo = 6 if quem else 0
            pedacos = [l for p in fala.split("\n") for l in (textwrap.wrap(p, larg - recuo) or [""])]
            for i, l in enumerate(pedacos):
                saida.append(((quem if i == 0 else "").ljust(recuo), l, tom, forte))
        saida = saida[-altura:]
        partes = []
        for i in range(altura):
            rotulo, l, tom, forte = saida[i] if i < len(saida) else ("", "", 7, False)
            partes += [_em(topo + 1 + i, 3), cor(4 if rotulo.startswith("SEMA") else 5, 0, True), rotulo,
                       cor(tom, 0, forte), l.ljust(larg - len(rotulo))]
        _escrever(*partes)

    def desenhar(self) -> None:
        _limpar()
        colunas, linhas, _, _, topo = self._medidas()
        self.rosto()
        _caixa(topo, 1, linhas - 2 - topo, colunas, 4, _so_texto(self.nome)[: colunas - 8])
        _caixa(linhas - 2, 1, 3, colunas, 4)
        self.texto()

    def dizer(self, quem: str, texto: str) -> None:
        self.falas = self.falas[-40:] + [(quem, _so_texto(texto))]

    def falar(self, texto: str, humor: str) -> None:
        """A SEMA responde palavra por palavra, mexendo a boca."""
        self.humor = humor if humor in ROSTOS else "neutra"
        self.dizer("SEMA", "")
        _escrever("\033[?25l")
        dito = ""
        for i, palavra in enumerate(re.findall(r"\s*\S+", _so_texto(texto))):
            dito += palavra
            self.falas[-1] = ("SEMA", dito.strip())
            self.rosto(falando=i % 2 == 0)
            self.texto()
            time.sleep(0.11)
        self.rosto()

    def pensando(self) -> "Esperando":
        def quadro(i: int, mensagem: str) -> None:
            self.rosto("piscando" if i % 10 == 9 else "pensando")
            self.falas[-1] = ("SEMA", mensagem or "." * (i % 4))
            self.texto()

        self.dizer("SEMA", "")
        return Esperando(quadro=quadro, ao_fim=self.falas.pop)


class Esperando:
    """Animação enquanto espera o servidor.

    with Esperando("Conectando") as e:
        ...
        e.mensagem = "outra coisa"   # pode trocar o texto no meio
    """

    atual: "Esperando | None" = None

    def __init__(self, mensagem: str = "", quadro=None, ao_fim=None):
        self.mensagem = mensagem
        self._quadro = quadro or self._na_caixa
        self._ao_fim = ao_fim
        self._parar = threading.Event()
        self._thread = threading.Thread(target=self._girar, daemon=True)

    def __enter__(self):
        Esperando.atual = self
        _escrever("\033[?25l")  # esconde o cursor
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._parar.set()
        self._thread.join()
        Esperando.atual = None
        if self._ao_fim:
            self._ao_fim()
        _escrever("\033[?25h")
        return False

    @staticmethod
    def _na_caixa(i: int, mensagem: str) -> None:
        colunas, linhas = tamanho()
        if i == 0:
            _caixa(linhas - 2, 1, 3, colunas, 4)
        texto = (mensagem + "." * (i % 4))[: colunas - 4]
        _escrever(_em(linhas - 1, 3), cor(5, 0, True), texto.ljust(colunas - 4))

    def _girar(self):
        i = 0
        while not self._parar.is_set():
            self._quadro(i, self.mensagem)
            i += 1
            self._parar.wait(0.3)


def recado(texto: str) -> None:
    """Troca o texto da animação que está na tela."""
    if Esperando.atual:
        Esperando.atual.mensagem = texto
