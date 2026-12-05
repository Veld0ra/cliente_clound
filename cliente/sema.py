#!/usr/bin/env python3
"""SEMA: cliente de terminal para a Raspberry Pi.

Configuração em .env (na mesma pasta deste arquivo, ou no caminho da
variável SEMA_ENV):
    SEMA_URL=https://seu-servico.onrender.com
    SEMA_API_KEY=a mesma chave configurada no Render

Modo exposição (abre no login e só fecha com um comando secreto):
    sema --abrir-no-login     escolhe o comando secreto e liga
    sema --nao-abrir-no-login desliga
"""

from __future__ import annotations

import getpass
import os
import re
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

readline = None
try:
    import readline  # setas e histórico no input

    # Texto comprido rola dentro da caixa em vez de quebrar a tela.
    readline.parse_and_bind("set horizontal-scroll-mode on")
except ImportError:
    pass

import sema_tela as t
from sema_api import Api, ErroAPI, SemConexao, ler_env

PASTA = Path(__file__).resolve().parent
ARQ_ENV = Path(os.environ.get("SEMA_ENV", PASTA / ".env"))

try:
    from zoneinfo import ZoneInfo
    FUSO = ZoneInfo("America/Sao_Paulo")
except Exception:  # sem base de fusos: usa o relógio local
    FUSO = None


# Com um comando secreto definido, só ele fecha a SEMA (modo exposição).
SECRETO = ler_env(ARQ_ENV).get("SEMA_COMANDO_SECRETO", "").lower()


class Sair(Exception):
    """Fecha o programa."""


class Energia(Sair):
    """Fecha o programa e reinicia ou desliga a Raspberry."""


class Ocioso(Exception):
    """Ninguém digitou nada por um tempo."""


OCIOSO = 120  # segundos parada até a SEMA dormir
ACORDADO = 600  # de quanto em quanto tempo chama o servidor, para ele não dormir

# O que a pessoa digita: (ação do systemctl, aviso)
ENERGIA = {"reboot": ("reboot", "Reiniciando..."), "desligar": ("poweroff", "Desligando...")}


# ----------------------------------------------------------------------
# Utilidades
# ----------------------------------------------------------------------
def agora() -> datetime:
    return datetime.now(FUSO) if FUSO else datetime.now()


def saudacao() -> str:
    h = agora().hour
    return "Bom dia" if 5 <= h < 12 else "Boa tarde" if 12 <= h < 18 else "Boa noite"


def vigiar(segundos: int) -> None:
    """Levanta Ocioso se ninguém digitar por esse tempo. 0 desliga."""
    if not hasattr(signal, "alarm") or not sys.stdin.isatty():
        return
    digitado = lambda: readline.get_line_buffer() if readline else ""
    antes = ""

    def conferir(*_):
        nonlocal antes
        if digitado() == antes:
            raise Ocioso
        antes = digitado()
        signal.alarm(segundos)

    if segundos:
        signal.signal(signal.SIGALRM, conferir)
    signal.alarm(segundos)


def ler(animacao=None, limite: int = OCIOSO) -> str:
    vigiar(limite)
    try:
        texto = t.ler(animacao)
    except EOFError:
        if SECRETO and sys.stdin.isatty():  # Ctrl+D não fecha o modo exposição
            return ""
        raise Sair from None
    finally:
        vigiar(0)
    if SECRETO and texto.lower() == SECRETO:
        raise Sair
    if texto.lower().lstrip("/") in ENERGIA:
        raise Energia(texto.lower().lstrip("/"))
    return texto


def manter_acordado(api: Api) -> None:
    while True:
        time.sleep(ACORDADO)
        try:
            api.acordar(limite=60)
        except ErroAPI:
            pass


def avisar_repeticao(tentativa: int, espera: int, motivo: str) -> None:
    t.recado(f"Tentando de novo em {espera}s (tentativa {tentativa + 1})")


def energia(pedido: str) -> int:
    """Reinicia ou desliga a Raspberry, sem devolver o terminal no meio."""
    acao, aviso = ENERGIA[pedido]
    print(aviso, flush=True)
    for comando in (["sudo", "-n", "systemctl", acao], ["systemctl", "--no-ask-password", acao]):
        try:
            if subprocess.run(comando, capture_output=True).returncode == 0:
                signal.signal(signal.SIGTERM, signal.SIG_DFL)
                signal.signal(signal.SIGHUP, signal.SIG_DFL)
                time.sleep(120)
                return 0
        except OSError:
            pass
    print("A Raspberry não deixou. Voltando para a SEMA.", flush=True)
    time.sleep(4)
    return principal()


