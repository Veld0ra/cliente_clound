"""Validação do header X-API-Key contra a variável SEMA_API_KEY."""

import secrets

from fastapi import Header, HTTPException, status

import config


def exigir_chave(x_api_key: str | None = Header(default=None)) -> None:
    if not x_api_key or not config.SEMA_API_KEY or not secrets.compare_digest(
        x_api_key.encode(), config.SEMA_API_KEY.encode()
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Chave de API ausente ou inválida (header X-API-Key).",
        )
