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
    import readline  # noqa: F401  (setas e histórico no input)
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


def ler(texto: str) -> str:
    try:
        return t.perguntar(texto)
    except EOFError:
        raise Sair from None


def avisar_repeticao(tentativa: int, espera: int, motivo: str) -> None:
    # Limpa a linha do indicador de espera antes de escrever.
    sys.stdout.write("\r\033[2K" if t.COR else "\n")
    t.aviso(f"{motivo} Tentando de novo em {espera}s (tentativa {tentativa + 1}).")


def carregar_config() -> tuple[str, str]:
    env = ler_env(ARQ_ENV)
    url = os.environ.get("SEMA_URL") or env.get("SEMA_URL", "")
    chave = os.environ.get("SEMA_API_KEY") or env.get("SEMA_API_KEY", "")
    if not url or not chave:
        t.erro("Configuração incompleta.")
        t.info(f"Preencha SEMA_URL e SEMA_API_KEY em {ARQ_ENV}")
        t.info(f"Por exemplo:  nano {ARQ_ENV}")
        sys.exit(2)
    return url, chave


# ----------------------------------------------------------------------
# Telas
# ----------------------------------------------------------------------
def tela_boot(api: Api) -> None:
    t.limpar()
    t.logo()
    momento = agora()
    t.info(f"{momento:%d/%m/%Y}  {t.PONTO}  {momento:%H:%M}")
    print()
    t.ok("Núcleo carregado")

    with t.Esperando("Conectando ao servidor") as e:
        # Se demorar, é o Render acordando: avisa em vez de parecer travado.
        trocar = threading.Timer(
            4, lambda: setattr(
                e, "mensagem",
                "Acordando o servidor (o Render grátis dorme quando ninguém usa; leva até 1 min)",
            ),
        )
        trocar.start()
        try:
            api.acordar()
        finally:
            trocar.cancel()
    t.ok("Conexão estabelecida")


def escolher_conhecido(api: Api) -> dict | None:
    with t.Esperando("Buscando usuários"):
        usuarios = api.usuarios()
    if not usuarios:
        t.aviso("Ninguém cadastrado ainda. Use a opção 2 para cadastrar.")
        return None

    t.titulo("Quem é você?")
    for i, u in enumerate(usuarios, 1):
        pron = f"({u['pronome']})" if u.get("pronome") else ""
        t.opcao(str(i), u["nome"], pron)
    t.opcao("0", "Voltar")
    print()

    while True:
        escolha = ler(t.SETA)
        if escolha in ("", "0"):
            return None
        if escolha.isdigit() and 1 <= int(escolha) <= len(usuarios):
            return usuarios[int(escolha) - 1]
        por_nome = [u for u in usuarios if u["nome"].lower() == escolha.lower()]
        if por_nome:
            return por_nome[0]
        t.erro("Não achei. Digite o número da lista.")


def cadastrar(api: Api) -> dict | None:
    t.titulo("Novo usuário")
    t.info("Deixe o nome vazio para voltar.")
    print()
    while True:
        nome = ler("Nome:")
        if not nome:
            return None
        if len(nome) > 60:
            t.erro("Nome longo demais (máximo 60 letras).")
            continue
        break
    pronome = ler("Pronome (ex.: ela, ele, elu; opcional):")[:30]
    print()
    t.info("Conte um pouco sobre você: o que estuda, do que gosta, o que quiser.")
    sobre = ler("Sobre você (opcional):")[:1000]

    try:
        with t.Esperando("Cadastrando"):
            usuario = api.cadastrar(nome, pronome, sobre)
    except ErroAPI as e:
        if e.status == 409:
            t.erro(e.mensagem + " Escolha 'Usuário conhecido' ou use outro nome.")
            return None
        raise
    t.ok(f"{usuario['nome']} cadastrado(a).")
    return usuario


def menu_inicial(api: Api) -> dict | None:
    """Devolve o usuário escolhido ou None para visitante."""
    while True:
        t.titulo("Usuário")
        t.opcao("1", "Usuário conhecido")
        t.opcao("2", "Cadastrar novo usuário")
        t.opcao("3", "Modo visitante", "nada é guardado")
        t.opcao("0", "Sair")
        print()
        escolha = ler(t.SETA)

        if escolha == "1":
            usuario = escolher_conhecido(api)
            if usuario:
                return usuario
        elif escolha == "2":
            usuario = cadastrar(api)
            if usuario:
                return usuario
        elif escolha == "3":
            print()
            t.aviso("Modo visitante: a SEMA não vai lembrar desta conversa.")
            return None
        elif escolha == "0":
            raise Sair
        else:
            t.erro("Opção inválida.")


