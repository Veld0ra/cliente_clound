"""Sessões de conversa identificadas por session_id.

Cada cliente abre uma sessão (usuário cadastrado ou visitante) e manda as
mensagens com o session_id dela. Nada de variáveis globais por usuário:
duas pessoas conversando ao mesmo tempo não se misturam.

- Usuário cadastrado: a sessão e cada mensagem são gravadas no banco na
  hora. Se o servidor reiniciar, a sessão é recarregada do banco.
- Visitante: tudo fica só na memória do servidor e some ao encerrar.
"""

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field

import config
import memoria
from db import conexao

log = logging.getLogger("sema.sessoes")

MOTIVOS = ("sair", "trocar_usuario", "inatividade")


class SessaoNaoEncontrada(Exception):
    pass


class UsuarioNaoEncontrado(Exception):
    pass


class SessaoOcupada(Exception):
    pass


@dataclass
class Sessao:
    id: str
    tipo: str  # "usuario" ou "visitante"
    usuario_id: int | None = None
    nome: str = "Visitante"
    pronome: str = ""
    memoria: str = ""
    fatos: list[str] = field(default_factory=list)
    resumos: list[dict] = field(default_factory=list)
    historico: list[dict] = field(default_factory=list)
    ultima_atividade: float = field(default_factory=time.monotonic)
    encerrada: bool = False
    trava: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def curto(self) -> str:
        """Pedaço do id para os logs (sem dados da conversa)."""
        return self.id[:8]


