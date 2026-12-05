"""Conversa com o backend da SEMA (só biblioteca padrão: urllib + json).

Tenta de novo sozinho quando a internet cai ou o Render ainda está
acordando (erros de conexão, tempo esgotado, 502, 503 e 504).
"""

from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

REPETIR_STATUS = {502, 503, 504}
ESPERAS = [2, 4, 8, 15, 30]  # segundos entre tentativas


class ErroAPI(Exception):
    def __init__(self, status: int, mensagem: str):
        super().__init__(mensagem)
        self.status = status
        self.mensagem = mensagem


class SemConexao(ErroAPI):
    def __init__(self, mensagem: str = "Sem conexão com o servidor."):
        super().__init__(0, mensagem)


def ler_env(caminho: Path) -> dict[str, str]:
    """Lê um .env simples (CHAVE=valor, linhas com # são comentário)."""
    valores: dict[str, str] = {}
    if not caminho.exists():
        return valores
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        valores[chave.strip()] = valor.strip().strip('"').strip("'")
    return valores


class Api:
    def __init__(self, url: str, chave: str):
        self.url = url.rstrip("/")
        self.chave = chave
        # Chamado antes de cada nova tentativa: ao_repetir(tentativa, espera, motivo)
        self.ao_repetir: Callable[[int, int, str], None] | None = None

    # ------------------------------------------------------------------
    def tem_internet(self) -> bool:
        """O Render atende a conexão mesmo com o servidor dormindo."""
        u = urllib.parse.urlsplit(self.url)
        try:
            socket.create_connection((u.hostname, u.port or (443 if u.scheme == "https" else 80)), 4).close()
            return True
        except OSError:
            return False

    def _uma_vez(self, metodo: str, caminho: str, corpo: dict | None, timeout: float):
        dados = json.dumps(corpo).encode() if corpo is not None else None
        pedido = urllib.request.Request(
            self.url + caminho,
            data=dados,
            method=metodo,
            headers={
                "X-API-Key": self.chave,
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "sema-cliente/2",
            },
        )
        try:
            with urllib.request.urlopen(pedido, timeout=timeout) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                detalhe = json.loads(e.read() or b"{}").get("detail")
            except (ValueError, AttributeError):
                detalhe = None
            if isinstance(detalhe, list):  # erro de validação do FastAPI
                detalhe = "Dados inválidos."
            raise ErroAPI(e.code, detalhe or f"Erro {e.code} do servidor.") from None
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError):
            raise SemConexao() from None

    def pedir(self, metodo: str, caminho: str, corpo: dict | None = None,
              timeout: float = 90, tentativas: int = 5):
        for n in range(tentativas):
            try:
                return self._uma_vez(metodo, caminho, corpo, timeout)
            except ErroAPI as e:
                repetir = isinstance(e, SemConexao) or e.status in REPETIR_STATUS
                if not repetir or n == tentativas - 1:
                    raise
                if n and isinstance(e, SemConexao) and not self.tem_internet():
                    raise  # sem internet não adianta insistir
                espera = ESPERAS[min(n, len(ESPERAS) - 1)]
                if self.ao_repetir:
                    self.ao_repetir(n + 1, espera, e.mensagem)
                time.sleep(espera)
        raise SemConexao()  # não chega aqui

    # ------------------------------------------------------------------
    def acordar(self, limite: float = 150) -> None:
        """Espera o servidor responder em GET / (o Render grátis dorme)."""
        fim = time.monotonic() + limite
        while True:
            try:
                self._uma_vez("GET", "/", None, timeout=min(60, max(5, fim - time.monotonic())))
                return
            except ErroAPI as e:
                if time.monotonic() >= fim or not (isinstance(e, SemConexao) or e.status in REPETIR_STATUS):
                    raise
                if isinstance(e, SemConexao) and not self.tem_internet():
                    raise
                time.sleep(3)

    def usuarios(self) -> list[dict]:
        return self.pedir("GET", "/usuarios", timeout=30)

    def cadastrar(self, nome: str, pronome: str, memoria: str) -> dict:
        # Uma tentativa só: repetir poderia dar "nome já existe" à toa.
        return self.pedir("POST", "/usuarios",
                          {"nome": nome, "pronome": pronome, "memoria": memoria},
                          timeout=30, tentativas=1)

    def abrir_sessao(self, usuario_id: int | None) -> dict:
        corpo = {"visitante": True} if usuario_id is None else {"usuario_id": usuario_id}
        return self.pedir("POST", "/sessoes", corpo, timeout=30)

    def falar(self, session_id: str, texto: str) -> tuple[str, str]:
        """Devolve (resposta, humor)."""
        r = self.pedir("POST", "/chat", {"session_id": session_id, "texto": texto}, timeout=120)
        return r["resposta"], r.get("humor", "deboche")

    def encerrar(self, session_id: str, motivo: str = "sair") -> None:
        self.pedir("POST", f"/sessoes/{session_id}/encerrar", {"motivo": motivo},
                   timeout=20, tentativas=2)