def carregar_config() -> tuple[str, str]:
    env = ler_env(ARQ_ENV)
    url = os.environ.get("SEMA_URL") or env.get("SEMA_URL", "")
    chave = os.environ.get("SEMA_API_KEY") or env.get("SEMA_API_KEY", "")
    if not url or not chave:
        print(f"Configuração incompleta. Preencha SEMA_URL e SEMA_API_KEY em {ARQ_ENV}")
        print(f"Por exemplo:  nano {ARQ_ENV}")
        sys.exit(2)
    return url, chave


def configurar_login(ligar: bool, secreto: str = "") -> int:
    """Liga ou desliga o modo exposição para o usuário atual da Raspberry."""
    if ligar and not secreto:
        print("Escolha o comando secreto que fecha a SEMA (ele não aparece enquanto você digita).")
        while True:
            secreto = getpass.getpass("Comando secreto: ").strip()
            if not re.fullmatch(r"[\w/!@.-]{4,30}", secreto):
                print("Use de 4 a 30 letras ou números, sem espaço.")
            elif secreto.lower() in ("/ajuda", "/voltar", "/sair", "/limpar", "/trocar", "/rosto", "/semrosto"):
                print("Esse comando já existe. Escolha outro.")
            elif getpass.getpass("Digite de novo: ").strip() != secreto:
                print("Não ficou igual. Vamos de novo.")
            else:
                break

    linhas = ARQ_ENV.read_text(encoding="utf-8").splitlines() if ARQ_ENV.exists() else []
    linhas = [l for l in linhas if not l.startswith("SEMA_COMANDO_SECRETO=")]
    if ligar:
        linhas.append(f"SEMA_COMANDO_SECRETO={secreto}")
    ARQ_ENV.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    ARQ_ENV.chmod(0o600)

    # O bash lê só o primeiro destes que existir.
    casa = Path.home()
    perfil = next((p for p in (casa / ".bash_profile", casa / ".bash_login") if p.exists()),
                  casa / ".profile")
    texto = perfil.read_text(encoding="utf-8") if perfil.exists() else ""
    texto = re.sub(r"\n*# >>> sema\n.*?# <<< sema\n", "\n", texto, flags=re.S)
    if ligar:
        texto = texto.rstrip("\n") + f"""

# >>> sema
alias desligar='sudo poweroff'
if [ -t 0 ] && [ -t 1 ]; then
  trap '' INT QUIT TSTP
  "{sys.executable}" "{PASTA / 'sema.py'}"
  trap - INT QUIT TSTP
fi
# <<< sema
"""
    perfil.write_text(texto, encoding="utf-8")
    print("Pronto. A SEMA abre sozinha no próximo login." if ligar
          else "Pronto. O login voltou ao normal.")
    return 0


# ----------------------------------------------------------------------
# Telas
# ----------------------------------------------------------------------
def procurar_wifi() -> None:
    """Na Raspberry, tenta de novo as redes salvas (o sistema desiste por uns minutos)."""
    if not t.CONSOLE:
        return
    def nmcli(*args: str) -> str:
        return subprocess.run(["sudo", "-n", "nmcli", *args], capture_output=True, text=True, timeout=45).stdout
    try:
        if nmcli("-g", "GENERAL.STATE", "device", "show", "wlan0").startswith("30"):  # desconectado
            nmcli("device", "wifi", "rescan")
            time.sleep(4)
            nmcli("device", "connect", "wlan0")
    except (OSError, subprocess.TimeoutExpired):
        pass


def conectar(api: Api, de_novo: bool = False) -> bool:
    """Uma tentativa de achar a internet, de uns 12 segundos (mais, se procurar o Wi-Fi)."""
    achou, acabou = [], threading.Event()

    def tentar() -> None:
        if de_novo:
            procurar_wifi()
        for _ in range(12):
            if api.tem_internet():
                achou.append(True)
                break
            time.sleep(1)
        acabou.set()

    threading.Thread(target=tentar, daemon=True).start()
    with t.Esperando("Procurando a internet" if de_novo else "Conectando"):
        acabou.wait(60 if de_novo else 12)
    return bool(achou)


def esperar_internet(api: Api) -> None:
    """Sem internet, avisa na tela e só tenta de novo quando a pessoa pedir."""
    conectado = conectar(api)
    while not conectado:
        ler(t.tela_inicial("NÃO CONECTADO À INTERNET", [("Enter", "Tentar de novo")],
                           "Ligue a internet do celular e deixe ele por perto."), 0)
        conectado = conectar(api, de_novo=True)


