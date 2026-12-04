"""Consulta ao SEMAP (guia do SENAI) pela API REST do Supabase.

Só lê tabelas e colunas liberadas para visitantes sem login. Nada de e-mail,
telefone, alunos ou turmas. Usa só a biblioteca padrão.

As funções de busca são oferecidas à IA como ferramentas (FERRAMENTAS) e
executadas por executar().
"""

import json
import logging
import re
import threading
import time
import unicodedata
import urllib.parse
import urllib.request

import config

log = logging.getLogger("sema.semap")

CACHE_SEG = 600
MAX_RESULTADOS = 8

# As únicas tabelas e colunas que a SEMA lê.
TABELAS = {
    "rooms": "name,number,block,floor,category",
    "teachers_public": "name,role,area,course,subjects,location,office_hours,is_coordinator",
    "sectors": "name,description,location,floor,hours",
    "blocks": "name,code,description",
}

INSTRUCOES = """# SENAI (SEMAP)

Você consulta o SEMAP, o guia do SENAI, pelas ferramentas de busca.

* Antes de responder qualquer pergunta sobre o SENAI (salas, blocos, andares, professores, setores, horários), use as buscas. Não responda de memória.
* Nunca invente sala, bloco, andar, professor ou horário. Use só o que a busca devolveu.
* Se não achar, diga que não achou no SEMAP. Se a busca der erro, diga que não conseguiu consultar o SEMAP agora.
* Responda curto e do seu jeito, com a informação clara. Exemplo: "A D-38 fica no Bloco D, no 2º andar."
"""


class ErroSemap(Exception):
    pass


# ----------------------------------------------------------------------
# Leitura com cache
# ----------------------------------------------------------------------
_cache: dict[str, tuple[float, list[dict]]] = {}
_trava = threading.Lock()


def _baixar(tabela: str) -> list[dict]:
    if not (config.SEMAP_URL and config.SEMAP_KEY):
        raise ErroSemap("SEMAP_SUPABASE_URL ou SEMAP_SUPABASE_KEY não configurada")
    consulta = urllib.parse.urlencode({"select": TABELAS[tabela]})
    pedido = urllib.request.Request(
        f"{config.SEMAP_URL}/rest/v1/{tabela}?{consulta}",
        headers={"apikey": config.SEMAP_KEY, "Accept": "application/json"},
    )
    with urllib.request.urlopen(pedido, timeout=8) as r:
        return json.load(r)


def _linhas(tabela: str) -> list[dict]:
    with _trava:
        lida_em, linhas = _cache.get(tabela, (None, []))
        if lida_em is not None and time.monotonic() - lida_em < CACHE_SEG:
            return linhas
        try:
            novas = _baixar(tabela)
        except (OSError, ValueError, ErroSemap) as e:
            log.warning("SEMAP: falha ao ler %s (%s)", tabela, type(e).__name__)
            if lida_em is not None:
                return linhas  # melhor dados velhos do que nenhum
            raise ErroSemap("não consegui consultar o SEMAP") from None
        _cache[tabela] = (time.monotonic(), novas)
        return novas


# ----------------------------------------------------------------------
# Comparação de textos
# ----------------------------------------------------------------------
_IGNORAR = {
    "a", "o", "as", "os", "de", "do", "da", "dos", "das", "e", "em", "no", "na",
    "sala", "salas", "bloco", "blocos", "professor", "professora", "professores",
    "prof", "setor", "setores", "aula", "aulas", "onde", "fica", "quem", "senai",
}
_CODIGO = re.compile(r"\b([a-z])[\s-]*0*(\d{1,3})\b")


def _normalizar(valor) -> str:
    if isinstance(valor, (list, tuple)):
        valor = " ".join(str(v) for v in valor)
    texto = unicodedata.normalize("NFD", str(valor or "").lower())
    return "".join(c for c in texto if not unicodedata.combining(c))


def _palavras(termo: str) -> list[str]:
    palavras = []
    for p in re.findall(r"[a-z0-9]+", _normalizar(termo)):
        if p in _IGNORAR:
            continue
        if p.startswith("laborat"):
            p = "lab"  # acha "Laboratório" e "Lab."
        elif len(p) > 4 and p.endswith("s"):
            p = p[:-1]
        palavras.append(p)
    return palavras


def _filtrar(linhas: list[dict], termo: str, campos: tuple[str, ...]) -> list[dict]:
    """Linhas com todas as palavras do termo; sem nenhuma, as que têm a maioria."""
    palavras = _palavras(termo)
    if not palavras:
        # Termo vazio lista tudo; termo só com palavras genéricas também.
        return list(linhas)
    pontuadas = []
    for linha in linhas:
        texto = " ".join(_normalizar(linha.get(c)) for c in campos)
        pontos = sum(
            bool(re.search(rf"\b{p}", texto)) if len(p) < 4 else p in texto for p in palavras
        )
        pontuadas.append((pontos, linha))
    todas = [l for pontos, l in pontuadas if pontos == len(palavras)]
    if todas:
        return todas
    return [l for pontos, l in pontuadas if pontos * 2 > len(palavras)]