def ajuda() -> None:
    print()
    t.opcao("/voltar", "salva a conversa e volta à tela inicial (ou /trocar)")
    t.opcao("/sair", "salva a conversa e fecha")
    t.opcao("/limpar", "limpa a tela")
    t.opcao("/ajuda", "mostra estes comandos")
    print()


# ----------------------------------------------------------------------
# Conversa
# ----------------------------------------------------------------------
class Conversa:
    def __init__(self, api: Api, usuario: dict | None):
        self.api = api
        self.usuario = usuario
        self.session_id: str | None = None

    @property
    def nome(self) -> str:
        return self.usuario["nome"] if self.usuario else "visitante"

    def abrir(self) -> None:
        with t.Esperando("Preparando a conversa"):
            r = self.api.abrir_sessao(self.usuario["id"] if self.usuario else None)
        self.session_id = r["session_id"]

    def encerrar(self, motivo: str = "sair") -> None:
        if not self.session_id:
            return
        sid, self.session_id = self.session_id, None
        try:
            with t.Esperando("Salvando a conversa" if self.usuario else "Encerrando"):
                self.api.encerrar(sid, motivo)
            if self.usuario:
                t.ok("Conversa salva. A SEMA vai lembrar disso.")
        except ErroAPI:
            if self.usuario:
                t.aviso("Não consegui avisar o servidor; ele salva sozinho em alguns minutos.")

    def enviar(self, texto: str) -> str:
        try:
            with t.Esperando("SEMA está pensando"):
                return self.api.falar(self.session_id, texto)
        except ErroAPI as e:
            if e.status != 404:
                raise
        # Sessão expirou (ficou parada) ou o servidor a perdeu: abre outra.
        t.info("A sessão anterior expirou por inatividade; abrindo uma nova.")
        self.abrir()
        with t.Esperando("SEMA está pensando"):
            return self.api.falar(self.session_id, texto)

    def rodar(self) -> str:
        """Laço da conversa. Devolve 'trocar' ou 'sair'."""
        self.abrir()
        t.limpar()
        t.logo()
        if self.usuario:
            print(negrito_nome(f"{saudacao()}, {self.nome}."))
        else:
            print(negrito_nome(f"{saudacao()}."))
        t.info("Digite /ajuda para ver os comandos.")
        print()

        while True:
            try:
                texto = input(t.prompt_usuario()).strip()
            except EOFError:
                print()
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
            if comando == "/ajuda":
                ajuda()
                continue
            if comando == "/limpar":
                t.limpar()
                continue
            if comando.startswith("/"):
                t.erro("Comando desconhecido. Digite /ajuda.")
                continue

            try:
                t.fala_sema(self.enviar(texto))
            except SemConexao:
                t.erro("Sem internet ou servidor fora do ar. Sua mensagem não foi respondida; "
                       "tente enviar de novo.")
            except ErroAPI as e:
                if e.status == 401:
                    raise
                t.erro(e.mensagem)


def negrito_nome(texto: str) -> str:
    return "  " + t.negrito(texto)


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

    try:
        tela_boot(api)
        while True:
            usuario = menu_inicial(api)
            conversa = Conversa(api, usuario)
            if conversa.rodar() == "sair":
                conversa = None
                print()
                t.info("Até mais.")
                return 0
            conversa = None
            t.limpar()
            t.logo()
    except (Sair, KeyboardInterrupt):
        print()
        if conversa:
            conversa.encerrar("sair")
        t.info("Até mais.")
        return 0
    except ErroAPI as e:
        print()
        if e.status == 401:
            t.erro("O servidor recusou a chave. Confira SEMA_API_KEY em " + str(ARQ_ENV))
        elif isinstance(e, SemConexao):
            t.erro("Não consegui falar com o servidor. Confira a internet e SEMA_URL em "
                   + str(ARQ_ENV))
        else:
            t.erro(e.mensagem)
        if conversa:
            conversa.encerrar("sair")
        return 1


if __name__ == "__main__":
    sys.exit(principal())
