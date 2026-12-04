"""
Ligação da Sema com o SEMAP.

A Sema (GPT) recebe "ferramentas" de busca. Quando alguém pergunta algo
sobre o SENAI ("onde fica a D38?", "quem dá aula de CLP?", "que horas a
secretaria abre?"), o próprio GPT decide buscar no SEMAP e responde com
os dados de verdade.

Só usa o que o SEMAP mostra para visitantes (sem login):
salas, blocos, setores e a lista pública de professores (sem e-mail/telefone).

Variáveis de ambiente (as mesmas do .env.local do SEMAP):
    SEMAP_SUPABASE_URL  -> https://xxxx.supabase.co
    SEMAP_SUPABASE_KEY  -> a chave pública (anon / publishable)
Sem elas, a Sema funciona normal, só sem o SEMAP.
"""

import json
import os
import re
import time
import unicodedata
import urllib.request

SEMAP_URL = os.getenv("SEMAP_SUPABASE_URL", "").rstrip("/")
SEMAP_KEY = os.getenv("SEMAP_SUPABASE_KEY", "")

CACHE_SEGUNDOS = 10 * 60
MAX_RESULTADOS = 8

TABELAS = {
    "salas": ("rooms", "name,number,block,floor,category"),
    "professores": ("teachers_public", "name,role,area,course,subjects,location,office_hours,is_coordinator"),
    "setores": ("sectors", "name,description,location,floor,hours"),
    "blocos": ("blocks", "name,code,description"),
}

_cache = {}

IGNORAR = {
    "onde", "fica", "qual", "quais", "esta", "estao", "como", "chego",
    "chegar", "sema", "semap", "voce", "sabe", "achar", "encontrar",
    "aqui", "senai", "perto", "dizer", "quem", "professor", "professora",
    "aula", "aulas", "sala", "salas", "bloco", "andar", "para", "pela",
    "pelo", "tem", "que", "horas", "hora",
}


def ligado():
    return bool(SEMAP_URL and SEMAP_KEY)


def _normalizar(texto):
    texto = unicodedata.normalize("NFD", str(texto or "").lower())
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", texto).strip()