def _codigo(valor) -> str | None:
    """'D38', 'd 38', 'sala D-38' -> 'D-38'."""
    achado = _CODIGO.search(_normalizar(valor))
    return f"{achado[1].upper()}-{int(achado[2])}" if achado else None


def _andar(valor) -> str | None:
    texto = str(valor or "").strip()
    if _normalizar(texto).startswith("planta"):
        return "térreo"
    achado = re.fullmatch(r"andar\s*(\d+)", _normalizar(texto))
    return f"{achado[1]}º andar" if achado else (texto or None)


def _resultado(linhas: list[dict]) -> dict:
    if not linhas:
        return {"total": 0, "aviso": "Nada encontrado no SEMAP."}
    limpas = [
        {k: v for k, v in linha.items() if v not in (None, "", [], False)}
        for linha in linhas[:MAX_RESULTADOS]
    ]
    return {"total": len(linhas), "resultados": limpas}


# ----------------------------------------------------------------------
# Buscas
# ----------------------------------------------------------------------
def buscar_salas(termo: str) -> dict:
    salas = _linhas("rooms")
    codigo = _codigo(termo)
    if codigo:
        achadas = [s for s in salas if _codigo(s.get("number")) == codigo]
    else:
        achadas = _filtrar(salas, termo, ("name", "number", "category"))
    return _resultado([
        {"nome": s.get("name"), "numero": s.get("number"), "bloco": s.get("block"),
         "andar": _andar(s.get("floor")), "categoria": s.get("category")}
        for s in achadas
    ])


def buscar_professores(termo: str) -> dict:
    professores = [
        {**p, "marca": "coordenador coordenadora" if p.get("is_coordinator") else ""}
        for p in _linhas("teachers_public")
    ]
    achados = _filtrar(professores, termo, ("name", "role", "area", "course", "subjects", "marca"))
    return _resultado([
        {"nome": p.get("name"), "cargo": p.get("role"), "area": p.get("area"),
         "curso": p.get("course"), "materias": p.get("subjects"), "local": p.get("location"),
         "horario_atendimento": p.get("office_hours"), "coordenador": p.get("is_coordinator")}
        for p in achados
    ])


def buscar_setores(termo: str) -> dict:
    achados = _filtrar(_linhas("sectors"), termo, ("name", "description"))
    return _resultado([
        {"nome": s.get("name"), "descricao": s.get("description"), "local": s.get("location"),
         "andar": _andar(s.get("floor")), "horario": s.get("hours")}
        for s in achados
    ])


def listar_blocos(termo: str = "") -> dict:
    blocos = _linhas("blocks")
    # "bloco A": a letra no fim é o código do bloco, não um artigo.
    letra = re.search(r"\b[a-z]$", _normalizar(termo).strip())
    if letra:
        fim = re.compile(rf"\b{letra[0]}$")
        achados = [
            b for b in blocos
            if fim.search(_normalizar(b.get("code"))) or fim.search(_normalizar(b.get("name")))
        ]
    else:
        achados = _filtrar(blocos, termo, ("name", "code", "description"))
    return _resultado([
        {"nome": b.get("name"), "codigo": b.get("code"), "descricao": b.get("description")}
        for b in achados
    ])


# ----------------------------------------------------------------------
# Ferramentas para a IA (function calling da Responses API)
# ----------------------------------------------------------------------
_FUNCOES = {
    "buscar_salas": buscar_salas,
    "buscar_professores": buscar_professores,
    "buscar_setores": buscar_setores,
    "listar_blocos": listar_blocos,
}


def _ferramenta(nome: str, descricao: str, termo: str) -> dict:
    return {
        "type": "function",
        "name": nome,
        "description": descricao,
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": {"termo": {"type": "string", "description": termo}},
            "required": ["termo"],
            "additionalProperties": False,
        },
    }


FERRAMENTAS = [
    _ferramenta(
        "buscar_salas",
        "Acha salas, laboratórios e oficinas do SENAI: bloco, andar e nome.",
        'Número ou nome da sala. Ex.: "D-38", "oficina de elétrica", "secretaria".',
    ),
    _ferramenta(
        "buscar_professores",
        "Acha professores e coordenadores do SENAI: área, curso, matérias, local e atendimento.",
        'Nome, matéria, área ou curso. Ex.: "CLP", "mecatrônica", "coordenador".',
    ),
    _ferramenta(
        "buscar_setores",
        "Acha setores do SENAI (secretaria, biblioteca, cantina...): local e horário.",
        'Nome do setor. Ex.: "secretaria".',
    ),
    _ferramenta(
        "listar_blocos",
        "Lista os blocos (prédios) do SENAI e o que há em cada um.",
        "Nome ou código do bloco; vazio lista todos.",
    ),
]


def executar(nome: str, argumentos: str) -> str:
    """Roda a ferramenta pedida pela IA e devolve o resultado em JSON."""
    try:
        termo = str(json.loads(argumentos or "{}").get("termo") or "")[:100]
        resultado = _FUNCOES[nome](termo)
    except ErroSemap:
        resultado = {"erro": "Não foi possível consultar o SEMAP agora."}
    except Exception as e:
        log.error("SEMAP: erro em %s (%s)", nome, type(e).__name__)
        resultado = {"erro": "A busca falhou."}
    return json.dumps(resultado, ensure_ascii=False)
