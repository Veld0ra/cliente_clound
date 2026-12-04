"""Memória de longo prazo: o que acontece quando uma sessão termina.

Quando uma sessão de usuário é encerrada (/sair, /trocar usuario ou
inatividade), ela entra numa fila. Uma thread de fundo pega cada sessão,
pede à IA, numa única chamada:
  - um resumo curto da conversa, que vai para o diário (memoria_diario_v2);
  - os fatos novos sobre a pessoa e quais fatos antigos deixaram de valer,
    para atualizar o perfil (usuario_fatos);
e grava tudo numa transação só.

Se o servidor cair ou a IA falhar, a sessão continua marcada como não
processada e é tentada de novo depois (até TENTATIVAS_MAX vezes).
Visitantes nunca chegam aqui: não têm sessão no banco.
"""

import logging
import queue
import threading

import config
import llm
from db import conexao

log = logging.getLogger("sema.processamento")

INSTRUCOES_MEMORIA = """
Você cuida da memória de longo prazo da SEMA, uma assistente robótica que
conversa com pessoas. Vai receber o perfil atual de uma pessoa e uma conversa
que acabou de terminar entre ela e a SEMA. Devolva:

resumo: 1 a 3 frases curtas, em português, do ponto de vista da SEMA, com o que
vale lembrar na próxima conversa (assuntos, decisões, planos, como a pessoa
estava). Escreva em terceira pessoa sobre a pessoa ("Ana contou que...").
Se não houve nada além de cumprimentos, devolva uma frase bem curta dizendo isso.

novos_fatos: fatos duradouros sobre a pessoa que apareceram nesta conversa e
ainda não estão no perfil (estudos, trabalho, gostos, projetos, pessoas e
bichos próximos, planos com data). Cada fato é uma frase curta e independente,
sem o nome da pessoa no começo (ex.: "estuda eletrônica no SENAI"). No máximo
{max_novos}. Não registre:
- coisas passageiras ("está com fome agora");
- fatos sobre a SEMA ou opiniões da SEMA;
- o que já está no perfil, mesmo com outras palavras;
- senhas, documentos, endereços, dados bancários ou de saúde, a menos que a
  pessoa tenha pedido explicitamente para a SEMA lembrar.
Se não houver nada novo, devolva lista vazia.

fatos_obsoletos: números (id) dos fatos do perfil que esta conversa mostrou
estarem errados ou desatualizados (ex.: a pessoa mudou de curso). Só inclua
quando a conversa deixar isso claro. Normalmente a lista é vazia.
""".strip()

SCHEMA = {
    "type": "object",
    "properties": {
        "resumo": {"type": "string"},
        "novos_fatos": {"type": "array", "items": {"type": "string"}},
        "fatos_obsoletos": {"type": "array", "items": {"type": "integer"}},
    },
    "required": ["resumo", "novos_fatos", "fatos_obsoletos"],
    "additionalProperties": False,
}


def _montar_entrada(usuario: dict, fatos: list[dict], mensagens: list[dict]) -> str:
    perfil = [f"Nome: {usuario['nome']}"]
    if usuario["memoria"]:
        perfil.append(f"Contou no cadastro: {usuario['memoria']}")
    if fatos:
        perfil.append("Fatos já conhecidos:")
        perfil += [f"  [{f['id']}] {f['fato']}" for f in fatos]
    else:
        perfil.append("Fatos já conhecidos: nenhum")

    linhas = [
        f"{'Pessoa' if m['papel'] == 'user' else 'SEMA'}: {m['conteudo']}" for m in mensagens
    ]
    conversa = "\n".join(linhas)
    if len(conversa) > config.CONVERSA_MAX_CHARS:
        conversa = "[início da conversa omitido]\n" + conversa[-config.CONVERSA_MAX_CHARS:]

    return "PERFIL ATUAL\n" + "\n".join(perfil) + "\n\nCONVERSA\n" + conversa


def _limpar_fatos(novos: list, existentes: list[dict]) -> list[str]:
    conhecidos = {f["fato"].strip().lower() for f in existentes}
    limpos = []
    for fato in novos:
        if not isinstance(fato, str):
            continue
        fato = " ".join(fato.split()).rstrip(".")
        if not fato or len(fato) > 300 or fato.lower() in conhecidos:
            continue
        conhecidos.add(fato.lower())
        limpos.append(fato)
    return limpos[: config.FATOS_NOVOS_MAX]


