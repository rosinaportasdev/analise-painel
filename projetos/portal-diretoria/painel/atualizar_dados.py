import json
import os
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import comex_arquivo
import extras

PASTA = Path(__file__).resolve().parent
RAIZ = PASTA.parents[2]
SAIDA = PASTA / "dados.json"
NCM = "44182900"
UF_SC = "Santa Catarina"
INICIO_COMEX = "2024-01"
TARIFA_DATA = "2026-07-22"

MOEDAS = [
    ("USD", "Dólar americano", "EUA"),
    ("EUR", "Euro", "União Europeia"),
]


TARIFAS_CONFERIDAS_EM = "2026-10-02"
TARIFA_NORMAL_EUA = 4.8
TARIFAS_EUA = [
    {"origem": "Brasil", "tarifa": 42.3,
     "nota": "4,8% tarifa normal + 25% tarifa extra contra o Brasil (desde 22/07/2026) + 12,5% tarifa extra de trabalho forçado (desde 24/07/2026)"},
    {"origem": "Indonésia", "tarifa": 14.8, "nota": "4,8% tarifa normal + 10% tarifa extra de trabalho forçado"},
    {"origem": "Chile", "tarifa": 12.5, "nota": "Sem tarifa normal (acordo de livre comércio EUA–Chile) + 12,5% tarifa extra de trabalho forçado"},
    {"origem": "União Europeia", "tarifa": 10.0, "nota": "Paga 10% no total: a tarifa extra completa a tarifa normal até chegar a 10%"},
    {"origem": "Canadá", "tarifa": 0.0, "nota": "Isento pelo acordo EUA–México–Canadá (USMCA); fora do acordo pagaria 14,8%"},
    {"origem": "México", "tarifa": 0.0, "nota": "Isento pelo acordo EUA–México–Canadá (USMCA); fora do acordo pagaria 14,8%"},
]
TARIFAS_DESTINO = [
    {"destino": "EUA", "tarifa": 42.3, "nota": "Ver composição acima"},
    {"destino": "Canadá", "tarifa": 0.0, "nota": "Tabela oficial canadense: isento"},
    {"destino": "Reino Unido", "tarifa": 0.0, "nota": "Tabela oficial britânica: 0% para portas de pinus de qualquer país"},
    {"destino": "União Europeia", "tarifa": 0.0, "nota": "Tabela oficial europeia: 0%. A partir de 30/12/2026 é preciso comprovar que a madeira não vem de desmatamento (EUDR)"},
]


_SEGREDOS = []
PELO_ARQUIVO = []


