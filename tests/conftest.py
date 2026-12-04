"""Testes com um Postgres de verdade e a OpenAI simulada.

Rode com:  TEST_DATABASE_URL=postgresql://... pytest
Use um banco de TESTE: as tabelas são esvaziadas entre os testes.
"""

import os
import sys
from pathlib import Path

import pytest

URL = os.environ.get("TEST_DATABASE_URL")
if not URL:
    pytest.skip("Defina TEST_DATABASE_URL para rodar os testes", allow_module_level=True)

os.environ["DATABASE_URL"] = URL
os.environ["OPENAI_API_KEY"] = "sk-teste-falso"
os.environ["SEMA_API_KEY"] = CHAVE = "chave-de-teste-com-mais-de-24-caracteres"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

import db  # noqa: E402
import llm  # noqa: E402
import main  # noqa: E402
from sessoes import sessoes  # noqa: E402


class IAFalsa:
    def __init__(self):
        self.chamadas = []
        self.erro = None
        self.memorias = []
        self.erro_memoria = None
        # O que a IA "responde" ao resumir a sessão.
        self.memoria = {"resumo": "Conversaram sobre robôs.", "novos_fatos": [], "fatos_obsoletos": []}

    def gerar_json(self, instrucoes, texto, nome, schema, esforco=None):
        self.memorias.append({"instrucoes": instrucoes, "texto": texto, "schema": schema})
        if self.erro_memoria:
            raise self.erro_memoria
        return self.memoria

    def __call__(self, instrucoes, mensagens, esforco=None):
        self.chamadas.append({"instrucoes": instrucoes, "mensagens": mensagens, "esforco": esforco})
        if self.erro:
            raise self.erro
        return f"resposta {len(self.chamadas)}"


@pytest.fixture
def ia(monkeypatch):
    falsa = IAFalsa()
    monkeypatch.setattr(llm, "conversar", falsa)
    monkeypatch.setattr(llm, "gerar_json", falsa.gerar_json)
    return falsa


@pytest.fixture
def api(ia):
    with TestClient(main.app) as c:
        with db.conexao() as conn:
            conn.execute(
                "TRUNCATE usuarios, sessoes, mensagens, usuario_fatos, memoria_diario_v2 "
                "RESTART IDENTITY CASCADE"
            )
        sessoes._sessoes.clear()
        c.headers["X-API-Key"] = CHAVE
        yield c