def processar_sessao(sessao_id: str) -> str:
    """Gera o resumo e atualiza os fatos. Devolve o que aconteceu."""
    with conexao() as conn:
        sessao = conn.execute(
            """
            SELECT s.usuario_id, s.processada, s.tentativas, s.encerrada_em,
                   (s.iniciada_em AT TIME ZONE 'America/Sao_Paulo')::date AS data,
                   u.nome, u.memoria
            FROM sessoes s JOIN usuarios u ON u.id = s.usuario_id
            WHERE s.id = %s
            """,
            (sessao_id,),
        ).fetchone()
        if not sessao or sessao["processada"] or sessao["encerrada_em"] is None:
            return "ignorada"
        mensagens = conn.execute(
            "SELECT papel, conteudo FROM mensagens WHERE sessao_id = %s ORDER BY id",
            (sessao_id,),
        ).fetchall()
        fatos = conn.execute(
            "SELECT id, fato FROM usuario_fatos WHERE usuario_id = %s ORDER BY id",
            (sessao["usuario_id"],),
        ).fetchall()

    if not any(m["papel"] == "user" for m in mensagens):
        with conexao() as conn:
            conn.execute("UPDATE sessoes SET processada = true WHERE id = %s", (sessao_id,))
        return "vazia"

    try:
        resultado = llm.gerar_json(
            INSTRUCOES_MEMORIA.format(max_novos=config.FATOS_NOVOS_MAX),
            _montar_entrada(sessao, fatos, mensagens),
            nome="memoria_da_sessao",
            schema=SCHEMA,
            esforco=config.ESFORCO_MEMORIA,
        )
    except llm.ErroIA:
        with conexao() as conn:
            conn.execute(
                "UPDATE sessoes SET tentativas = tentativas + 1 WHERE id = %s", (sessao_id,)
            )
        log.warning("Sessão %s: falha ao resumir (tentativa %s)", sessao_id[:8], sessao["tentativas"] + 1)
        return "falhou"

    resumo = " ".join(str(resultado.get("resumo", "")).split())[:1000]
    novos = _limpar_fatos(resultado.get("novos_fatos") or [], fatos)
    ids_validos = {f["id"] for f in fatos}
    obsoletos = [i for i in resultado.get("fatos_obsoletos") or [] if i in ids_validos]
    usuario_id = sessao["usuario_id"]

    with conexao() as conn:
        # Marca primeiro: se outra thread já processou, desiste sem gravar.
        marcou = conn.execute(
            "UPDATE sessoes SET processada = true WHERE id = %s AND NOT processada RETURNING id",
            (sessao_id,),
        ).fetchone()
        if not marcou:
            return "ignorada"
        if resumo:
            conn.execute(
                """
                INSERT INTO memoria_diario_v2 (usuario_id, sessao_id, data, conteudo)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (sessao_id) DO NOTHING
                """,
                (usuario_id, sessao_id, sessao["data"], resumo),
            )
        if obsoletos:
            conn.execute(
                "DELETE FROM usuario_fatos WHERE usuario_id = %s AND id = ANY(%s)",
                (usuario_id, obsoletos),
            )
        for fato in novos:
            conn.execute(
                """
                INSERT INTO usuario_fatos (usuario_id, fato) VALUES (%s, %s)
                ON CONFLICT (usuario_id, lower(btrim(fato))) DO NOTHING
                """,
                (usuario_id, fato),
            )
        # Limite de fatos por pessoa: os mais antigos saem.
        conn.execute(
            """
            DELETE FROM usuario_fatos
            WHERE usuario_id = %s AND id NOT IN (
                SELECT id FROM usuario_fatos WHERE usuario_id = %s
                ORDER BY id DESC LIMIT %s
            )
            """,
            (usuario_id, usuario_id, config.FATOS_MAX),
        )

    log.info(
        "Sessão %s processada: %s mensagens, %s fato(s) novo(s), %s removido(s)",
        sessao_id[:8], len(mensagens), len(novos), len(obsoletos),
    )
    return "ok"


class Processador:
    """Fila com uma thread que processa as sessões encerradas, uma por vez."""

    def __init__(self):
        self._fila: queue.Queue[str] = queue.Queue()
        self._na_fila: set[str] = set()
        self._trava = threading.Lock()
        self._parar = threading.Event()
        self._thread: threading.Thread | None = None

    def iniciar(self) -> None:
        self._parar.clear()
        self._thread = threading.Thread(target=self._laco, name="memoria", daemon=True)
        self._thread.start()

    def parar(self) -> None:
        self._parar.set()
        if self._thread:
            self._thread.join(timeout=5)

    def enfileirar(self, sessao_id: str) -> None:
        with self._trava:
            if sessao_id in self._na_fila:
                return
            self._na_fila.add(sessao_id)
        self._fila.put(sessao_id)

    def enfileirar_pendentes(self) -> None:
        """Retoma sessões encerradas que ainda não foram processadas."""
        with conexao() as conn:
            linhas = conn.execute(
                """
                SELECT id FROM sessoes
                WHERE encerrada_em IS NOT NULL AND NOT processada AND tentativas < %s
                ORDER BY encerrada_em LIMIT 50
                """,
                (config.TENTATIVAS_MAX,),
            ).fetchall()
        for linha in linhas:
            self.enfileirar(str(linha["id"]))

    def aguardar(self) -> None:
        """Espera a fila esvaziar (usado nos testes)."""
        self._fila.join()

    @staticmethod
    def _contar_falha(sessao_id: str) -> None:
        try:
            with conexao() as conn:
                conn.execute(
                    "UPDATE sessoes SET tentativas = tentativas + 1 WHERE id = %s", (sessao_id,)
                )
        except Exception:
            pass  # banco fora do ar: tenta de novo na próxima volta

    def _laco(self) -> None:
        while not self._parar.is_set():
            try:
                sessao_id = self._fila.get(timeout=1)
            except queue.Empty:
                continue
            try:
                processar_sessao(sessao_id)
            except Exception as e:
                log.error("Sessão %s: erro ao processar (%s)", sessao_id[:8], type(e).__name__)
                self._contar_falha(sessao_id)
            finally:
                with self._trava:
                    self._na_fila.discard(sessao_id)
                self._fila.task_done()


processador = Processador()