class GerenciadorSessoes:
    def __init__(self):
        self._sessoes: dict[str, Sessao] = {}
        self._trava = threading.Lock()
        # Chamado depois que uma sessão de usuário é encerrada (etapa 3:
        # resumo do diário e atualização do perfil).
        self.ao_encerrar = None

    # ------------------------------------------------------------------
    # Abrir
    # ------------------------------------------------------------------
    def abrir_visitante(self) -> Sessao:
        sessao = Sessao(id=str(uuid.uuid4()), tipo="visitante")
        with self._trava:
            self._sessoes[sessao.id] = sessao
        log.info("Sessão %s aberta (visitante)", sessao.curto)
        return sessao

    def abrir_usuario(self, usuario_id: int) -> Sessao:
        sessao_id = str(uuid.uuid4())
        with conexao() as conn:
            usuario = conn.execute(
                """
                UPDATE usuarios SET ultimo_acesso = now()
                WHERE id = %s
                RETURNING id, nome, pronome, memoria
                """,
                (usuario_id,),
            ).fetchone()
            if not usuario:
                raise UsuarioNaoEncontrado
            conn.execute(
                "INSERT INTO sessoes (id, usuario_id) VALUES (%s, %s)",
                (sessao_id, usuario_id),
            )

        sessao = self._montar(sessao_id, usuario, historico=[])
        with self._trava:
            self._sessoes[sessao.id] = sessao
        log.info("Sessão %s aberta (usuário %s)", sessao.curto, usuario_id)
        return sessao

    def _montar(self, sessao_id: str, usuario: dict, historico: list[dict]) -> Sessao:
        return Sessao(
            id=sessao_id,
            tipo="usuario",
            usuario_id=usuario["id"],
            nome=usuario["nome"],
            pronome=usuario["pronome"],
            memoria=usuario["memoria"],
            fatos=memoria.carregar_fatos(usuario["id"]),
            resumos=memoria.carregar_resumos(usuario["id"]),
            historico=historico,
        )

    # ------------------------------------------------------------------
    # Buscar
    # ------------------------------------------------------------------
    def obter(self, sessao_id: str) -> Sessao:
        with self._trava:
            sessao = self._sessoes.get(sessao_id)
        if sessao:
            return sessao
        # Não está na memória: o servidor pode ter reiniciado. Sessões de
        # usuário ainda abertas no banco voltam com as mensagens recentes.
        sessao = self._recarregar(sessao_id)
        if not sessao:
            raise SessaoNaoEncontrada
        with self._trava:
            # Outra requisição pode ter recarregado ao mesmo tempo.
            sessao = self._sessoes.setdefault(sessao_id, sessao)
        log.info("Sessão %s recarregada do banco", sessao.curto)
        return sessao

    def _recarregar(self, sessao_id: str) -> Sessao | None:
        with conexao() as conn:
            usuario = conn.execute(
                """
                SELECT u.id, u.nome, u.pronome, u.memoria
                FROM sessoes s JOIN usuarios u ON u.id = s.usuario_id
                WHERE s.id = %s
                  AND s.encerrada_em IS NULL
                  AND s.ultima_atividade > now() - make_interval(mins => %s)
                """,
                (sessao_id, config.INATIVIDADE_MIN),
            ).fetchone()
            if not usuario:
                return None
            linhas = conn.execute(
                """
                SELECT papel, conteudo FROM mensagens
                WHERE sessao_id = %s ORDER BY id DESC LIMIT %s
                """,
                (sessao_id, config.MENSAGENS_NO_PROMPT),
            ).fetchall()
        historico = [{"role": l["papel"], "content": l["conteudo"]} for l in reversed(linhas)]
        return self._montar(sessao_id, usuario, historico)

    # ------------------------------------------------------------------
    # Mensagens
    # ------------------------------------------------------------------
    def registrar(self, sessao: Sessao, papel: str, texto: str) -> None:
        """Guarda a mensagem na sessão e, se for usuário, no banco na hora.

        Deve ser chamado com sessao.trava adquirida.
        """
        if sessao.tipo == "usuario":
            with conexao() as conn:
                conn.execute(
                    "INSERT INTO mensagens (sessao_id, papel, conteudo) VALUES (%s, %s, %s)",
                    (sessao.id, papel, texto),
                )
                conn.execute(
                    "UPDATE sessoes SET ultima_atividade = now() WHERE id = %s",
                    (sessao.id,),
                )
        sessao.historico.append({"role": papel, "content": texto})
        del sessao.historico[: -config.MENSAGENS_NO_PROMPT]
        sessao.ultima_atividade = time.monotonic()

    # ------------------------------------------------------------------
    # Encerrar
    # ------------------------------------------------------------------
    def encerrar(self, sessao_id: str, motivo: str, espera: float = 120) -> bool:
        """Encerra a sessão. Devolve False se ela já estava encerrada ou não existe."""
        with self._trava:
            sessao = self._sessoes.get(sessao_id)

        if sessao:
            # Espera uma resposta em andamento terminar antes de fechar.
            pegou = sessao.trava.acquire(timeout=espera)
            try:
                with self._trava:
                    self._sessoes.pop(sessao_id, None)
                if sessao.encerrada:
                    return False
                sessao.encerrada = True
            finally:
                if pegou:
                    sessao.trava.release()
            if sessao.tipo == "visitante":
                log.info("Sessão %s encerrada (%s, visitante)", sessao.curto, motivo)
                return True

        with conexao() as conn:
            linha = conn.execute(
                """
                UPDATE sessoes
                SET encerrada_em = now(), motivo_encerramento = %s
                WHERE id = %s AND encerrada_em IS NULL
                RETURNING id
                """,
                (motivo, sessao_id),
            ).fetchone()
        if not linha:
            return False

        log.info("Sessão %s encerrada (%s)", sessao_id[:8], motivo)
        self._notificar_encerramento(sessao_id)
        return True

    def _notificar_encerramento(self, sessao_id: str) -> None:
        if self.ao_encerrar:
            try:
                self.ao_encerrar(sessao_id)
            except Exception:
                log.exception("Falha no pós-encerramento da sessão %s", sessao_id[:8])

    def varrer_inativas(self) -> int:
        """Encerra sessões paradas há mais de INATIVIDADE_MIN minutos."""
        limite = config.INATIVIDADE_MIN * 60
        agora = time.monotonic()
        with self._trava:
            paradas = [
                s for s in self._sessoes.values() if agora - s.ultima_atividade > limite
            ]
        total = 0
        for sessao in paradas:
            # Pula quem está no meio de uma resposta.
            if sessao.trava.locked():
                continue
            if self.encerrar(sessao.id, "inatividade", espera=0):
                total += 1

        # Sessões abertas no banco que ninguém tem na memória (ficaram para
        # trás num reinício do servidor).
        with conexao() as conn:
            linhas = conn.execute(
                """
                UPDATE sessoes
                SET encerrada_em = now(), motivo_encerramento = 'inatividade'
                WHERE encerrada_em IS NULL
                  AND ultima_atividade < now() - make_interval(mins => %s)
                RETURNING id
                """,
                (config.INATIVIDADE_MIN,),
            ).fetchall()
        for linha in linhas:
            sessao_id = str(linha["id"])
            with self._trava:
                self._sessoes.pop(sessao_id, None)
            log.info("Sessão %s encerrada (inatividade, órfã)", sessao_id[:8])
            self._notificar_encerramento(sessao_id)
        return total + len(linhas)

    def quantidade(self) -> int:
        with self._trava:
            return len(self._sessoes)


sessoes = GerenciadorSessoes()
