"""
Salas do mapa do SEMAP.

Quando alguém pergunta "onde fica a sala D38?", a Sema procura a sala
na mesma tabela de salas do site SEMAP (Supabase) e responde com o
bloco e o andar de verdade, em vez de inventar.

Precisa de duas variáveis de ambiente (as mesmas do .env.local do SEMAP):
    SEMAP_SUPABASE_URL  -> https://xxxx.supabase.co
    SEMAP_SUPABASE_KEY  -> a chave pública (anon / publishable)
Sem elas, a Sema continua funcionando normal, só sem o mapa.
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
MAX_SALAS = 8

_cache = {"salas": [], "quando": 0.0}

# Palavras que indicam que a pessoa quer saber onde fica alguma coisa
PALAVRAS_LUGAR = (
    "onde", "fica", "chego", "chegar", "achar", "acho", "encontro",
    "encontrar", "localiza", "qual bloco", "que bloco", "qual andar",
    "que andar", "caminho", "ir pra", "ir para",
)

# Palavras comuns que não servem para achar sala pelo nome
IGNORAR = {
    "onde", "fica", "sala", "salas", "qual", "esta", "estao", "bloco",
    "andar", "para", "como", "chego", "chegar", "sema", "semap", "voce",
    "sabe", "achar", "encontrar", "aqui", "senai", "perto", "dizer",
}


def _normalizar(texto):
    texto = unicodedata.normalize("NFD", str(texto or "").lower())
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", texto).strip()


def _carregar_salas():
    if not SEMAP_URL or not SEMAP_KEY:
        return []

    agora = time.time()
    if _cache["salas"] and agora - _cache["quando"] < CACHE_SEGUNDOS:
        return _cache["salas"]

    try:
        req = urllib.request.Request(
            f"{SEMAP_URL}/rest/v1/rooms?select=name,number,block,floor,category",
            headers={
                "apikey": SEMAP_KEY,
                "Authorization": f"Bearer {SEMAP_KEY}",
            },
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            salas = json.loads(resp.read().decode("utf-8"))
        _cache["salas"] = salas
        _cache["quando"] = agora
        print(f"✔ {len(salas)} salas do SEMAP carregadas")
    except Exception as e:
        print("ERRO SALAS SEMAP:", e)

    return _cache["salas"]


def _andar(sala):
    andar = str(sala.get("floor") or "").strip()
    if not andar or andar.lower().startswith("planta"):
        return "térreo"
    m = re.match(r"andar\s*(\d+)", andar, re.I)
    if m:
        return f"{m.group(1)}º andar"
    return andar


def _descrever(sala):
    nome = sala.get("name") or sala.get("number") or "Sala"
    bloco = str(sala.get("block") or "").replace("Bloco", "").strip()
    texto = f"- {nome}: Bloco {bloco}, {_andar(sala)}"
    if sala.get("category"):
        texto += f" ({sala['category']})"
    return texto


def contexto_salas(texto):
    """Devolve um bloco de texto para o contexto da Sema (ou "" se não for pergunta de sala)."""
    pergunta = _normalizar(texto)
    if not pergunta:
        return ""

    # "D38", "d 38", "D-38", "sala b3" -> "D-38", "B-03"
    numeros = [
        f"{letra.upper()}-{int(num):02d}"
        for letra, num in re.findall(r"\b([a-z])\s*-?\s*(\d{1,3})\b", pergunta)
    ]
    quer_lugar = bool(numeros) or any(p in pergunta for p in PALAVRAS_LUGAR)
    if not quer_lugar:
        return ""

    salas = _carregar_salas()
    if not salas:
        return ""

    # Só vale letra que é bloco de verdade (evita "às 3" virar "A-03")
    blocos = {str(s.get("block") or "").replace("Bloco", "").strip().upper() for s in salas}
    numeros = [n for n in numeros if n[0] in blocos]

    achadas = []

    def guardar(sala):
        if sala not in achadas:
            achadas.append(sala)

    # 1) Pelo número da sala
    for numero in numeros:
        for sala in salas:
            if str(sala.get("number") or "").upper() == numero:
                guardar(sala)

    # 2) Pelo nome inteiro ("secretaria", "oficina de elétrica"...)
    for sala in salas:
        nome = _normalizar(sala.get("name"))
        if len(nome) >= 4 and nome in pergunta:
            guardar(sala)

    # 3) Por palavra importante ("laboratório", "banheiro", "informática"...)
    if not achadas:
        palavras = [
            p for p in re.findall(r"[a-z]{4,}", pergunta) if p not in IGNORAR
        ]
        for sala in salas:
            nome = _normalizar(sala.get("name"))
            if any(p in nome for p in palavras):
                guardar(sala)

    linhas = [_descrever(s) for s in achadas[:MAX_SALAS]]

    nao_achou = [
        n for n in numeros
        if not any(str(s.get("number") or "").upper() == n for s in achadas)
    ]
    for n in nao_achou:
        linhas.append(f"- {n}: não existe no mapa do SEMAP")

    if not linhas:
        linhas.append("- Nada parecido com essa pergunta no mapa do SEMAP.")

    return (
        "MAPA DO SEMAP (dados oficiais das salas):\n"
        + "\n".join(linhas)
        + "\n\nSe a pessoa perguntou onde fica algum lugar, responda com o bloco "
        "e o andar exatamente como está acima, numa frase curta. "
        "Não invente sala, bloco ou andar que não esteja nessa lista; "
        "se não estiver, diga que não achou no mapa do SEMAP."
    )
