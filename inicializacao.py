"""Rotas de usuários: listar e cadastrar."""

from typing import Annotated

import psycopg
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, StringConstraints

from db import conexao
from seguranca import exigir_chave

router = APIRouter(dependencies=[Depends(exigir_chave)], tags=["usuários"])

Nome = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Pronome = Annotated[str, StringConstraints(strip_whitespace=True, max_length=30)]
Sobre = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]


class NovoUsuario(BaseModel):
    nome: Nome
    pronome: Pronome = ""
    memoria: Sobre = ""


class UsuarioResumo(BaseModel):
    id: int
    nome: str
    pronome: str


@router.get("/usuarios", response_model=list[UsuarioResumo])
def listar_usuarios():
    with conexao() as conn:
        return conn.execute(
            "SELECT id, nome, pronome FROM usuarios ORDER BY lower(nome)"
        ).fetchall()


@router.post("/usuarios", response_model=UsuarioResumo, status_code=status.HTTP_201_CREATED)
def novo_usuario(usuario: NovoUsuario):
    try:
        with conexao() as conn:
            return conn.execute(
                """
                INSERT INTO usuarios (nome, pronome, memoria)
                VALUES (%s, %s, %s)
                RETURNING id, nome, pronome
                """,
                (usuario.nome, usuario.pronome, usuario.memoria),
            ).fetchone()
    except psycopg.errors.UniqueViolation:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Já existe um usuário chamado {usuario.nome}.",
        ) from None