def tela_boot(api: Api) -> None:
    t.iniciar()
    t.tela_inicial("BOAS-VINDAS")
    esperar_internet(api)
    t.tela_inicial("BOAS-VINDAS")
    with t.Esperando("Conectando") as e:
        # Se demorar, é o Render acordando: avisa em vez de parecer travado.
        trocar = threading.Timer(
            4, lambda: setattr(e, "mensagem", "Acordando a SEMA (pode levar até 1 minuto)")
        )
        trocar.start()
        try:
            api.acordar()
        finally:
            trocar.cancel()


def escolher_conhecido(api: Api) -> dict | str:
    """Devolve o usuário escolhido ou um aviso para o menu ("" = voltou)."""
    with t.Esperando("Buscando usuários"):
        usuarios = api.usuarios()
    if not usuarios:
        return "Ninguém cadastrado ainda. Use a opção 2."

    itens = [("0", "Voltar")] + [(str(i), u["nome"]) for i, u in enumerate(usuarios, 1)]
    aviso = "Digite o número ou o seu nome."
    while True:
        escolha = ler(t.tela_inicial("QUEM É VOCÊ?", itens, aviso))
        if escolha in ("", "0"):
            return ""
        if escolha.isdigit() and 1 <= int(escolha) <= len(usuarios):
            return usuarios[int(escolha) - 1]
        por_nome = [u for u in usuarios if u["nome"].lower() == escolha.lower()]
        if por_nome:
            return por_nome[0]
        aviso = "Não achei. Digite o número da lista ou o nome."


def cadastrar(api: Api) -> dict | str:
    """Devolve o usuário criado ou um aviso para o menu ("" = voltou)."""
    aviso = "Deixe vazio para voltar."
    while True:
        nome = ler(t.tela_inicial("NOVO USUÁRIO", [("1", "Qual é o seu nome?")], aviso))
        if not nome:
            return ""
        if len(nome) <= 60:
            break
        aviso = "Nome longo demais (máximo 60 letras)."
    pronome = ler(t.tela_inicial("NOVO USUÁRIO", [("2", "Qual é o seu pronome?")],
                                 "Ex.: ela, ele, elu. Opcional."))[:30]
    sobre = ler(t.tela_inicial("NOVO USUÁRIO", [("3", "Conte um pouco sobre você")],
                               "O que estuda, do que gosta. Opcional."))[:1000]

    try:
        with t.Esperando("Cadastrando"):
            return api.cadastrar(nome, pronome, sobre)
    except ErroAPI as e:
        if e.status == 409:
            return e.mensagem
        raise


def menu_inicial(api: Api) -> dict | None:
    """Devolve o usuário escolhido ou None para visitante."""
    aviso = ""
    while True:
        itens = [
            ("1", "Usuário conhecido"),
            ("2", "Novo usuário"),
            ("3", "Modo visitante"),
        ]
        escolha = ler(t.tela_inicial("MENU", itens if SECRETO else itens + [("0", "Sair")], aviso))
        if escolha == "1":
            resultado = escolher_conhecido(api)
        elif escolha == "2":
            resultado = cadastrar(api)
        elif escolha == "3":
            return None
        elif escolha == "0" and not SECRETO:
            raise Sair
        else:
            resultado = "Digite 1, 2 ou 3."
        if isinstance(resultado, dict):
            return resultado
        aviso = resultado


AJUDA = "\n".join([
    "/rosto      mostra o rosto da SEMA",
    "/sem rosto  tira o rosto",
    "/voltar     salva a conversa e volta à tela inicial",
    *([] if SECRETO else ["/sair       salva a conversa e fecha"]),
    "/limpar     limpa o quadro",
])


