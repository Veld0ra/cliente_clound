"""Buscas do SEMAP e loop de ferramentas, sem rede."""

import json
from types import SimpleNamespace as Obj

import pytest

import llm
import semap

DADOS = {
    "rooms": [
        {"name": "Laboratório de CLP", "number": "D-38", "block": "Bloco D", "floor": "Andar 2",
         "category": "laboratorio"},
        {"name": "Oficina de Elétrica", "number": "A-03", "block": "Bloco A",
         "floor": "Planta Baixa", "category": "oficina"},
        {"name": "Secretaria", "number": None, "block": "Bloco B", "floor": "Planta Térrea",
         "category": "administrativo"},
    ],
    "teachers_public": [
        {"name": "Ana", "role": "Professora", "area": "Automação", "course": "Mecatrônica",
         "subjects": ["CLP", "Sensores"], "is_coordinator": False},
        {"name": "Beto", "role": "Professor", "area": "Mecânica", "course": "Mecânica",
         "subjects": None, "is_coordinator": True},
    ],
    "sectors": [{"name": "Secretaria", "description": "Atendimento", "location": "Bloco B",
                 "floor": "Planta Baixa", "hours": "8h às 21h"}],
    "blocks": [{"name": "Bloco A", "code": "A", "description": "Oficinas"},
               {"name": "Bloco D", "code": "D", "description": "Laboratórios"}],
}


@pytest.fixture(autouse=True)
def banco(monkeypatch):
    baixadas = []

    def baixar(tabela):
        baixadas.append(tabela)
        return DADOS[tabela]

    semap._cache.clear()
    monkeypatch.setattr(semap, "_baixar", baixar)
    return baixadas


def nomes(resultado):
    return [r["nome"] for r in resultado.get("resultados", [])]


@pytest.mark.parametrize("termo", ["D38", "d 38", "D-38", "sala d-38", "onde fica a sala D38?"])
def test_sala_por_numero(termo):
    r = semap.buscar_salas(termo)
    assert nomes(r) == ["Laboratório de CLP"]
    assert r["resultados"][0]["andar"] == "2º andar"


def test_sala_por_nome_e_terreo():
    r = semap.buscar_salas("oficina de eletrica")
    assert nomes(r) == ["Oficina de Elétrica"]
    assert r["resultados"][0]["andar"] == "térreo"
    assert nomes(semap.buscar_salas("secretaria")) == ["Secretaria"]
    assert nomes(semap.buscar_salas("laboratórios")) == ["Laboratório de CLP"]


def test_nao_acha():
    assert semap.buscar_salas("Z-99")["total"] == 0
    assert semap.buscar_professores("culinária")["total"] == 0


def test_professores_setores_blocos():
    assert nomes(semap.buscar_professores("CLP")) == ["Ana"]
    assert nomes(semap.buscar_professores("coordenador")) == ["Beto"]
    assert semap.buscar_setores("secretaria")["resultados"][0]["horario"] == "8h às 21h"
    assert nomes(semap.listar_blocos("")) == ["Bloco A", "Bloco D"]
    assert nomes(semap.listar_blocos("bloco D")) == ["Bloco D"]
    assert nomes(semap.listar_blocos("bloco A")) == ["Bloco A"]


def test_cache_e_falha(banco, monkeypatch):
    semap.buscar_salas("D38")
    semap.buscar_salas("A03")
    assert banco == ["rooms"]

    def cair(tabela):
        raise OSError

    monkeypatch.setattr(semap, "_baixar", cair)
    assert "erro" in json.loads(semap.executar("buscar_setores", '{"termo": "secretaria"}'))
    assert "erro" in json.loads(semap.executar("inexistente", "{}"))


def test_loop_de_ferramentas(monkeypatch):
    chamada = Obj(type="function_call", name="buscar_salas", arguments='{"termo": "D38"}',
                  call_id="c1")
    respostas = [Obj(output=[chamada], output_text=""),
                 Obj(output=[Obj(type="message")], output_text="Bloco D.")]
    entradas = []

    def criar(instrucoes, mensagens, esforco, **extra):
        entradas.append((list(mensagens), extra["tool_choice"]))
        return respostas[len(entradas) - 1]

    monkeypatch.setattr(llm, "_criar", criar)
    assert llm.conversar("x", [{"role": "user", "content": "cadê a D38?"}]) == "Bloco D."
    saida = entradas[1][0][-1]
    assert saida["type"] == "function_call_output" and saida["call_id"] == "c1"
    assert "2º andar" in saida["output"]


def test_loop_tem_limite(monkeypatch):
    chamada = Obj(type="function_call", name="listar_blocos", arguments="{}", call_id="c")
    escolhas = []

    def criar(instrucoes, mensagens, esforco, **extra):
        escolhas.append(extra["tool_choice"])
        if extra["tool_choice"] == "none":
            return Obj(output=[], output_text="Desisto.")
        return Obj(output=[chamada], output_text="")

    monkeypatch.setattr(llm, "_criar", criar)
    assert llm.conversar("x", []) == "Desisto."
    assert len(escolhas) == llm.MAX_RODADAS + 1
