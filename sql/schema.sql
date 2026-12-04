-- =====================================================================
-- SEMA: schema do banco (Postgres / Neon)
--
-- Pode rodar mais de uma vez: só cria o que ainda não existe.
-- Ordem: rode este arquivo primeiro e depois sql/memoria_base.sql.
--
-- Datas e horas ficam em TIMESTAMPTZ (instante absoluto). A coluna
-- memoria_diario_v2.data é a data no fuso America/Sao_Paulo, calculada
-- pelo backend.
-- =====================================================================

-- ---------------------------------------------------------------------
-- Características fixas do SEMA (quem ele é). Vão para o prompt de
-- todas as conversas, na ordem da coluna "ordem".
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS memoria_base (
    chave       TEXT PRIMARY KEY,
    valor       TEXT        NOT NULL,
    ordem       INTEGER     NOT NULL DEFAULT 100,
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------
-- Usuários cadastrados. "memoria" é o que a pessoa contou sobre si no
-- cadastro; os fatos aprendidos nas conversas ficam em usuario_fatos.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS usuarios (
    id            SERIAL PRIMARY KEY,
    nome          TEXT        NOT NULL CHECK (length(btrim(nome)) BETWEEN 1 AND 60),
    pronome       TEXT        NOT NULL DEFAULT '',
    memoria       TEXT        NOT NULL DEFAULT '',
    criado_em     TIMESTAMPTZ NOT NULL DEFAULT now(),
    ultimo_acesso TIMESTAMPTZ
);

-- Dois usuários não podem ter o mesmo nome (sem diferenciar maiúsculas
-- nem espaços nas pontas).
CREATE UNIQUE INDEX IF NOT EXISTS usuarios_nome_unico
    ON usuarios (lower(btrim(nome)));

-- ---------------------------------------------------------------------
-- Fatos sobre o usuário extraídos das conversas ao fim de cada sessão
-- (ex.: "estuda eletrônica no SENAI", "tem um gato chamado Bit").
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS usuario_fatos (
    id          BIGSERIAL PRIMARY KEY,
    usuario_id  INTEGER     NOT NULL REFERENCES usuarios (id) ON DELETE CASCADE,
    fato        TEXT        NOT NULL CHECK (length(btrim(fato)) BETWEEN 1 AND 300),
    criado_em   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS usuario_fatos_unico
    ON usuario_fatos (usuario_id, lower(btrim(fato)));

-- ---------------------------------------------------------------------
-- Sessões de conversa. Só usuários cadastrados têm sessão gravada:
-- visitantes ficam apenas na memória do servidor e não salvam nada.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS sessoes (
    id               UUID PRIMARY KEY,
    usuario_id       INTEGER     NOT NULL REFERENCES usuarios (id) ON DELETE CASCADE,
    iniciada_em      TIMESTAMPTZ NOT NULL DEFAULT now(),
    ultima_atividade TIMESTAMPTZ NOT NULL DEFAULT now(),
    encerrada_em     TIMESTAMPTZ,
    -- 'sair', 'trocar_usuario' ou 'inatividade'
    motivo_encerramento TEXT,
    -- já gerou resumo do diário e atualizou o perfil
    processada       BOOLEAN     NOT NULL DEFAULT false,
    -- tentativas de processamento que falharam (desiste depois de algumas)
    tentativas       INTEGER     NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS sessoes_abertas
    ON sessoes (ultima_atividade) WHERE encerrada_em IS NULL;

CREATE INDEX IF NOT EXISTS sessoes_pendentes
    ON sessoes (encerrada_em) WHERE encerrada_em IS NOT NULL AND NOT processada;

-- ---------------------------------------------------------------------
-- Cada mensagem é gravada assim que acontece (não se perde se o servidor
-- reiniciar no meio da conversa).
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mensagens (
    id         BIGSERIAL PRIMARY KEY,
    sessao_id  UUID        NOT NULL REFERENCES sessoes (id) ON DELETE CASCADE,
    papel      TEXT        NOT NULL CHECK (papel IN ('user', 'assistant')),
    conteudo   TEXT        NOT NULL,
    criado_em  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS mensagens_por_sessao
    ON mensagens (sessao_id, id);

-- ---------------------------------------------------------------------
-- Diário: um resumo curto por sessão encerrada. Antes guardava a conversa
-- inteira, uma linha por dia; agora guarda só o resumo, uma linha por sessão.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS memoria_diario_v2 (
    id          BIGSERIAL PRIMARY KEY,
    usuario_id  INTEGER     NOT NULL REFERENCES usuarios (id) ON DELETE CASCADE,
    sessao_id   UUID        UNIQUE REFERENCES sessoes (id) ON DELETE SET NULL,
    data        DATE        NOT NULL,
    conteudo    TEXT        NOT NULL,
    criado_em   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS diario_por_usuario
    ON memoria_diario_v2 (usuario_id, criado_em DESC);
