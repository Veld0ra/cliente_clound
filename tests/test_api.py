import logging
import uuid

import llm
from db import conexao
from sessoes import sessoes


def criar(api, nome="Ana", **extra):
    r = api.post("/usuarios", json={"nome": nome, "pronome": "ela", "memoria": "Gosta de robôs", **extra})
    assert r.status_code == 201, r.text
    return r.json()


def abrir(api, **corpo):
    r = api.post("/sessoes", json=corpo)
    assert r.status_code == 201, r.text
    return r.json()["session_id"]


def test_saude_sem_chave(api):
    del api.headers["X-API-Key"]
    assert api.get("/").json() == {"status": "online"}


def test_chave_obrigatoria(api):
    del api.headers["X-API-Key"]
    assert api.get("/usuarios").status_code == 401
    assert api.get("/usuarios", headers={"X-API-Key": "errada"}).status_code == 401
    assert api.post("/chat", json={"session_id": str(uuid.uuid4()), "texto": "oi"}).status_code == 401


def test_cadastro_e_nome_repetido(api):
    u = criar(api)
    assert u == {"id": 1, "nome": "Ana", "pronome": "ela"}
    assert api.post("/usuarios", json={"nome": " ana "}).status_code == 409
    assert api.post("/usuarios", json={"nome": "   "}).status_code == 422
    assert [x["nome"] for x in api.get("/usuarios").json()] == ["Ana"]


def test_sessao_pedido_invalido(api):
    assert api.post("/sessoes", json={}).status_code == 422
    assert api.post("/sessoes", json={"usuario_id": 1, "visitante": True}).status_code == 422
    assert api.post("/sessoes", json={"usuario_id": 999}).status_code == 404


def test_chat_usuario_grava_na_hora_e_usa_lista(api, ia):
    u = criar(api)
    sid = abrir(api, usuario_id=u["id"])
    assert api.post("/chat", json={"session_id": sid, "texto": "oi"}).json()["resposta"] == "resposta 1"
    api.post("/chat", json={"session_id": sid, "texto": "tudo bem?"})

    with conexao() as conn:
        msgs = conn.execute("SELECT papel, conteudo FROM mensagens ORDER BY id").fetchall()
    assert [(m["papel"], m["conteudo"]) for m in msgs] == [
        ("user", "oi"), ("assistant", "resposta 1"), ("user", "tudo bem?"), ("assistant", "resposta 2"),
    ]
    ultima = ia.chamadas[-1]
    assert ultima["mensagens"] == [
        {"role": "user", "content": "oi"},
        {"role": "assistant", "content": "resposta 1"},
        {"role": "user", "content": "tudo bem?"},
    ]
    instr = ultima["instrucoes"]
    assert "Você não é um assistente" in instr          # personalidade do instrucoes.py
    assert "Nome: Ana" in instr and "Gosta de robôs" in instr
    assert "horário de Brasília" in instr


def test_sessoes_separadas(api, ia):
    a = abrir(api, usuario_id=criar(api, "Ana")["id"])
    b = abrir(api, usuario_id=criar(api, "Bia")["id"])
    api.post("/chat", json={"session_id": a, "texto": "sou a Ana"})
    api.post("/chat", json={"session_id": b, "texto": "sou a Bia"})
    assert ia.chamadas[1]["mensagens"] == [{"role": "user", "content": "sou a Bia"}]
    assert "Nome: Bia" in ia.chamadas[1]["instrucoes"]


def test_visitante_nao_salva_nada(api, ia):
    sid = abrir(api, visitante=True)
    api.post("/chat", json={"session_id": sid, "texto": "segredo"})
    assert "visitante" in ia.chamadas[0]["instrucoes"]
    with conexao() as conn:
        assert conn.execute("SELECT count(*) n FROM mensagens").fetchone()["n"] == 0
        assert conn.execute("SELECT count(*) n FROM sessoes").fetchone()["n"] == 0
    assert api.post(f"/sessoes/{sid}/encerrar").json() == {"status": "encerrada"}
    assert api.post("/chat", json={"session_id": sid, "texto": "oi"}).status_code == 404


def test_encerrar_e_comandos(api):
    sid = abrir(api, usuario_id=criar(api)["id"])
    r = api.post("/chat", json={"session_id": sid, "texto": "/trocar usuario"})
    assert r.json()["encerrada"] is True
    with conexao() as conn:
        s = conn.execute("SELECT motivo_encerramento, encerrada_em FROM sessoes").fetchone()
    assert s["motivo_encerramento"] == "trocar_usuario" and s["encerrada_em"]
    assert api.post(f"/sessoes/{sid}/encerrar").json() == {"status": "ja_encerrada"}
    assert api.post("/chat", json={"session_id": sid, "texto": "oi"}).status_code == 404


def test_recarrega_depois_de_reiniciar(api, ia):
    sid = abrir(api, usuario_id=criar(api)["id"])
    api.post("/chat", json={"session_id": sid, "texto": "lembra disso"})
    sessoes._sessoes.clear()  # simula o servidor reiniciando
    assert api.post("/chat", json={"session_id": sid, "texto": "e agora?"}).status_code == 200
    assert ia.chamadas[-1]["mensagens"][0] == {"role": "user", "content": "lembra disso"}


def test_inatividade(api):
    sid = abrir(api, usuario_id=criar(api)["id"])
    sessoes._sessoes[sid].ultima_atividade -= 3600
    with conexao() as conn:
        conn.execute("UPDATE sessoes SET ultima_atividade = now() - interval '1 hour'")
    assert sessoes.varrer_inativas() == 1
    with conexao() as conn:
        assert conn.execute("SELECT motivo_encerramento m FROM sessoes").fetchone()["m"] == "inatividade"
    assert api.post("/chat", json={"session_id": sid, "texto": "oi"}).status_code == 404


def test_erros_da_ia_viram_status(api, ia):
    sid = abrir(api, visitante=True)
    ia.erro = llm.ErroIA(504, "A IA demorou demais para responder. Tente de novo.")
    r = api.post("/chat", json={"session_id": sid, "texto": "oi"})
    assert r.status_code == 504 and "demorou" in r.json()["detail"]


def test_validacoes_de_chat(api):
    sid = abrir(api, visitante=True)
    assert api.post("/chat", json={"session_id": sid, "texto": "   "}).status_code == 422
    assert api.post("/chat", json={"session_id": "nao-e-uuid", "texto": "oi"}).status_code == 422
    assert api.post("/chat", json={"session_id": sid, "texto": "x" * 5000}).status_code == 413
    assert api.post("/chat", json={"session_id": str(uuid.uuid4()), "texto": "oi"}).status_code == 404


def test_logs_sem_conteudo(api, caplog):
    caplog.set_level(logging.DEBUG)
    sid = abrir(api, usuario_id=criar(api)["id"])
    api.post("/chat", json={"session_id": sid, "texto": "frase-secreta-xyz"})
    api.post(f"/sessoes/{sid}/encerrar")
    assert "frase-secreta-xyz" not in caplog.text
    assert "resposta 1" not in caplog.text