# ----------------------------------------------------------------------
# Conversa
# ----------------------------------------------------------------------
class Conversa:
    def __init__(self, api: Api, usuario: dict | None):
        self.api = api
        self.usuario = usuario
        self.session_id: str | None = None
        self.tela = t.TelaConversa(usuario["nome"] if usuario else "Visitante")

    def abrir(self) -> None:
        r = self.api.abrir_sessao(self.usuario["id"] if self.usuario else None)
        self.session_id = r["session_id"]

    def encerrar(self, motivo: str = "sair") -> None:
        if not self.session_id:
            return
        sid, self.session_id = self.session_id, None
        try:
            with t.Esperando("Salvando a conversa" if self.usuario else "Encerrando"):
                self.api.encerrar(sid, motivo)
        except ErroAPI:
            pass  # o servidor encerra e salva sozinho em alguns minutos

    def enviar(self, texto: str) -> tuple[str, str]:
        with self.tela.pensando():
            try:
                return self.api.falar(self.session_id, texto)
            except ErroAPI as e:
                if e.status != 404:
                    raise
            # Sessão expirou (ficou parada) ou o servidor a perdeu: abre outra.
            self.abrir()
            return self.api.falar(self.session_id, texto)

    def rodar(self) -> str:
        """Laço da conversa. Devolve 'trocar' ou 'sair'."""
        with t.Esperando("Preparando a conversa"):
            self.abrir()
        nome = f", {self.usuario['nome']}" if self.usuario else ""
        self.tela.dizer("", f"{saudacao()}{nome}. Digite /ajuda para ver os comandos.")

        while True:
            self.tela.desenhar()
            texto = ler(self.tela.parado)
            if not texto:
                continue

            comando = "".join(texto.lower().split())  # "/ sem rosto" vira "/semrosto"
            if comando in ("/sair", "/exit", "/quit"):
                self.tela.despedida()
                self.encerrar("sair")
                return "sair"
            if comando in ("/voltar", "/trocar", "/trocarusuario", "/trocarusuário"):
                self.tela.despedida()
                self.encerrar("trocar_usuario")
                return "trocar"
            if comando in ("/rosto", "/semrosto"):
                self.tela.com_rosto = comando == "/rosto"
                continue
            if comando == "/limpar":
                self.tela.falas.clear()
                continue
            if comando.startswith("/"):
                self.tela.dizer("", AJUDA if comando == "/ajuda"
                                else "Comando desconhecido. Digite /ajuda.")
                continue

            self.tela.dizer("VOCÊ", texto)
            self.tela.desenhar()
            try:
                self.tela.falar(*self.enviar(texto))
            except SemConexao:
                self.tela.humor = "triste"
                self.tela.dizer("", "Fiquei sem conexão. Tente enviar de novo.")
            except ErroAPI as e:
                if e.status == 401:
                    raise
                self.tela.dizer("", e.mensagem)


# ----------------------------------------------------------------------
def principal() -> int:
    url, chave = carregar_config()
    api = Api(url, chave)
    api.ao_repetir = avisar_repeticao
    threading.Thread(target=manter_acordado, args=(api,), daemon=True).start()
    conversa: Conversa | None = None

    # systemd manda SIGTERM ao desligar: salva a conversa antes de sair.
    def ao_terminar(*_):
        raise Sair
    signal.signal(signal.SIGTERM, ao_terminar)
    signal.signal(signal.SIGHUP, ao_terminar)

    if SECRETO:  # Ctrl+C e Ctrl+Z não fecham o modo exposição
        for sinal in (signal.SIGINT, signal.SIGQUIT, signal.SIGTSTP):
            signal.signal(sinal, signal.SIG_IGN)

    codigo, fim, pedido = 0, "Até mais.", ""
    try:
        while True:
            try:
                tela_boot(api)
                while True:
                    try:
                        conversa = Conversa(api, menu_inicial(api))
                        if conversa.rodar() == "sair" and not SECRETO:
                            raise Sair
                    except Ocioso:
                        if conversa:
                            conversa.encerrar("sair")
                        t.dormir()
            except ErroAPI as e:
                if conversa:
                    conversa.encerrar("sair")
                if SECRETO:
                    ler(t.tela_inicial("SEM CONEXÃO", [("Enter", "Tentar de novo")], e.mensagem), 0)
                    continue
                codigo = 1
                if e.status == 401:
                    fim = f"O servidor recusou a chave. Confira SEMA_API_KEY em {ARQ_ENV}"
                elif isinstance(e, SemConexao):
                    fim = ("Não consegui falar com o servidor. "
                           f"Confira a internet e SEMA_URL em {ARQ_ENV}")
                else:
                    fim = e.mensagem
                break
    except (Sair, KeyboardInterrupt) as e:
        pedido = str(e) if isinstance(e, Energia) else ""
        if conversa:
            conversa.encerrar("sair")
    finally:
        t.restaurar()
    if pedido:
        return energia(pedido)
    print(fim)
    return codigo


if __name__ == "__main__":
    if sys.argv[1:2] in (["--abrir-no-login"], ["--nao-abrir-no-login"]):
        sys.exit(configurar_login(sys.argv[1] == "--abrir-no-login", "".join(sys.argv[2:3])))
    sys.exit(principal())
