import json
import re
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

FR = "https://www.federalregister.gov/api/v1/documents.json"
HTS = "https://hts.usitc.gov/reststop/search?keyword=4418.29"

BUSCAS = [
    'Brazil "Section 301"',
    "Brazil tariffs duties",
    '"wood doors"',
    "4418 wood",
    "Section 232 timber lumber",
]
TITULO_VALE = re.compile(r"4418|door|timber|lumber|moulding|molding|millwork|plywood|section 301|section 232|tariff", re.I)
TITULO_FORA = re.compile(r"binational|nafta|usmca, article", re.I)
PRIORIDADE_ALTA = re.compile(r"brazil.*(section 301|tariff)|(section 301|tariff).*brazil|4418|wood door|section 232", re.I)
TIPOS = {"Rule": "Regra final", "Proposed Rule": "Proposta de regra", "Notice": "Aviso", "Presidential Document": "Ato presidencial"}


def _get(url, tentativas=3):
    ultimo = None
    for _ in range(tentativas):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "analise-painel"})
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read().decode("utf-8")
        except Exception as e:
            ultimo = e
    raise RuntimeError(f"falha ao consultar {url.split('?')[0]}: {type(ultimo).__name__}")


def _busca(termo, desde):
    p = [("conditions[term]", termo), ("conditions[publication_date][gte]", desde.isoformat()),
         ("per_page", "30"), ("order", "newest")]
    p += [("conditions[type][]", t) for t in ("RULE", "PRORULE", "NOTICE", "PRESDOCU")]
    p += [("fields[]", f) for f in ("title", "publication_date", "type", "html_url", "document_number", "agencies")]
    return json.loads(_get(FR + "?" + urllib.parse.urlencode(p))).get("results", [])


def coletar_tarifas(hoje, conferidas_em, janela_dias=90):
    desde = hoje - timedelta(days=janela_dias)
    achados = {}
    for termo in BUSCAS:
        for d in _busca(termo, desde):
            t = d["title"]
            if not TITULO_VALE.search(t) or TITULO_FORA.search(t):
                continue
            alta = bool(PRIORIDADE_ALTA.search(t))
            if not alta and d["publication_date"] < (hoje - timedelta(days=45)).isoformat():
                continue
            achados[d["document_number"]] = {
                "numero": d["document_number"],
                "data": d["publication_date"],
                "tipo": TIPOS.get(d["type"], d["type"]),
                "titulo": t,
                "orgao": (d.get("agencies") or [{}])[0].get("name", ""),
                "url": d["html_url"],
                "prioridade": "alta" if alta else "media",
            }
    docs = sorted(achados.values(), key=lambda x: (x["data"], x["numero"]), reverse=True)
    return {
        "consultadoEm": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "janelaDias": janela_dias,
        "docs": docs,
        "novosDesdeConferencia": sum(1 for d in docs if d["data"] > conferidas_em and d["prioridade"] == "alta"),
    }


def alertas_tarifas(vig, anterior):
    if not vig:
        return []
    vistos = {d["numero"] for d in ((anterior or {}).get("vigiaTarifas") or {}).get("docs", [])}
    out = []
    for d in vig["docs"]:
        if d["prioridade"] != "alta" or d["numero"] in vistos:
            continue
        y, m, dia = d["data"].split("-")
        out.append({"nivel": "atencao", "area": "Tarifas",
                    "titulo": f"{d['tipo']} novo nos EUA sobre tarifas ({dia}/{m}/{y})",
                    "texto": d["titulo"] + ". Leia o documento para ver se atinge portas de madeira (Federal Register)."})
    return out[:3]


def coletar_tarifa_basica():
    linhas = json.loads(_get(HTS))
    achada = next((x for x in linhas if x["htsno"] == "4418.29.80"), None)
    if not achada or not achada["general"].endswith("%"):
        raise RuntimeError("linha 4418.29.80 não encontrada na tabela do USITC")
    return {"htsno": achada["htsno"], "geral": float(achada["general"].rstrip("%")),
            "especial": achada["special"], "consultadoEm": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def alertas_tarifa_basica(tb, esperada):
    if not tb or tb["geral"] == esperada:
        return []
    return [{"nivel": "critico", "area": "Tarifas",
             "titulo": f"A tarifa normal dos EUA para portas mudou para {str(tb['geral']).replace('.', ',')}%",
             "texto": f"O painel usa {str(esperada).replace('.', ',')}%. Confira a tabela do USITC (HTS 4418.29.80, que abrange a 4418.29.80.60) e atualize o quadro de tarifas."}]