def _carregar(tipo):
    if not ligado():
        return []
    tabela, colunas = TABELAS[tipo]
    agora = time.time()
    guardado = _cache.get(tipo)
    if guardado and agora - guardado[0] < CACHE_SEGUNDOS:
        return guardado[1]
    try:
        req = urllib.request.Request(
            f"{SEMAP_URL}/rest/v1/{tabela}?select={colunas}",
            headers={"apikey": SEMAP_KEY, "Authorization": f"Bearer {SEMAP_KEY}"},
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            linhas = json.loads(resp.read().decode("utf-8"))
        _cache[tipo] = (agora, linhas)
        print(f"✔ SEMAP: {len(linhas)} {tipo} carregados")
        return linhas
    except Exception as e:
        print(f"ERRO SEMAP ({tipo}):", e)
        return guardado[1] if guardado else []


# =========================
# FORMATOS DE RESPOSTA
# =========================
def _bloco(valor):
    return str(valor or "").replace("Bloco", "").strip().upper()


def _andar(valor):
    andar = str(valor or "").strip()
    if not andar or andar.lower().startswith("planta"):
        return "térreo"
    m = re.match(r"andar\s*(\d+)", andar, re.I)
    return f"{m.group(1)}º andar" if m else andar


def _limpar(d):
    return {k: v for k, v in d.items() if v not in (None, "", "—", [], False)}


def _sala(s):
    return _limpar({
        "nome": s.get("name"),
        "numero": s.get("number"),
        "bloco": _bloco(s.get("block")),
        "andar": _andar(s.get("floor")),
        "tipo": s.get("category"),
    })


def _professor(p):
    return _limpar({
        "nome": p.get("name"),
        "cargo": p.get("role"),
        "area": p.get("area"),
        "curso": p.get("course"),
        "materias": p.get("subjects"),
        "onde_encontrar": p.get("location"),
        "horario_atendimento": p.get("office_hours"),
        "coordenador_de_turma": p.get("is_coordinator"),
    })


def _setor(s):
    return _limpar({
        "nome": s.get("name"),
        "descricao": s.get("description"),
        "local": s.get("location"),
        "andar": _andar(s.get("floor")) if s.get("floor") else None,
        "horario": s.get("hours"),
    })


def _bloco_info(b):
    return _limpar({"nome": b.get("name"), "codigo": b.get("code"), "descricao": b.get("description")})


# =========================
# BUSCA
# =========================
def _procurar(linhas, termo, campos):
    termo_n = _normalizar(termo)
    if not termo_n:
        return linhas

    def texto(linha):
        partes = []
        for c in campos:
            v = linha.get(c)
            partes.append(" ".join(map(str, v)) if isinstance(v, list) else str(v or ""))
        return _normalizar(" ".join(partes))

    # Frase inteira primeiro
    achados = [l for l in linhas if termo_n in texto(l)]
    if achados:
        return achados

    # Depois, palavra por palavra (a que bater em mais palavras vem antes)
    palavras = [p for p in re.findall(r"[a-z0-9]{3,}", termo_n) if p not in IGNORAR]
    if not palavras:
        return []
    pontos = []
    for l in linhas:
        t = texto(l)
        n = sum(1 for p in palavras if p in t)
        if n:
            pontos.append((n, l))
    pontos.sort(key=lambda x: -x[0])
    return [l for _, l in pontos]


def buscar_salas(termo):
    salas = _carregar("salas")
    if not salas:
        return {"erro": "SEMAP fora do ar agora"}

    # "D38", "d 38", "D-38" -> "D-38" (só se a letra for um bloco de verdade)
    blocos = {_bloco(s.get("block")) for s in salas}
    numeros = [
        f"{l.upper()}-{int(n):02d}"
        for l, n in re.findall(r"\b([a-z])\s*-?\s*(\d{1,3})\b", _normalizar(termo))
        if l.upper() in blocos
    ]
    if numeros:
        achadas = [s for s in salas if str(s.get("number") or "").upper() in numeros]
        if not achadas:
            return {"resultado": f"{', '.join(numeros)} não existe no mapa do SEMAP"}
    else:
        achadas = _procurar(salas, termo, ["name", "number", "category"])

    if not achadas:
        return {"resultado": "nada parecido no mapa do SEMAP"}
    return {"salas": [_sala(s) for s in achadas[:MAX_RESULTADOS]], "total": len(achadas)}


def buscar_professores(termo):
    profs = _carregar("professores")
    achados = _procurar(profs, termo, ["name", "area", "course", "subjects", "role"])
    if not achados:
        return {"resultado": "nenhum professor com isso no SEMAP"}
    return {"professores": [_professor(p) for p in achados[:MAX_RESULTADOS]], "total": len(achados)}


def buscar_setores(termo):
    setores = _carregar("setores")
    achados = _procurar(setores, termo, ["name", "description"])
    if not achados:
        return {"resultado": "nenhum setor com isso no SEMAP"}
    return {"setores": [_setor(s) for s in achados[:MAX_RESULTADOS]]}


def listar_blocos(termo=""):
    blocos = _carregar("blocos")
    return {"blocos": [_bloco_info(b) for b in blocos]}


FUNCOES = {
    "buscar_salas": buscar_salas,
    "buscar_professores": buscar_professores,
    "buscar_setores": buscar_setores,
    "listar_blocos": listar_blocos,
}


def _ferramenta(nome, descricao):
    return {
        "type": "function",
        "name": nome,
        "description": descricao,
        "parameters": {
            "type": "object",
            "properties": {
                "termo": {
                    "type": "string",
                    "description": "O que procurar, do jeito que a pessoa falou (ex.: 'D38', 'secretaria', 'elétrica', 'Marcos').",
                }
            },
            "required": ["termo"],
            "additionalProperties": False,
        },
    }


FERRAMENTAS = [
    _ferramenta("buscar_salas", "Procura salas, laboratórios, oficinas e banheiros do SENAI no mapa do SEMAP e diz bloco e andar."),
    _ferramenta("buscar_professores", "Procura professores do SENAI por nome, matéria, área ou curso: onde encontrar e horário de atendimento."),
    _ferramenta("buscar_setores", "Procura setores do SENAI (secretaria, coordenação, biblioteca...): onde ficam e horário."),
    _ferramenta("listar_blocos", "Lista os blocos do SENAI e o que tem em cada um. Use termo vazio."),
]

INSTRUCAO_SEMAP = """
Você tem acesso ao SEMAP, o app de guia do SENAI.
Quando perguntarem algo do SENAI (onde fica uma sala, um setor, um professor, um bloco),
use as ferramentas de busca antes de responder. Responda com o que veio da busca,
numa frase curta (ex.: "A D-38 fica no Bloco D, no 2º andar.").
Nunca invente sala, bloco, andar, professor ou horário: se a busca não achou, diga que não achou no SEMAP.
Não fale de ferramentas, busca ou JSON; só responda.
"""


def executar(nome, argumentos):
    try:
        args = json.loads(argumentos or "{}")
    except Exception:
        args = {}
    funcao = FUNCOES.get(nome)
    if not funcao:
        return json.dumps({"erro": "função desconhecida"})
    try:
        resultado = funcao(args.get("termo", ""))
    except Exception as e:
        print(f"ERRO {nome}:", e)
        resultado = {"erro": "não consegui buscar no SEMAP agora"}
    print(f"🔎 SEMAP {nome}({args.get('termo', '')!r}) -> {str(resultado)[:300]}")
    return json.dumps(resultado, ensure_ascii=False)


def responder(client, modelo, contexto, max_rodadas=4):
    """Chama o GPT deixando ele usar as buscas do SEMAP. Devolve o texto final."""
    if not ligado():
        return client.responses.create(model=modelo, input=contexto).output_text.strip()

    entrada = [{"role": "user", "content": contexto + "\n" + INSTRUCAO_SEMAP}]

    for _ in range(max_rodadas):
        resposta = client.responses.create(model=modelo, input=entrada, tools=FERRAMENTAS)
        chamadas = [item for item in resposta.output if getattr(item, "type", "") == "function_call"]
        if not chamadas:
            return resposta.output_text.strip()

        entrada += resposta.output
        for c in chamadas:
            entrada.append({
                "type": "function_call_output",
                "call_id": c.call_id,
                "output": executar(c.name, c.arguments),
            })

    # Muitas buscas seguidas: pede a resposta final sem ferramentas
    return client.responses.create(
        model=modelo, input=entrada, tools=FERRAMENTAS, tool_choice="none"
    ).output_text.strip()
