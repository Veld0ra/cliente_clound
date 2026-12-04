#!/usr/bin/env python3
"""SEMA: cliente de terminal para a Raspberry Pi.

Configuração em .env (na mesma pasta deste arquivo, ou no caminho da
variável SEMA_ENV):
    SEMA_URL=https://seu-servico.onrender.com
    SEMA_API_KEY=a mesma chave configurada no Render
"""

from __future__ import annotations

import os
import signal
import sys
import threading
from datetime import datetime
from pathlib import Path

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


class Sair(Exception):
    """Fecha o programa."""


# ----------------------------------------------------------------------
# Utilidades
# ----------------------------------------------------------------------
def agora() -> datetime:
    return datetime.now(FUSO) if FUSO else datetime.now()


def saudacao() -> str:
    h = agora().hour
    return "Bom dia" if 5 <= h < 12 else "Boa tarde" if 12 <= h < 18 else "Boa noite"


def ler() -> str:
    try:
        return t.ler()
    except EOFError:
        raise Sair from None


def avisar_repeticao(tentativa: int, espera: int, motivo: str) -> None:
    t.recado(f"Tentando de novo em {espera}s (tentativa {tentativa + 1})")


def carregar_config() -> tuple[str, str]:
    env = ler_env(ARQ_ENV)
    url = os.environ.get("SEMA_URL") or env.get("SEMA_URL", "")
    chave = os.environ.get("SEMA_API_KEY") or env.get("SEMA_API_KEY", "")
    if not url or not chave:
        print(f"Configuração incompleta. Preencha SEMA_URL e SEMA_API_KEY em {ARQ_ENV}")
        print(f"Por exemplo:  nano {ARQ_ENV}")
        sys.exit(2)
    return url, chave


# ----------------------------------------------------------------------
# Telas
# ----------------------------------------------------------------------
def tela_boot(api: Api) -> None:
    t.iniciar()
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
        t.tela_inicial("QUEM É VOCÊ?", itens, aviso)
        escolha = ler()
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
        t.tela_inicial("NOVO USUÁRIO", [("1", "Qual é o seu nome?")], aviso)
        nome = ler()
        if not nome:
            return ""
        if len(nome) <= 60:
            break
        aviso = "Nome longo demais (máximo 60 letras)."
    t.tela_inicial("NOVO USUÁRIO", [("2", "Qual é o seu pronome?")], "Ex.: ela, ele, elu. Opcional.")
    pronome = ler()[:30]
    t.tela_inicial("NOVO USUÁRIO", [("3", "Conte um pouco sobre você")],
                   "O que estuda, do que gosta. Opcional.")
    sobre = ler()[:1000]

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
        t.tela_inicial("MENU", [
            ("1", "Usuário conhecido"),
            ("2", "Cadastrar novo usuário"),
            ("3", "Modo visitante"),
            ("0", "Sair"),
        ], aviso)
        escolha = ler()
        if escolha == "1":
            resultado = escolher_conhecido(api)
        elif escolha == "2":
            resultado = cadastrar(api)
        elif escolha == "3":
            return None
        elif escolha == "0":
            raise Sair
        else:
            resultado = "Digite 1, 2, 3 ou 0."
        if isinstance(resultado, dict):
            return resultado
        aviso = resultado


AJUDA = """/voltar  salva a conversa e volta à tela inicial
/sair    salva a conversa e fecha
/limpar  limpa o quadro"""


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
            try:
                texto = t.ler()
            except EOFError:
                self.encerrar("sair")
                return "sair"
            if not texto:
                continue

            comando = texto.lower()
            if comando in ("/sair", "/exit", "/quit"):
                self.encerrar("sair")
                return "sair"
            if comando in ("/voltar", "/trocar", "/trocar usuario", "/trocar usuário"):
                self.encerrar("trocar_usuario")
                return "trocar"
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
    conversa: Conversa | None = None

    # systemd manda SIGTERM ao desligar: salva a conversa antes de sair.
    def ao_terminar(*_):
        raise Sair
    signal.signal(signal.SIGTERM, ao_terminar)
    signal.signal(signal.SIGHUP, ao_terminar)

    codigo, fim = 0, "Até mais."
    try:
        tela_boot(api)
        while True:
            conversa = Conversa(api, menu_inicial(api))
            if conversa.rodar() == "sair":
                break
    except (Sair, KeyboardInterrupt):
        if conversa:
            conversa.encerrar("sair")
    except ErroAPI as e:
        codigo = 1
        if e.status == 401:
            fim = f"O servidor recusou a chave. Confira SEMA_API_KEY em {ARQ_ENV}"
        elif isinstance(e, SemConexao):
            fim = f"Não consegui falar com o servidor. Confira a internet e SEMA_URL em {ARQ_ENV}"
        else:
            fim = e.mensagem
        if conversa:
            conversa.encerrar("sair")
    finally:
        t.restaurar()
    print(fim)
    return codigo


if __name__ == "__main__":
    sys.exit(principal())
