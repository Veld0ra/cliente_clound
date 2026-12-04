"""SEMA: backend (FastAPI).

Rotas (todas, menos "/", exigem o header X-API-Key):
    GET  /                          saúde (usado pelo Render e pelo cliente para acordar o servidor)
    GET  /usuarios                  lista os usuários cadastrados
    POST /usuarios                  cadastra um usuário
    POST /sessoes                   abre uma sessão (usuário ou visitante)
    POST /chat                      manda uma mensagem e recebe a resposta
    POST /sessoes/{id}/encerrar     encerra a sessão (/sair ou /trocar usuario)
"""

import logging
import threading
import time
import uuid
from contextlib import asynccontextmanager
from typing import Annotated, Literal

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import JSONResponse
from psycopg_pool import PoolTimeout
from pydantic import BaseModel, StringConstraints, model_validator

import config
import db
import humor
import llm
import memoria
from processamento import processador
from inicializacao import router as router_usuarios
from seguranca import exigir_chave
from sessoes import SessaoNaoEncontrada, SessaoOcupada, UsuarioNaoEncontrado, sessoes

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("sema")

# Nunca logar o conteúdo das conversas: só ids curtos, contagens e tempos.

COMANDOS = {
    "/sair": "sair",
    "/trocar usuario": "trocar_usuario",
    "/trocar usuário": "trocar_usuario",
}


# ----------------------------------------------------------------------
# Tarefa de fundo: encerra sessões inativas e retoma as que ficaram sem
# resumo (servidor reiniciou ou a IA falhou)
# ----------------------------------------------------------------------
_parar = threading.Event()


def _vigia():
    while not _parar.is_set():
        try:
            n = sessoes.varrer_inativas()
            if n:
                log.info("%s sessão(ões) encerrada(s) por inatividade", n)
            processador.enfileirar_pendentes()
        except Exception as e:
            log.error("Falha na vigia de sessões: %s", type(e).__name__)
        _parar.wait(60)


@asynccontextmanager
async def lifespan(app: FastAPI):
    config.validar()
    db.abrir_pool()
    try:
        db.aplicar_schema()
    except Exception:
        log.exception("Não consegui conferir o schema agora; sigo mesmo assim")
    # Ao encerrar uma sessão de usuário: resumo do diário + fatos do perfil.
    sessoes.ao_encerrar = processador.enfileirar
    processador.iniciar()
    _parar.clear()
    vigia = threading.Thread(target=_vigia, name="vigia", daemon=True)
    vigia.start()
    log.info("SEMA no ar (modelo %s)", config.MODELO)
    yield
    _parar.set()
    vigia.join(timeout=5)
    processador.parar()
    db.fechar_pool()


app = FastAPI(title="SEMA", lifespan=lifespan)
app.include_router(router_usuarios)


# ----------------------------------------------------------------------
# Erros com status HTTP correto (e sem vazar detalhes internos)
# ----------------------------------------------------------------------
@app.exception_handler(llm.ErroIA)
def _erro_ia(request: Request, e: llm.ErroIA):
    return JSONResponse(status_code=e.status, content={"detail": e.mensagem})


@app.exception_handler(PoolTimeout)
@app.exception_handler(psycopg.OperationalError)
def _erro_banco(request: Request, e: Exception):
    log.error("Banco indisponível: %s", type(e).__name__)
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"detail": "Banco de dados indisponível no momento. Tente de novo."},
        headers={"Retry-After": "5"},
    )


@app.exception_handler(Exception)
def _erro_geral(request: Request, e: Exception):
    log.error("Erro inesperado em %s %s: %s", request.method, request.url.path, type(e).__name__)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "Erro interno no servidor."},
    )


def _nao_encontrada() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Sessão não encontrada ou já encerrada. Abra uma nova sessão.",
    )


# ----------------------------------------------------------------------
# Rotas
# ----------------------------------------------------------------------
@app.get("/")
def saude():
    return {"status": "online"}


class PedidoSessao(BaseModel):
    usuario_id: int | None = None
    visitante: bool = False

    @model_validator(mode="after")
    def _um_dos_dois(self):
        if self.visitante == (self.usuario_id is not None):
            raise ValueError("Informe usuario_id ou visitante=true (um dos dois).")
        return self


@app.post("/sessoes", status_code=status.HTTP_201_CREATED, dependencies=[Depends(exigir_chave)])
def abrir_sessao(pedido: PedidoSessao):
    if pedido.visitante:
        sessao = sessoes.abrir_visitante()
    else:
        try:
            sessao = sessoes.abrir_usuario(pedido.usuario_id)
        except UsuarioNaoEncontrado:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Usuário não encontrado.") from None
    return {
        "session_id": sessao.id,
        "tipo": sessao.tipo,
        "usuario": {"id": sessao.usuario_id, "nome": sessao.nome, "pronome": sessao.pronome},
        "inatividade_min": config.INATIVIDADE_MIN,
    }


Texto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class PedidoChat(BaseModel):
    session_id: uuid.UUID
    texto: Texto


@app.post("/chat", dependencies=[Depends(exigir_chave)])
def chat(pedido: PedidoChat):
    sessao_id = str(pedido.session_id)
    texto = pedido.texto

    # Compatibilidade: os comandos também funcionam pelo /chat.
    motivo = COMANDOS.get(texto.lower())
    if motivo:
        sessoes.encerrar(sessao_id, motivo)
        return {"resposta": "Sessão encerrada.", "encerrada": True}

    if len(texto) > config.TEXTO_MAX:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"Mensagem longa demais (máximo {config.TEXTO_MAX} caracteres).",
        )

    try:
        sessao = sessoes.obter(sessao_id)
    except SessaoNaoEncontrada:
        raise _nao_encontrada() from None

    if not sessao.trava.acquire(timeout=2):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Ainda estou respondendo a mensagem anterior."
        )
    try:
        if sessao.encerrada:
            raise _nao_encontrada()
        inicio = time.monotonic()
        sessoes.registrar(sessao, "user", texto)
        expressao, resposta = humor.separar(
            llm.conversar(memoria.montar_instrucoes(sessao), list(sessao.historico))
        )
        sessoes.registrar(sessao, "assistant", resposta)
    finally:
        sessao.trava.release()

    log.info(
        "chat sessao=%s tipo=%s historico=%s tempo=%.1fs",
        sessao.curto, sessao.tipo, len(sessao.historico), time.monotonic() - inicio,
    )
    return {"resposta": resposta, "humor": expressao, "encerrada": False}


class PedidoEncerrar(BaseModel):
    motivo: Literal["sair", "trocar_usuario"] = "sair"


@app.post("/sessoes/{sessao_id}/encerrar", dependencies=[Depends(exigir_chave)])
def encerrar_sessao(sessao_id: uuid.UUID, pedido: PedidoEncerrar | None = None):
    motivo = pedido.motivo if pedido else "sair"
    encerrou = sessoes.encerrar(str(sessao_id), motivo)
    return {"status": "encerrada" if encerrou else "ja_encerrada"}
