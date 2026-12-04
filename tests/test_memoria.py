import config
import llm
from db import conexao
from processamento import processador, processar_sessao
from sessoes import sessoes
from test_api import abrir, criar


def conversar(api, sid, *textos):
    for t in textos:
        assert api.post("/chat", json={"session_id": sid, "texto": t}).status_code == 200


def sair(api, sid, motivo="sair"):
    assert api.post(f"/sessoes/{sid}/encerrar", json={"motivo": motivo}).json()["status"] == "encerrada"
    processador.aguardar()


def consulta(sql, *params):
    with conexao() as conn:
        return conn.execute(sql, params).fetchall()


def test_sair_gera_resumo_e_fatos_e_proxima_sessao_lembra(api, ia):
    u = criar(api)
    sid = abrir(api, usuario_id=u["id"])
    conversar(api, sid, "estou estudando eletrônica no SENAI", "tenho um gato chamado Bit")
    ia.memoria = {
        "resumo": "Ana contou do curso e do gato.",
        "novos_fatos": ["estuda eletrônica no SENAI", "tem um gato chamado Bit"],
        "fatos_obsoletos": [],
    }
    sair(api, sid)

    entrada = ia.memorias[0]["texto"]
    assert "Pessoa: tenho um gato chamado Bit" in entrada and "SEMA: resposta 1" in entrada
    assert consulta("SELECT conteudo FROM memoria_diario_v2")[0]["conteudo"] == "Ana contou do curso e do gato."
    assert [f["fato"] for f in consulta("SELECT fato FROM usuario_fatos ORDER BY id")] == [
        "estuda eletrônica no SENAI", "tem um gato chamado Bit",
    ]
    assert consulta("SELECT processada FROM sessoes")[0]["processada"] is True

    # Nova sessão: o prompt leva perfil + resumos + só as mensagens novas.
    sid2 = abrir(api, usuario_id=u["id"])
    conversar(api, sid2, "lembra de mim?")
    chamada = ia.chamadas[-1]
    assert "- tem um gato chamado Bit" in chamada["instrucoes"]
    assert "Ana contou do curso e do gato." in chamada["instrucoes"]
    assert chamada["mensagens"] == [{"role": "user", "content": "lembra de mim?"}]


def test_trocar_usuario_e_inatividade_tambem_processam(api, ia):
    u = criar(api)
    a = abrir(api, usuario_id=u["id"])
    conversar(api, a, "oi")
    sair(api, a, "trocar_usuario")
    b = abrir(api, usuario_id=u["id"])
    conversar(api, b, "oi de novo")
    sessoes._sessoes[b].ultima_atividade -= 3600
    sessoes.varrer_inativas()
    processador.aguardar()
    assert len(consulta("SELECT id FROM memoria_diario_v2")) == 2


def test_visitante_nao_salva_nada(api, ia):
    sid = abrir(api, visitante=True)
    conversar(api, sid, "meu nome é Carlos e moro em Curitiba")
    sair(api, sid)
    assert ia.memorias == []
    for tabela in ("sessoes", "mensagens", "memoria_diario_v2", "usuario_fatos"):
        assert consulta(f"SELECT count(*) n FROM {tabela}")[0]["n"] == 0


def test_fatos_obsoletos_duplicados_e_limites(api, ia):
    u = criar(api)
    with conexao() as conn:
        conn.execute("INSERT INTO usuario_fatos (usuario_id, fato) VALUES (1, 'estuda mecânica'), (1, 'gosta de café')")
    outro = criar(api, "Bia")
    with conexao() as conn:
        conn.execute("INSERT INTO usuario_fatos (usuario_id, fato) VALUES (%s, 'fato da Bia')", (outro["id"],))

    sid = abrir(api, usuario_id=u["id"])
    conversar(api, sid, "mudei para eletrônica")
    ia.memoria = {
        "resumo": "  Ana   mudou de curso. ",
        "novos_fatos": ["estuda eletrônica", "Gosta de café.", "estuda eletrônica", "", "x" * 400,
                        "f1", "f2", "f3", "f4", "f5"],
        "fatos_obsoletos": [1, 3, 999],  # 3 é da Bia, 999 não existe
    }
    sair(api, sid)

    assert "[1] estuda mecânica" in ia.memorias[0]["texto"]
    fatos = [f["fato"] for f in consulta("SELECT fato FROM usuario_fatos WHERE usuario_id = 1 ORDER BY id")]
    assert fatos == ["gosta de café", "estuda eletrônica", "f1", "f2", "f3", "f4"]  # máx. 5 novos
    assert consulta("SELECT fato FROM usuario_fatos WHERE usuario_id = %s", outro["id"])[0]["fato"] == "fato da Bia"
    assert consulta("SELECT conteudo FROM memoria_diario_v2")[0]["conteudo"] == "Ana mudou de curso."


def test_falha_da_ia_tenta_de_novo_e_desiste(api, ia):
    sid = abrir(api, usuario_id=criar(api)["id"])
    conversar(api, sid, "oi")
    ia.erro_memoria = llm.ErroIA(503, "limite")
    sair(api, sid)
    assert consulta("SELECT processada, tentativas FROM sessoes")[0] == {"processada": False, "tentativas": 1}

    for _ in range(5):
        processador.enfileirar_pendentes()
        processador.aguardar()
    assert consulta("SELECT tentativas FROM sessoes")[0]["tentativas"] == config.TENTATIVAS_MAX

    ia.erro_memoria = None
    with conexao() as conn:
        conn.execute("UPDATE sessoes SET tentativas = 0")
    processador.enfileirar_pendentes()
    processador.aguardar()
    assert consulta("SELECT processada FROM sessoes")[0]["processada"] is True


def test_sessao_sem_mensagens_nao_chama_ia(api, ia):
    sid = abrir(api, usuario_id=criar(api)["id"])
    sair(api, sid)
    assert ia.memorias == []
    assert consulta("SELECT processada FROM sessoes")[0]["processada"] is True
    assert consulta("SELECT count(*) n FROM memoria_diario_v2")[0]["n"] == 0


def test_nao_processa_duas_vezes(api, ia):
    sid = abrir(api, usuario_id=criar(api)["id"])
    conversar(api, sid, "oi")
    sair(api, sid)
    assert processar_sessao(sid) == "ignorada"
    assert len(ia.memorias) == 1


def test_prompt_leva_so_os_ultimos_resumos(api, ia):
    u = criar(api)
    with conexao() as conn:
        for i in range(8):
            conn.execute(
                "INSERT INTO memoria_diario_v2 (usuario_id, data, conteudo, criado_em) "
                "VALUES (1, current_date, %s, now() - make_interval(days => %s))",
                (f"resumo-{i}", 8 - i),
            )
    sid = abrir(api, usuario_id=u["id"])
    conversar(api, sid, "oi")
    instr = ia.chamadas[-1]["instrucoes"]
    presentes = [i for i in range(8) if f"resumo-{i}" in instr]
    assert presentes == list(range(8 - config.RESUMOS_NO_PROMPT, 8))
    assert instr.index("resumo-3") < instr.index("resumo-7")  # do mais antigo ao mais recente