def http_json(url, body=None, tentativas=3):
    if "api-comexstat" in url and body is not None and PELO_ARQUIVO:
        return comex_arquivo.responder(body)
    dados = json.dumps(body).encode() if body is not None else None
    for i in range(tentativas):
        try:
            req = urllib.request.Request(url, data=dados, headers={
                "Content-Type": "application/json", "User-Agent": "painel-rosina/1.0"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:
            if i < tentativas - 1:
                time.sleep(20 * (i + 1))
            if i == tentativas - 1:
                if "api-comexstat" in url and body is not None:
                    try:
                        r = comex_arquivo.responder(body)
                        PELO_ARQUIVO.append(url)
                        return r
                    except Exception as e2:
                        e = f"{e} (arquivo público também falhou: {e2})"
                msg = f"Falha ao consultar {url[:80]}…: {e}"
                for seg in _SEGREDOS:
                    msg = msg.replace(seg, "<chave>")
                raise RuntimeError(msg) from None


def ptax(moeda, inicio: date, fim: date):
    url = ("https://olinda.bcb.gov.br/olinda/servico/PTAX/versao/v1/odata/"
           "CotacaoMoedaPeriodo(moeda=@moeda,dataInicial=@dataInicial,dataFinalCotacao=@dataFinalCotacao)"
           f"?@moeda='{moeda}'&@dataInicial='{inicio:%m-%d-%Y}'&@dataFinalCotacao='{fim:%m-%d-%Y}'"
           "&$format=json")
    vals = http_json(url)["value"]
    serie = {}
    for v in vals:
        if v["tipoBoletim"] == "Fechamento":
            serie[v["dataHoraCotacao"][:10]] = round(v["cotacaoVenda"], 4)
    return [{"d": d, "v": serie[d]} for d in sorted(serie)]


def variacao(atual, anterior):
    return None if not anterior else round((atual / anterior - 1) * 100, 4)


def valor_em(serie, dia: str):
    cand = [p for p in serie if p["d"] <= dia]
    return cand[-1]["v"] if cand else None


def coletar_cambio(hoje: date):
    out = []
    for cod, nome, mercado in MOEDAS:
        s = ptax(cod, hoje - timedelta(days=400), hoje)
        if not s:
            continue
        ult = s[-1]
        d_ult = date.fromisoformat(ult["d"])
        out.append({
            "moeda": cod, "nome": nome, "mercado": mercado,
            "data": ult["d"], "valor": ult["v"],
            "var1d": variacao(ult["v"], s[-2]["v"] if len(s) > 1 else None),
            "var7d": variacao(ult["v"], valor_em(s, str(d_ult - timedelta(days=7)))),
            "var30d": variacao(ult["v"], valor_em(s, str(d_ult - timedelta(days=30)))),
            "varAno": variacao(ult["v"], valor_em(s, f"{d_ult.year - 1}-12-31")),
            "var12m": variacao(ult["v"], valor_em(s, str(d_ult - timedelta(days=365)))),
            "min90": min(p["v"] for p in s if p["d"] >= str(d_ult - timedelta(days=90))),
            "max90": max(p["v"] for p in s if p["d"] >= str(d_ult - timedelta(days=90))),

            "serie": [p for p in s if p["d"] >= str(d_ult - timedelta(days=180))],
        })
    return out


def comex(desde: str, ate: str):
    filtros = [{"filter": "ncm", "values": [NCM]}]
    body = {"flow": "export", "monthDetail": True, "period": {"from": desde, "to": ate},
            "filters": filtros, "details": ["country", "state"],
            "metrics": ["metricFOB", "metricKG"]}
    r = http_json("https://api-comexstat.mdic.gov.br/general?language=pt", body)
    if not r.get("success"):
        raise RuntimeError(f"Comex Stat recusou a consulta: {r.get('message')}")
    return [{"mes": f"{x['year']}-{x['monthNumber']}", "pais": x["country"], "uf": x["state"],
             "fob": int(x["metricFOB"]), "kg": int(x["metricKG"])} for x in r["data"]["list"]]


def meses_entre(a: str, b: str):
    y, m = map(int, a.split("-"))
    out = []
    while f"{y}-{m:02d}" <= b:
        out.append(f"{y}-{m:02d}")
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def desloca(mes: str, n: int):
    y, m = map(int, mes.split("-"))
    t = y * 12 + (m - 1) + n
    return f"{t // 12}-{t % 12 + 1:02d}"


def coletar_comex(hoje: date):
    ate = f"{hoje.year}-12"
    br = comex(INICIO_COMEX, ate)
    sc = [x for x in br if x["uf"] == UF_SC]
    if not br:
        raise RuntimeError("Comex Stat sem dados")
    ultimo = max(x["mes"] for x in br)
    meses = meses_entre(INICIO_COMEX, ultimo)

    def soma(lista, mes, pais=None, campo="fob"):
        return sum(x[campo] for x in lista if x["mes"] == mes and (pais is None or x["pais"] == pais))

    mensal = []
    for mes in meses:
        bf, bk = soma(br, mes), soma(br, mes, campo="kg")
        mensal.append({
            "mes": mes, "brFOB": bf, "brKG": bk,
            "euaFOB": soma(br, mes, "Estados Unidos"),
            "scFOB": soma(sc, mes), "scEuaFOB": soma(sc, mes, "Estados Unidos"),
            "usdKg": round(bf / bk, 3) if bk else None,
        })


    ult3 = [desloca(ultimo, -i) for i in range(3)]
    ant3 = [desloca(m, -12) for m in ult3]
    paises = {x["pais"] for x in br}
    destinos = []
    for p in paises:
        a = sum(x["fob"] for x in br if x["pais"] == p and x["mes"] in ult3)
        b = sum(x["fob"] for x in br if x["pais"] == p and x["mes"] in ant3)
        ano = sum(x["fob"] for x in br if x["pais"] == p and x["mes"].startswith(ultimo[:4]))
        if a or b:
            destinos.append({"pais": p, "fob3m": a, "fob3mAnt": b, "var": variacao(a, b),
                             "fobAno": ano})
    destinos.sort(key=lambda d: -d["fob3m"])
    total3 = sum(d["fob3m"] for d in destinos) or 1
    for d in destinos:
        d["part"] = round(d["fob3m"] / total3 * 100, 1)
    novos = [d["pais"] for d in destinos if d["fob3m"] and not d["fob3mAnt"]]

    return {"ultimoMes": ultimo, "mesesJanela": sorted(ult3), "mensal": mensal,
            "destinos": destinos[:15], "outrosDestinos": len(destinos) - 15 if len(destinos) > 15 else 0,
            "destinosNovos": sorted(novos)}


CENSUS_URL = "https://api.census.gov/data/timeseries/intltrade/imports/hs"
HS_EUA = "441829"
LINHA_PRINCIPAL = "4418298060"
NOMES_PT = {
    "MEXICO": "México", "CANADA": "Canadá", "BRAZIL": "Brasil", "INDONESIA": "Indonésia",
    "CHILE": "Chile", "CHINA": "China", "VIETNAM": "Vietnã", "ITALY": "Itália", "MALAYSIA": "Malásia",
    "GERMANY": "Alemanha", "PERU": "Peru", "COSTA RICA": "Costa Rica", "TAIWAN": "Taiwan",
    "SPAIN": "Espanha", "PORTUGAL": "Portugal", "POLAND": "Polônia", "THAILAND": "Tailândia",
    "PHILIPPINES": "Filipinas", "INDIA": "Índia", "TURKEY": "Turquia", "NEW ZEALAND": "Nova Zelândia",
    "HONDURAS": "Honduras", "GUATEMALA": "Guatemala", "ECUADOR": "Equador", "COLOMBIA": "Colômbia",
    "URUGUAY": "Uruguai", "ARGENTINA": "Argentina", "UNITED KINGDOM": "Reino Unido", "FRANCE": "França",
    "AUSTRIA": "Áustria", "LITHUANIA": "Lituânia", "ESTONIA": "Estônia", "LATVIA": "Letônia",
}
SEMPRE = {"Brasil", "Chile", "Indonésia"}


def chave_census():
    k = os.environ.get("CENSUS_KEY", "").strip()
    arq = RAIZ / "census_key.txt"
    if not k and arq.exists():
        k = arq.read_text(encoding="utf-8").strip()
    if k:
        _SEGREDOS.append(k)
    return k


def census(params, chave, url=CENSUS_URL):
    d = http_json(url + "?" + params + "&key=" + chave)
    return [dict(zip(d[0], r)) for r in d[1:]]


def eh_pais(c):
    return c.isdigit() and len(c) == 4 and not c.startswith("0")


def coletar_census(hoje: date):
    k = chave_census()
    if not k:
        raise RuntimeError("chave do Census não encontrada (census_key.txt)")
    rows = census(f"get=CTY_CODE,CTY_NAME,GEN_VAL_MO&COMM_LVL=HS10&I_COMMODITY={LINHA_PRINCIPAL}&time=from+{INICIO_COMEX}", k)
    meses = sorted({r["time"] for r in rows})
    ultimo = meses[-1]
    total = {r["time"]: int(r["GEN_VAL_MO"]) for r in rows if r["CTY_CODE"] == "-"}

    por, codigos = {}, {}
    for r in rows:
        c = r["CTY_CODE"]
        if not eh_pais(c):
            continue
        nome = NOMES_PT.get(r["CTY_NAME"], r["CTY_NAME"].title())
        por.setdefault(nome, {})[r["time"]] = int(r["GEN_VAL_MO"])
        codigos[nome] = c

    u12 = [desloca(ultimo, -i) for i in range(12)]
    u3 = [desloca(ultimo, -i) for i in range(3)]
    a3 = [desloca(m, -12) for m in u3]
    t12 = sum(total.get(m, 0) for m in u12) or 1
    t3 = sum(total.get(m, 0) for m in u3) or 1
    ta3 = sum(total.get(m, 0) for m in a3) or 1
    paises = []
    for nome, sr in por.items():
        v12 = sum(sr.get(m, 0) for m in u12)
        v3, va3 = sum(sr.get(m, 0) for m in u3), sum(sr.get(m, 0) for m in a3)
        paises.append({"pais": nome, "codigo": codigos[nome], "v12": v12, "part12": round(v12 / t12 * 100, 2),
                       "v3": v3, "part3": round(v3 / t3 * 100, 2), "part3Ant": round(va3 / ta3 * 100, 2),
                       "dpp": round(v3 / t3 * 100 - va3 / ta3 * 100, 2),
                       "serie": [sr.get(m, 0) for m in meses]})
    paises.sort(key=lambda p: -p["v12"])
    top = [p for i, p in enumerate(paises) if i < 8 or p["pais"] in SEMPRE]
    outros12 = t12 - sum(p["v12"] for p in top)


    br = census(f"get=I_COMMODITY,GEN_VAL_MO&COMM_LVL=HS6&I_COMMODITY=4418*&time=from+{min(a3)}&CTY_CODE=3510", k)
    ult_mes = {r["I_COMMODITY"]: int(r["GEN_VAL_MO"]) for r in br if r["time"] == ultimo}
    so29_3 = sum(int(r["GEN_VAL_MO"]) for r in br if r["time"] in u3 and r["I_COMMODITY"] == "441829")
    so29_3a = sum(int(r["GEN_VAL_MO"]) for r in br if r["time"] in a3 and r["I_COMMODITY"] == "441829")
    return {
        "hts": "4418.29.80.60", "ultimoMes": ultimo, "meses": meses, "total": [total.get(m, 0) for m in meses],
        "janela3": sorted(u3), "total12": t12, "total3": t3,
        "paises": top, "outros12": outros12,
        "brasilHs": {"mes": ultimo, "portas441829": ult_mes.get("441829", 0),
                     "marcenaria441899": ult_mes.get("441899", 0),
                     "tropical441821": ult_mes.get("441821", 0),
                     "so29_3": so29_3, "so29_3Ant": so29_3a},
    }


PAISES_ANO = ("Canadá", "Brasil", "Chile")


def coletar_preco_unidade(us, chave):
    rows = census(f"get=CTY_CODE,CTY_NAME,I_COMMODITY,UNIT_QY1,GEN_VAL_MO,GEN_QY1_MO&COMM_LVL=HS10"
                  f"&I_COMMODITY={HS_EUA}*&time=from+{INICIO_COMEX}", chave)
    unidades = {r["UNIT_QY1"] for r in rows if int(r["GEN_QY1_MO"])}
    if unidades != {"NO"}:
        raise RuntimeError(f"unidade de quantidade inesperada no Census: {sorted(unidades)}")
    por = {}
    por_ano = {}
    for r in rows:
        c = r["CTY_CODE"]
        if c != "-" and not eh_pais(c):
            continue
        nome = "Todos os países" if c == "-" else NOMES_PT.get(r["CTY_NAME"], r["CTY_NAME"].title())
        acc = por.setdefault(nome, {}).setdefault(r["time"], [0, 0, 0, 0])
        v, q = int(r["GEN_VAL_MO"]), int(r["GEN_QY1_MO"])
        acc[0] += v
        acc[1] += q
        if r["I_COMMODITY"] == LINHA_PRINCIPAL:
            acc[2] += v
            acc[3] += q
        if nome in PAISES_ANO:
            a = por_ano.setdefault(nome, {}).setdefault(r["time"][:4], {}).setdefault(r["I_COMMODITY"], [0, 0])
            a[0] += v
            a[1] += q

    u3 = us["janela3"]
    a3 = [desloca(m, -12) for m in u3]
    u12 = [desloca(us["ultimoMes"], -i) for i in range(12)]

    def pu(sr, meses, i_v=0, i_q=1, minimo=1000):
        v = sum(sr.get(m, [0] * 4)[i_v] for m in meses)
        q = sum(sr.get(m, [0] * 4)[i_q] for m in meses)
        return (round(v / q, 2) if q >= minimo else None), v, q

    out = []
    for nome in ["Todos os países"] + [p["pais"] for p in us["paises"]]:
        sr = por.get(nome, {})
        p3, v3, q3 = pu(sr, u3)
        p3a, v3a, q3a = pu(sr, a3)
        p12, _, q12 = pu(sr, u12)
        pl3, _, ql3 = pu(sr, u3, 2, 3)
        pl3a, _, _ = pu(sr, a3, 2, 3)
        out.append({"pais": nome, "v3": v3, "q3": q3, "pu3": p3, "v3Ant": v3a, "q3Ant": q3a, "pu3Ant": p3a,
                    "var": variacao(p3, p3a) if p3 and p3a else None, "q12": q12, "pu12": p12,
                    "q3Linha": ql3, "pu3Linha": pl3, "pu3LinhaAnt": pl3a,
                    "varLinha": variacao(pl3, pl3a) if pl3 and pl3a else None,
                    "partLinha": round(ql3 / q3 * 100, 1) if q3 else None})
    meses = us["meses"][-24:]
    series = {}
    for nome in ("Todos os países", "Brasil", "Chile"):
        sr = por.get(nome, {})

        series["todos" if nome == "Todos os países" else nome] = [round(sr[m][2] / sr[m][3], 2) if m in sr and sr[m][3] >= 1000 else None for m in meses]
    anual = {nome: {ano: {linha: {"v": vq[0], "q": vq[1], "pu": round(vq[0] / vq[1], 2) if vq[1] >= 1000 else None}
                          for linha, vq in sorted(linhas.items())}
                    for ano, linhas in sorted(anos.items())}
             for nome, anos in por_ano.items()}
    return {"ultimoMes": us["ultimoMes"], "janela3": u3, "paises": out, "meses": meses, "series": series,
            "minimoUnidades": 1000, "anual": anual}


EITS_URL = "https://api.census.gov/data/timeseries/eits/resconst"
SERIES_CONSTR = {("ASTARTS", "TOTAL"): "inicios", ("ASTARTS", "SINGLE"): "iniciosUni",
                 ("APERMITS", "TOTAL"): "licencas", ("APERMITS", "SINGLE"): "licencasUni"}


def coletar_construcao(chave):
    rows = census("get=cell_value,data_type_code,category_code,seasonally_adj,time_slot_id,error_data,geo_level_code"
                  f"&time=from+{INICIO_COMEX}", chave, EITS_URL)
    serie = {k: {} for k in SERIES_CONSTR.values()}
    for r in rows:
        k = SERIES_CONSTR.get((r["category_code"], r["data_type_code"]))
        if not k or r["geo_level_code"] != "US" or r["seasonally_adj"] != "yes" or r["error_data"] != "no":
            continue
        if r["time"] in serie[k]:
            raise RuntimeError(f"Census construção: valor duplicado em {k} {r['time']}")
        serie[k][r["time"]] = float(r["cell_value"])
    ultimo = min(max(s) for s in serie.values())
    meses = meses_entre(INICIO_COMEX, ultimo)
    out = {"ultimoMes": ultimo, "meses": meses[-24:]}
    ind = {}
    for k, s in serie.items():
        out[k] = [s.get(m) for m in out["meses"]]
        u3 = [desloca(ultimo, -i) for i in range(3)]
        a3 = [desloca(m, -12) for m in u3]
        if any(m not in s for m in u3 + a3 + [desloca(ultimo, -12)]):
            raise RuntimeError(f"Census construção: falta mês na série {k}")
        m3, m3a = sum(s[m] for m in u3) / 3, sum(s[m] for m in a3) / 3
        ind[k] = {"ult": s[ultimo], "ant12": s[desloca(ultimo, -12)],
                  "var12": variacao(s[ultimo], s[desloca(ultimo, -12)]),
                  "media3": round(m3, 1), "media3Ant": round(m3a, 1), "var3": variacao(m3, m3a)}
    out["ind"] = ind
    return out


NOMES_URF = {
    "0927700": ("São Francisco do Sul (SC)", "Alfândega de São Francisco do Sul, que também cobre o terminal de Itapoá"),
    "0927800": ("Itajaí (SC)", "Alfândega de Itajaí"),
    "0917800": ("Paranaguá (PR)", "Alfândega de Paranaguá"),
    "0927502": ("Imbituba (SC)", "Inspetoria da Receita em Imbituba"),
    "0817800": ("Santos (SP)", "Alfândega de Santos"),
    "1017700": ("Rio Grande (RS)", "Alfândega de Rio Grande"),
}


def nome_urf(bruto):
    cod, _, nome = bruto.partition(" - ")
    if cod in NOMES_URF:
        return cod, *NOMES_URF[cod]
    nome = nome.replace("ALF - ", "").replace("IRF - ", "").replace("IRF ", "").strip().title()
    for prep in ("Do", "Da", "De", "Dos", "Das"):
        nome = nome.replace(f" {prep} ", f" {prep.lower()} ")
    return cod, nome, "Unidade da Receita Federal: " + bruto


def coletar_portos(hoje: date, cx):
    body = {"flow": "export", "monthDetail": True, "period": {"from": INICIO_COMEX, "to": f"{hoje.year}-12"},
            "filters": [{"filter": "ncm", "values": [NCM]}], "details": ["urf", "state"], "metrics": ["metricFOB"]}
    time.sleep(15)
    r = http_json("https://api-comexstat.mdic.gov.br/general?language=pt", body, tentativas=6)
    if not r.get("success"):
        raise RuntimeError(f"Comex Stat recusou a consulta: {r.get('message')}")
    rows = [{"mes": f"{x['year']}-{x['monthNumber']}", "urf": x["urf"], "uf": x["state"],
             "fob": int(x["metricFOB"])} for x in r["data"]["list"]]
    ult3 = cx["mesesJanela"]
    ant3 = [desloca(m, -12) for m in ult3]
    meses = [x["mes"] for x in cx["mensal"]][-24:]

    def tabela(lista):
        urfs = {}
        for x in lista:
            urfs.setdefault(x["urf"], {}).setdefault(x["mes"], 0)
            urfs[x["urf"]][x["mes"]] += x["fob"]
        t3 = sum(v for s in urfs.values() for m, v in s.items() if m in ult3) or 1
        t3a = sum(v for s in urfs.values() for m, v in s.items() if m in ant3) or 1
        linhas = []
        for bruto, s in urfs.items():
            f3, f3a = sum(s.get(m, 0) for m in ult3), sum(s.get(m, 0) for m in ant3)
            if not (f3 or f3a):
                continue
            cod, nome, nota = nome_urf(bruto)
            linhas.append({"cod": cod, "nome": nome, "nota": nota, "fob3": f3, "fob3Ant": f3a,
                           "part": round(f3 / t3 * 100, 1), "partAnt": round(f3a / t3a * 100, 1),
                           "var": variacao(f3, f3a), "serie": [s.get(m, 0) for m in meses]})
        linhas.sort(key=lambda d: -d["fob3"])
        top = linhas[:6]
        resto = linhas[6:]
        return {"total3": t3, "total3Ant": t3a, "linhas": top,
                "outros3": sum(d["fob3"] for d in resto), "outros3Ant": sum(d["fob3Ant"] for d in resto),
                "qtdOutros": len(resto)}

    return {"ultimoMes": cx["ultimoMes"], "janela3": ult3, "meses": meses,
            "brasil": tabela(rows), "sc": tabela([x for x in rows if x["uf"] == UF_SC])}


def fmt_pp(v):
    return f"{abs(v):.1f}".replace(".", ",")


def fmt_p(v):
    return f"{v:.1f}%".replace(".", ",")


def fmt_pct(v):
    from decimal import Decimal, ROUND_HALF_UP
    r = Decimal(str(v)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    sinal = "+" if r > 0 else ("−" if r < 0 else "")
    return f"{sinal}{abs(r)}%".replace(".", ",")


MASC = {"Canadá", "Reino Unido", "Uruguai", "Paraguai", "Panamá", "Haiti", "Peru", "Chile", "México",
        "Equador", "Japão", "Marrocos", "Líbano", "Catar", "Kuwait", "Senegal", "Suriname", "Vietnã"}
FEM = {"Espanha", "França", "Alemanha", "Itália", "Guatemala", "Guiana", "Jamaica", "Bélgica", "Irlanda",
       "Polônia", "Suécia", "Dinamarca", "Áustria", "Finlândia", "Grécia", "Romênia", "Argentina", "Colômbia",
       "Bolívia", "Venezuela", "Costa Rica", "Nicarágua", "Austrália", "China", "Índia", "Holanda",
       "República Dominicana", "Nova Zelândia", "Coreia do Sul", "Arábia Saudita", "África do Sul",
       "Geórgia", "Lituânia", "Letônia", "Estônia", "Croácia", "Bulgária", "Hungria", "Eslováquia",
       "Eslovênia", "Tchéquia", "Suíça", "Noruega", "Turquia", "Rússia", "Ucrânia"}


def para(pais):
    return f"ao {pais}" if pais in MASC else (f"à {pais}" if pais in FEM else f"para {pais}")


def fmt_abs(v):
    return fmt_pct(abs(v)).lstrip("+")


def fmt_usd_mi(v):
    return f"US$ {v / 1e6:.1f} mi".replace(".", ",")


def gerar_alertas(cambio, cx, anterior, us=None, constr=None):
    al = []
    usd = next((c for c in cambio if c["moeda"] == "USD"), None)
    if usd and usd["var7d"] is not None and abs(usd["var7d"]) >= 2:
        sobe = usd["var7d"] > 0
        al.append({"nivel": "bom" if sobe else "atencao", "area": "Câmbio",
                   "titulo": f"Dólar {'subiu' if sobe else 'caiu'} {fmt_abs(usd['var7d'])} em uma semana",
                   "texto": ("Cada porta vendida no exterior rende mais reais." if sobe else
                             "Cada porta vendida no exterior rende menos reais. Vale avaliar o momento de fechar câmbio (ACC).")})
    if usd and usd["valor"] <= usd["min90"]:
        al.append({"nivel": "atencao", "area": "Câmbio", "titulo": "Dólar no menor valor dos últimos 3 meses",
                   "texto": f"R$ {usd['valor']:.4f} pela cotação oficial (PTAX).".replace(".", ",", 1)})
    if usd and usd["valor"] >= usd["max90"]:
        al.append({"nivel": "bom", "area": "Câmbio", "titulo": "Dólar no maior valor dos últimos 3 meses",
                   "texto": f"R$ {usd['valor']:.4f} pela cotação oficial (PTAX). Pode ser um bom momento para fechar câmbio.".replace(".", ",", 1)})

    m = {x["mes"]: x for x in cx["mensal"]}
    ult = cx["ultimoMes"]
    if anterior and anterior.get("comex", {}).get("ultimoMes") not in (None, ult):
        al.append({"nivel": "info", "area": "Exportações",
                   "titulo": f"Saíram os números de vendas de {mes_nome(ult)}",
                   "texto": f"O Brasil vendeu {fmt_usd_mi(m[ult]['brFOB'])} em portas ao exterior no mês (dados do governo, Comex Stat)."})

    base = [m[k]["euaFOB"] for k in meses_entre("2026-04", "2026-06") if k in m]
    if base and ult >= "2026-08":
        media = sum(base) / len(base)
        v = variacao(m[ult]["euaFOB"], media)
        al.append({"nivel": "critico" if v <= -15 else ("atencao" if v < 0 else "info"),
                   "area": "EUA", "titulo": f"Vendas de portas aos EUA estão {fmt_abs(v)} {'abaixo' if v < 0 else 'acima'} do nível de antes da tarifa de 42,3%",
                   "texto": f"Em {mes_nome(ult)}: {fmt_usd_mi(m[ult]['euaFOB'])}. Antes da tarifa (abr–jun/2026), a média era "
                            f"{fmt_usd_mi(media)} por mês."})
    crescendo = 0
    for d in cx["destinos"]:
        if d["pais"] == "Estados Unidos":
            continue
        if d["pais"] in PRIORITARIOS and d["var"] is not None and d["var"] <= -40 and d["fob3mAnt"] >= 300_000:
            al.append({"nivel": "atencao", "area": "Destinos",
                       "titulo": f"Vendas {para(d['pais'])} caíram {fmt_abs(d['var'])}",
                       "texto": f"É um mercado onde a porta de pinus entra sem tarifa. Últimos 3 meses: {fmt_usd_mi(d['fob3m'])}; "
                                f"mesmos meses do ano passado: {fmt_usd_mi(d['fob3mAnt'])}."})
        elif d["fob3m"] >= 300_000 and d["var"] is not None and d["var"] >= 40 and crescendo < 3:
            crescendo += 1
            al.append({"nivel": "bom", "area": "Destinos",
                       "titulo": f"Vendas {para(d['pais'])} subiram {fmt_abs(d['var'])}",
                       "texto": f"Últimos 3 meses: {fmt_usd_mi(d['fob3m'])}; mesmos meses do ano passado: "
                                f"{fmt_usd_mi(d['fob3mAnt'])}."})
    for p in cx["destinosNovos"]:
        d = next(x for x in cx["destinos"] if x["pais"] == p) if p in [x["pais"] for x in cx["destinos"]] else None
        if d and d["fob3m"] >= 50_000:
            al.append({"nivel": "bom", "area": "Destinos", "titulo": f"País novo comprando: {p}",
                       "texto": f"{fmt_usd_mi(d['fob3m'])} nos últimos 3 meses; não tinha comprado nada nos mesmos meses do ano passado."})
    if us:
        ant_us = (anterior or {}).get("concorrencia") or {}
        if ant_us.get("ultimoMes") not in (None, us["ultimoMes"]):
            br = next((p for p in us["paises"] if p["pais"] == "Brasil"), None)
            al.append({"nivel": "info", "area": "Concorrência",
                       "titulo": f"Saíram as compras americanas de {mes_nome(us['ultimoMes'])}",
                       "texto": f"Os EUA compraram {fmt_usd_mi(us['total'][-1])} em portas (HTS 4418.29.80.60) de todos os países"
                                + (f"; do Brasil, {fmt_usd_mi(br['serie'][-1])}." if br else ".")})
        for p in us["paises"]:
            janela = (f"Tinha {fmt_p(p['part3Ant'])} das compras americanas de portas (HTS 4418.29.80.60); agora tem {fmt_p(p['part3'])} "
                      f"(últimos 3 meses comparados com os mesmos meses do ano passado).")
            if p["pais"] == "Brasil" and p["dpp"] <= -3:
                bh = us.get("brasilHs") or {}
                extra = ""
                if bh.get("varComex3") is not None:
                    extra = (f" Pelos dados brasileiros, as vendas de portas aos EUA {'caíram' if bh['varComex3'] < 0 else 'subiram'} "
                             f"{fmt_abs(bh['varComex3'])} nos mesmos meses. Parte da perda de participação é só porque "
                             f"os EUA registraram menos das nossas portas como \"porta\".")
                al.append({"nivel": "atencao", "area": "Concorrência",
                           "titulo": f"Brasil perde espaço nos EUA em portas (4418.29.80.60): {fmt_pp(p['dpp'])} pontos a menos",
                           "texto": janela + extra})
            elif p["pais"] != "Brasil" and p["dpp"] >= 3:
                al.append({"nivel": "atencao", "area": "Concorrência",
                           "titulo": f"{p['pais']} ganha espaço nos EUA em portas (4418.29.80.60): {fmt_pp(p['dpp'])} pontos a mais",
                           "texto": janela})
    if constr:
        ci = constr["ind"]["iniciosUni"]
        janela = (f"Média de {mes_nome(desloca(constr['ultimoMes'], -2))} a {mes_nome(constr['ultimoMes'])}: "
                  f"{ci['media3']:.0f} mil casas por ano no ritmo atual; mesmos meses do ano anterior: "
                  f"{ci['media3Ant']:.0f} mil (Census/HUD).").replace(".", ",")
        if ci["var3"] <= -10:
            al.append({"nivel": "atencao", "area": "Construção EUA",
                       "titulo": f"Menos casas sendo construídas nos EUA: {fmt_abs(ci['var3'])} abaixo de um ano antes",
                       "texto": "Casas unifamiliares iniciadas. " + janela})
        elif ci["var3"] >= 10:
            al.append({"nivel": "bom", "area": "Construção EUA",
                       "titulo": f"Mais casas sendo construídas nos EUA: {fmt_abs(ci['var3'])} acima de um ano antes",
                       "texto": "Casas unifamiliares iniciadas. " + janela})
        ant_c = (anterior or {}).get("construcao") or {}
        if ant_c.get("ultimoMes") not in (None, constr["ultimoMes"]):
            al.append({"nivel": "info", "area": "Construção EUA",
                       "titulo": f"Saíram os números de construção de casas nos EUA de {mes_nome(constr['ultimoMes'])}",
                       "texto": f"{ci['ult']:.0f} mil casas unifamiliares iniciadas, no ritmo anual com ajuste sazonal.".replace(".", ",")})
    ordem = {"critico": 0, "atencao": 1, "bom": 2, "info": 3}
    al.sort(key=lambda a: ordem[a["nivel"]])
    return al


PRIORITARIOS = {"Canadá", "Reino Unido", "França", "Alemanha", "Espanha", "Portugal", "Países Baixos",
                "Bélgica", "Irlanda", "Itália", "Polônia", "Suécia", "Dinamarca", "Áustria", "Finlândia",
                "Grécia", "Romênia", "Tchéquia", "Hungria", "Eslováquia", "Eslovênia", "Croácia", "Bulgária",
                "Lituânia", "Letônia", "Estônia", "Luxemburgo", "Malta", "Chipre"}

MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]


def mes_nome(mes):
    y, m = mes.split("-")
    return f"{MESES[int(m) - 1]}/{y}"


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    hoje = date.today()
    anterior = json.loads(SAIDA.read_text(encoding="utf-8")) if SAIDA.exists() else None
    erros = []
    try:
        cambio = coletar_cambio(hoje)
    except Exception as e:
        erros.append(f"Câmbio: {e}")
        cambio = (anterior or {}).get("cambio", [])
    try:
        cx = coletar_comex(hoje)
    except Exception as e:
        erros.append(f"Comex Stat: {e}")
        cx = (anterior or {}).get("comex")
    try:
        us = coletar_census(hoje)
    except Exception as e:
        erros.append(f"Census: {e}")
        us = (anterior or {}).get("concorrencia")
    if us and cx:
        mens = {x["mes"]: x["euaFOB"] for x in cx["mensal"]}
        u3 = us["janela3"]
        a3 = [desloca(m, -12) for m in u3]
        if all(m in mens for m in u3 + a3):
            bh = us["brasilHs"]
            c3, c3a = sum(mens[m] for m in u3), sum(mens[m] for m in a3)
            bh.update({"comexEua3": c3, "comexEua3Ant": c3a, "varComex3": variacao(c3, c3a),
                       "reg29_3": round(bh["so29_3"] / c3 * 100, 1) if c3 else None,
                       "reg29_3Ant": round(bh["so29_3Ant"] / c3a * 100, 1) if c3a else None})
    preco = (anterior or {}).get("precoEua")
    if us:
        try:
            preco = coletar_preco_unidade(us, chave_census())
        except Exception as e:
            erros.append(f"Census preço por unidade: {e}")
    try:
        constr = coletar_construcao(chave_census())
    except Exception as e:
        erros.append(f"Census construção: {e}")
        constr = (anterior or {}).get("construcao")
    portos = (anterior or {}).get("portos")
    if cx:
        try:
            portos = coletar_portos(hoje, cx)
        except Exception as e:
            erros.append(f"Comex Stat portos: {e}")
    vig = (anterior or {}).get("vigiaTarifas")
    try:
        vig = extras.coletar_tarifas(hoje, TARIFAS_CONFERIDAS_EM)
    except Exception as e:
        erros.append(f"Federal Register: {e}")
    tbasica = (anterior or {}).get("tarifaBasica")
    try:
        tbasica = extras.coletar_tarifa_basica()
    except Exception as e:
        erros.append(f"USITC tarifa normal: {e}")
    if not cambio or not cx:
        sys.exit("ERRO: sem dados suficientes. " + " | ".join(erros))
    alertas = (gerar_alertas(cambio, cx, anterior, us, constr) + extras.alertas_tarifas(vig, anterior)
               + extras.alertas_tarifa_basica(tbasica, TARIFA_NORMAL_EUA))
    alertas.sort(key=lambda a: {"critico": 0, "atencao": 1, "bom": 2, "info": 3}[a["nivel"]])

    dados = {
        "versao": 1,
        "atualizadoEm": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "cambio": cambio,
        "comex": cx,
        "concorrencia": us,
        "precoEua": preco,
        "construcao": constr,
        "portos": portos,
        "tarifaData": TARIFA_DATA,
        "tarifasConferidasEm": TARIFAS_CONFERIDAS_EM,
        "tarifasEua": TARIFAS_EUA,
        "tarifasDestino": TARIFAS_DESTINO,
        "comexFonte": "arquivo" if PELO_ARQUIVO else "api",
        "vigiaTarifas": vig,
        "tarifaBasica": tbasica,
        "alertas": alertas,
        "avisos": erros,
        "fontes": [
            {"nome": "Câmbio: Banco Central, PTAX de fechamento", "url": "https://www.bcb.gov.br/estabilidadefinanceira/historicocotacoes"},
            {"nome": "Exportações: Comex Stat (MDIC), NCM 4418.29.00", "url": "https://comexstat.mdic.gov.br/"},
            {"nome": "Importações dos EUA por origem: U.S. Census Bureau, HTS 4418.29.80.60", "url": "https://www.census.gov/foreign-trade/data/index.html"},
            {"nome": "Preço por unidade: Census, valor e quantidade das linhas HTS 4418.29.40.00, 4418.29.80.30 e 4418.29.80.60", "url": "https://hts.usitc.gov/search?query=4418.29"},
            {"nome": "Definição do valor (customs value, sem tarifa, frete e seguro): Census", "url": "https://www.census.gov/foreign-trade/reference/definitions/index.html"},
            {"nome": "Construção de casas nos EUA: Census/HUD, New Residential Construction", "url": "https://www.census.gov/construction/nrc/index.html"},
            {"nome": "Portos de embarque: Comex Stat, campo URF (URF de embarque)", "url": "https://www.gov.br/mdic/pt-br/assuntos/comercio-exterior/estatisticas/base-de-dados-bruta"},
            {"nome": "Itapoá sob a Alfândega de São Francisco do Sul: lista de recintos da Receita Federal", "url": "https://www.gov.br/receitafederal/pt-br/assuntos/aduana-e-comercio-exterior/importacao-e-exportacao/recinto-aduaneiros/arquivos-e-imagens/recintos-cod-13_maritima-para-publicacao.pdf"},
            {"nome": "EUA: Seção 301 Brasil, aviso final do USTR (15/07/2026)", "url": "https://ustr.gov/sites/default/files/files/Issue_Areas/Enforcement/Section%20301/Brazil%20301%20Final%20Action%20FRN%207-15-2026%20final.pdf"},
            {"nome": "EUA: Seção 301 trabalho forçado, aviso final do USTR (23/07/2026)", "url": "https://ustr.gov/sites/default/files/files/Press/Releases/2026/FLIP%20301%20Investigation%20Final%20Action%20FRN%207-23-26%20FINAL.pdf"},
            {"nome": "EUA: lista de isenções da CBP (4418 não isenta)", "url": "https://content.govdelivery.com/attachments/USDHSCBP/2026/07/23/file_attachments/3723786/Forced%20Labor%20HTS%20LIST.pdf"},
            {"nome": "EUA: vigia de atos sobre tarifas, Federal Register (API pública)", "url": "https://www.federalregister.gov/"},
            {"nome": "EUA: tarifa MFN 4418.29 (USITC HTS)", "url": "https://hts.usitc.gov/search?query=4418.29"},
            {"nome": "Canadá: Customs Tariff cap. 44 (CBSA)", "url": "https://www.cbsa-asfc.gc.ca/trade-commerce/tariff-tarif/2026/html/00/ch44-eng.html"},
            {"nome": "Reino Unido: UK Trade Tariff 4418295000", "url": "https://www.trade-tariff.service.gov.uk/commodities/4418295000"},
            {"nome": "União Europeia: TARIC 4418295000", "url": "https://ec.europa.eu/taxation_customs/dds2/taric/measures.jsp?Lang=en&Taric=4418295000&Area=BR"},
        ],
    }
    texto = json.dumps(dados, ensure_ascii=False, separators=(",", ":"))
    SAIDA.write_text(texto, encoding="utf-8")
    usd = next(c for c in cambio if c["moeda"] == "USD")
    print(f"OK {len(texto) / 1024:.0f} KB | USD {usd['valor']} ({usd['data']}) | "
          f"Comex até {cx['ultimoMes']} | Census até {(us or {}).get('ultimoMes', '-')} | "
          f"construção até {(constr or {}).get('ultimoMes', '-')} | {len(dados['alertas'])} alertas"
          + (f" | AVISOS: {erros}" if erros else ""))


if __name__ == "__main__":
    main()
