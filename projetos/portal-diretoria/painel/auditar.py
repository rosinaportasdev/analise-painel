import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import comex_arquivo

PASTA = Path(__file__).resolve().parent
RAIZ = PASTA.parents[2]
D = json.loads((PASTA / "dados.json").read_text(encoding="utf-8"))
falhas = []
itens = 0


class _Duplo:
    def __init__(self, *saidas):
        self.saidas = saidas
    def write(self, t):
        for o in self.saidas:
            o.write(t)
            o.flush()
        return len(t)
    def flush(self):
        for o in self.saidas:
            o.flush()


if "--log" in sys.argv:
    _log = open(PASTA / sys.argv[sys.argv.index("--log") + 1], "w", encoding="utf-8")
    sys.stdout, sys.stderr = _Duplo(sys.__stdout__, _log), _Duplo(sys.__stderr__, _log)


def etapa(txt):
    print(f"[{time.strftime('%H:%M:%S')}] {txt}", flush=True)


COMEX_INTERVALO = 15
PELO_ARQUIVO = []
_ultimo_comex = [0.0]


def get(url, body=None):
    fonte = url.split("/")[2]
    if "comexstat" in url and body and PELO_ARQUIVO:
        return comex_arquivo.responder(body)
    for tentativa in range(5):
        if "comexstat" in url:
            falta = COMEX_INTERVALO - (time.time() - _ultimo_comex[0])
            if falta > 0:
                time.sleep(falta)
        req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None,
                                     headers={"Content-Type": "application/json", "User-Agent": "auditoria-painel"})
        try:
            return json.loads(urllib.request.urlopen(req, timeout=120).read().decode("utf-8"))
        except (urllib.error.URLError, http.client.HTTPException, ConnectionError, ValueError, TimeoutError) as e:
            codigo = getattr(e, "code", None)
            limite = codigo == 429
            fora = codigo in (500, 502, 503, 504) or not isinstance(e, urllib.error.HTTPError)
            if not (limite or fora) or tentativa == 4 or (fora and tentativa == 2):
                if "comexstat" in url and body:
                    try:
                        etapa("  API do Comex Stat fora do ar; conferindo pelo arquivo público do MDIC")
                        r = comex_arquivo.responder(body)
                        PELO_ARQUIVO.append(url)
                        return r
                    except Exception as e2:
                        etapa(f"  arquivo público também falhou: {e2}")

                sys.exit(f"\nAUDITORIA INTERROMPIDA: {fonte} não respondeu ({codigo or type(e).__name__}) "
                         f"em {tentativa + 1} tentativas. Nada foi publicado; tente de novo mais tarde.")
            pausa = 30 * (tentativa + 1) if limite else 20 * (tentativa + 1)
            etapa(f"  {fonte} respondeu {codigo or type(e).__name__}; nova tentativa em {pausa} s")
            time.sleep(pausa)
        finally:
            if "comexstat" in url:
                _ultimo_comex[0] = time.time()


def confere(nome, painel, fonte, tol=0.0):
    global itens
    itens += 1
    ok = (painel is None and fonte is None) or (
        painel is not None and fonte is not None and abs(float(painel) - float(fonte)) <= tol)
    if not ok:
        falhas.append(f"{nome}: painel={painel} fonte={fonte}")
    return ok


def var(a, b):
    return None if not b else (a / b - 1) * 100


etapa("Início da auditoria")

etapa("1/6 Câmbio (Banco Central)")
SGS = {"USD": 1, "EUR": 21619}
for c in D["cambio"]:
    ini = (date.fromisoformat(c["data"]) - timedelta(days=400)).strftime("%d/%m/%Y")
    fim = date.fromisoformat(c["data"]).strftime("%d/%m/%Y")
    s = get(f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{SGS[c['moeda']]}/dados?formato=json&dataInicial={ini}&dataFinal={fim}")
    serie = [(f"{x['data'][6:]}-{x['data'][3:5]}-{x['data'][:2]}", float(x["valor"])) for x in s]
    d_ult, v_ult = serie[-1]
    def em(dia):
        cand = [v for d, v in serie if d <= dia]
        return cand[-1] if cand else None
    du = date.fromisoformat(d_ult)
    m = c["moeda"]
    confere(f"{m} data", c["data"] == d_ult, True)
    confere(f"{m} valor", c["valor"], v_ult, 1e-9)
    confere(f"{m} var dia", c["var1d"], var(v_ult, serie[-2][1]), 0.001)
    confere(f"{m} var 7d", c["var7d"], var(v_ult, em(str(du - timedelta(days=7)))), 0.001)
    confere(f"{m} var 30d", c["var30d"], var(v_ult, em(str(du - timedelta(days=30)))), 0.001)
    confere(f"{m} var ano", c["varAno"], var(v_ult, em(f"{du.year - 1}-12-31")), 0.001)
    j90 = [v for d, v in serie if d >= str(du - timedelta(days=90))]
    confere(f"{m} mín 90d", c["min90"], min(j90), 1e-9)
    confere(f"{m} máx 90d", c["max90"], max(j90), 1e-9)
    pts = {p["d"]: p["v"] for p in c["serie"]}
    dif = [d for d, v in serie if d in pts and abs(pts[d] - v) > 1e-9]
    confere(f"{m} série do gráfico ({len(pts)} dias)", len(dif), 0)


etapa("2/6 Vendas do Brasil (Comex Stat)")
CX = "https://api-comexstat.mdic.gov.br/general?language=pt"
cx = D["comex"]
meses = [x["mes"] for x in cx["mensal"]]


def ano_a_ano(filtros, detalhes, metricas):
    out = []
    for ano in sorted({m[:4] for m in meses}):
        out += get(CX, {"flow": "export", "monthDetail": True, "period": {"from": f"{ano}-01", "to": f"{ano}-12"},
                        "filters": filtros, "details": detalhes, "metrics": metricas})["data"]["list"]
    return out
NCM = [{"filter": "ncm", "values": ["44182900"]}]
tot = ano_a_ano(NCM, [], ["metricFOB", "metricKG"])
eua = ano_a_ano(NCM + [{"filter": "country", "values": [249]}], [], ["metricFOB"])
uf = ano_a_ano(NCM, ["state"], ["metricFOB"])
T = {f"{x['year']}-{x['monthNumber']}": (int(x["metricFOB"]), int(x["metricKG"])) for x in tot}
E = {f"{x['year']}-{x['monthNumber']}": int(x["metricFOB"]) for x in eua}
SC = {f"{x['year']}-{x['monthNumber']}": int(x["metricFOB"]) for x in uf if x["state"] == "Santa Catarina"}
for x in cx["mensal"]:
    mm = x["mes"]
    confere(f"Comex {mm} Brasil", x["brFOB"], T.get(mm, (0, 0))[0])
    confere(f"Comex {mm} EUA", x["euaFOB"], E.get(mm, 0))
    confere(f"Comex {mm} SC", x["scFOB"], SC.get(mm, 0))
    confere(f"Comex {mm} US$/kg", x["usdKg"], round(T[mm][0] / T[mm][1], 3), 0.0005)
itens += 1
if max(T) != cx["ultimoMes"]:
    falhas.append(f"Comex último mês: painel={cx['ultimoMes']} fonte={max(T)}")

j3, a3 = cx["mesesJanela"], [f"{int(m[:4]) - 1}{m[4:]}" for m in cx["mesesJanela"]]
def por_pais(m0, m1):
    r = get(CX, {"flow": "export", "monthDetail": False, "period": {"from": m0, "to": m1},
                 "filters": [{"filter": "ncm", "values": ["44182900"]}], "details": ["country"], "metrics": ["metricFOB"]})["data"]["list"]
    return {x["country"]: int(x["metricFOB"]) for x in r}
P3, PA = por_pais(j3[0], j3[-1]), por_pais(a3[0], a3[-1])
t3 = sum(P3.values())
for x in cx["destinos"]:
    confere(f"Destino {x['pais']} 3m", x["fob3m"], P3.get(x["pais"], 0))
    confere(f"Destino {x['pais']} ano ant.", x["fob3mAnt"], PA.get(x["pais"], 0))
    confere(f"Destino {x['pais']} parte", x["part"], round(P3.get(x["pais"], 0) / t3 * 100, 1), 0.05)
    confere(f"Destino {x['pais']} mudança", x["var"], var(P3.get(x["pais"], 0), PA.get(x["pais"], 0)), 0.001)
top_fonte = [p for p, _ in sorted(P3.items(), key=lambda kv: -kv[1])[:15]]
itens += 1
if [x["pais"] for x in cx["destinos"]] != top_fonte:
    falhas.append(f"Ordem/lista dos 15 destinos difere da fonte: {top_fonte}")
novos_fonte = sorted(p for p, v in P3.items() if v and not PA.get(p))
itens += 1
if sorted(cx["destinosNovos"]) != novos_fonte:
    falhas.append(f"Países novos: painel={cx['destinosNovos']} fonte={novos_fonte}")


M = {x["mes"]: x for x in cx["mensal"]}
ult = cx["ultimoMes"]
ant = f"{int(ult[:4]) - 1}{ult[4:]}"
pre = [M[m]["euaFOB"] for m in ("2026-04", "2026-05", "2026-06")]
print("Indicadores de vendas (para conferir com a tela):")
print(f"  Brasil vendeu em {ult}: US$ {T[ult][0] / 1e6:.1f} mi; vs {ant}: {var(T[ult][0], T[ant][0]):+.1f}%")
print(f"  EUA no mês: US$ {E[ult] / 1e6:.1f} mi; vs média abr–jun/2026: {var(E[ult], sum(pre) / 3):+.1f}%")
e3 = sum(E[m] for m in meses[-3:]); b3 = sum(T[m][0] for m in meses[-3:]); s3 = sum(SC[m] for m in meses[-3:])
print(f"  Dependência dos EUA 3m: {e3 / b3 * 100:.1f}%  | SC 3m: {s3 / b3 * 100:.0f}%")
print(f"  US$/kg {T[ult][0] / T[ult][1]:.2f} vs um ano antes {var(T[ult][0] / T[ult][1], T[ant][0] / T[ant][1]):+.1f}%")


etapa("3/6 Compras dos EUA (Census)")
us = D.get("concorrencia")
if us:
    k = (RAIZ / "census_key.txt").read_text(encoding="utf-8").strip()
    CEN = "https://api.census.gov/data/timeseries/intltrade/imports/hs"
    cod = {"México": "2010", "Canadá": "1220", "Brasil": "3510", "Indonésia": "5600", "Chile": "3370",
           "China": "5700", "Vietnã": "5520", "Itália": "4759", "Malásia": "5570", "Alemanha": "4280"}
    cod.update({p["pais"]: p["codigo"] for p in us["paises"] if p.get("codigo")})
    hts = "4418298060" if us.get("hts") == "4418.29.80.60" else "441829"
    nivel = "&COMM_LVL=HS10" if len(hts) == 10 else ""
    def tabela(r):
        cab = r[0]
        return [dict(zip(cab, x)) for x in r[1:]]
    def serie(c, codigo=hts, lvl=nivel):
        r = tabela(get(f"{CEN}?get=GEN_VAL_MO{lvl}&I_COMMODITY={codigo}&time=from+{us['meses'][0]}&CTY_CODE={c}&key={k}"))
        return {x["time"]: int(x["GEN_VAL_MO"]) for x in r}
    tot_r = tabela(get(f"{CEN}?get=GEN_VAL_MO{nivel}&I_COMMODITY={hts}&time=from+{us['meses'][0]}&key={k}"))
    TT = {x["time"]: int(x["GEN_VAL_MO"]) for x in tot_r if x.get("CTY_CODE", "-") in ("-", None)}
    tot6 = tabela(get(f"{CEN}?get=GEN_VAL_MO&I_COMMODITY=441829&time=from+{us['meses'][0]}&key={k}"))
    TT6 = {x["time"]: int(x["GEN_VAL_MO"]) for x in tot6}
    itens += 1
    if max(TT) != us["ultimoMes"]:
        falhas.append(f"Census último mês: painel={us['ultimoMes']} fonte={max(TT)}")
    for i, m in enumerate(us["meses"]):
        confere(f"Census total {m}", us["total"][i], TT.get(m, 0))
    u12 = us["meses"][-12:]; u3 = us["janela3"]; a3u = [f"{int(m[:4]) - 1}{m[4:]}" for m in u3]
    t12, t3u, ta3 = sum(TT[m] for m in u12), sum(TT[m] for m in u3), sum(TT[m] for m in a3u)
    confere("Census total 12m", us["total12"], t12)
    for p in us["paises"]:
        if not p.get("codigo"):
            falhas.append(f"Census: sem código de país para auditar {p['pais']}")
            continue
        sp = serie(p["codigo"])
        v12 = sum(sp.get(m, 0) for m in u12); v3 = sum(sp.get(m, 0) for m in u3); va3 = sum(sp.get(m, 0) for m in a3u)
        confere(f"Census {p['pais']} 12m", p["v12"], v12)
        confere(f"Census {p['pais']} part 12m", p["part12"], v12 / t12 * 100, 0.006)
        confere(f"Census {p['pais']} part 3m", p["part3"], v3 / t3u * 100, 0.006)
        confere(f"Census {p['pais']} part 3m ano ant.", p["part3Ant"], va3 / ta3 * 100, 0.006)
        confere(f"Census {p['pais']} série", sum(1 for i, m in enumerate(us["meses"]) if p["serie"][i] != sp.get(m, 0)), 0)
    bh = us["brasilHs"]
    br = get(f"{CEN}?get=I_COMMODITY,GEN_VAL_MO&COMM_LVL=HS6&I_COMMODITY=4418*&time={us['ultimoMes']}&CTY_CODE=3510&key={k}")
    B = {x[0]: int(x[1]) for x in br[1:]}
    confere("Census Brasil 4418.29 último mês", bh["portas441829"], B.get("441829", 0))
    confere("Census Brasil 4418.99 último mês", bh["marcenaria441899"], B.get("441899", 0))
    confere("Census Brasil 4418.21 último mês", bh["tropical441821"], B.get("441821", 0))
    spb = serie("3510", "441829", "")
    confere("Brasil 4418.29 3m (EUA)", bh["so29_3"], sum(spb.get(m, 0) for m in u3))
    confere("Brasil 4418.29 3m ano ant. (EUA)", bh["so29_3Ant"], sum(spb.get(m, 0) for m in a3u))
    confere("Brasil portas aos EUA 3m (Comex)", bh["comexEua3"], sum(E[m] for m in u3))
    confere("Brasil portas aos EUA 3m ano ant. (Comex)", bh["comexEua3Ant"], sum(E[m] for m in a3u))


etapa("4/6 Preço por unidade (Census)")
pe = D.get("precoEua")
if pe and us:
    linhas10 = ("4418294000", "4418298030", "4418298060")
    def hs10(c):
        r = get(f"{CEN}?get=I_COMMODITY,UNIT_QY1,GEN_VAL_MO,GEN_QY1_MO&COMM_LVL=HS10&I_COMMODITY=441829*"
                f"&time=from+{min(us['meses'])}&CTY_CODE={c}&key={k}")
        h = r[0]
        return [dict(zip(h, x)) for x in r[1:]]
    u3p = pe["janela3"]; a3p = [f"{int(m[:4]) - 1}{m[4:]}" for m in u3p]
    u12p = us["meses"][-12:]
    cod_pe = dict(cod, **{"Todos os países": "-"})
    for p in pe["paises"]:
        if p["pais"] not in cod_pe:
            falhas.append(f"Preço: sem código para auditar {p['pais']}")
            continue
        rr = hs10(cod_pe[p["pais"]])
        itens += 1
        fora = {x["I_COMMODITY"] for x in rr} - set(linhas10)
        unid = {x["UNIT_QY1"] for x in rr if int(x["GEN_QY1_MO"])}
        if fora or unid - {"NO"}:
            falhas.append(f"Preço {p['pais']}: linhas/unidades inesperadas {fora} {unid}")
        def soma(meses, linha=None, campo="GEN_VAL_MO"):
            return sum(int(x[campo]) for x in rr if x["time"] in meses and (linha is None or x["I_COMMODITY"] == linha))
        v3, q3 = soma(u3p), soma(u3p, campo="GEN_QY1_MO")
        v3a, q3a = soma(a3p), soma(a3p, campo="GEN_QY1_MO")
        q12 = soma(u12p, campo="GEN_QY1_MO")
        vl, ql = soma(u3p, linhas10[2]), soma(u3p, linhas10[2], "GEN_QY1_MO")
        n = p["pais"]
        confere(f"Preço {n} valor 3m", p["v3"], v3)
        confere(f"Preço {n} unidades 3m", p["q3"], q3)
        confere(f"Preço {n} unidades 3m ano ant.", p["q3Ant"], q3a)
        confere(f"Preço {n} US$/unid. 3m", p["pu3"], round(v3 / q3, 2) if q3 >= 1000 else None, 0.005)
        confere(f"Preço {n} US$/unid. 3m ano ant.", p["pu3Ant"], round(v3a / q3a, 2) if q3a >= 1000 else None, 0.005)
        confere(f"Preço {n} unidades 12m", p["q12"], q12)
        confere(f"Preço {n} US$/unid. linha principal", p["pu3Linha"], round(vl / ql, 2) if ql >= 1000 else None, 0.005)
        vla, qla = soma(a3p, linhas10[2]), soma(a3p, linhas10[2], "GEN_QY1_MO")
        pla = round(vla / qla, 2) if qla >= 1000 else None
        pl = round(vl / ql, 2) if ql >= 1000 else None
        confere(f"Preço {n} US$/unid. linha principal ano ant.", p["pu3LinhaAnt"], pla, 0.005)
        confere(f"Preço {n} mudança linha principal", p["varLinha"], var(pl, pla) if pl and pla else None, 0.001)
        confere(f"Preço {n} parte na linha principal", p["partLinha"], round(ql / q3 * 100, 1) if q3 else None, 0.05)
        if n in pe.get("anual", {}):
            for ano, linhas in pe["anual"][n].items():
                for linha, x in linhas.items():
                    va = sum(int(y["GEN_VAL_MO"]) for y in rr if y["time"].startswith(ano) and y["I_COMMODITY"] == linha)
                    qa = sum(int(y["GEN_QY1_MO"]) for y in rr if y["time"].startswith(ano) and y["I_COMMODITY"] == linha)
                    confere(f"Preço {n} {ano} {linha} valor", x["v"], va)
                    confere(f"Preço {n} {ano} {linha} unidades", x["q"], qa)
                    confere(f"Preço {n} {ano} {linha} US$/unid.", x["pu"], round(va / qa, 2) if qa >= 1000 else None, 0.005)

        if n == "Todos os países":
            confere("Preço: 3 linhas = total 4418.29 (3m)", v3, sum(TT6[m] for m in u3p))
        else:
            sp6 = serie(cod[n], "441829", "")
            confere(f"Preço {n}: 3 linhas = total 4418.29 (3m)", v3, sum(sp6.get(m, 0) for m in u3p))
        ks = "todos" if n == "Todos os países" else n
        if ks in pe["series"]:
            mm = pe["meses"]
            ser = [round(sum(int(x["GEN_VAL_MO"]) for x in rr if x["time"] == m and x["I_COMMODITY"] == linhas10[2]) /
                         q, 2) if (q := sum(int(x["GEN_QY1_MO"]) for x in rr if x["time"] == m and x["I_COMMODITY"] == linhas10[2])) >= 1000 else None
                   for m in mm]
            confere(f"Preço {n} série mensal ({len(mm)} meses)",
                    sum(1 for a, b in zip(pe["series"][ks], ser) if (a is None) != (b is None) or (a is not None and abs(a - b) > 0.005)), 0)


etapa("5/6 Construção nos EUA (Census)")
co = D.get("construcao")
if co:
    import io
    import warnings
    import openpyxl
    def planilha(nome):
        url = f"https://www.census.gov/construction/nrc/xls/{nome}"
        for tentativa in range(4):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "auditoria-painel"})
                bruto = urllib.request.urlopen(req, timeout=120).read()
                break
            except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError):
                if tentativa == 3:
                    raise
                time.sleep(30 * (tentativa + 1))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            ws = openpyxl.load_workbook(io.BytesIO(bruto), data_only=True)["Seasonally Adjusted"]
        return {r[0].strftime("%Y-%m"): (float(r[1]), float(r[2])) for r in ws.iter_rows(values_only=True)
                if r and hasattr(r[0], "strftime") and isinstance(r[1], (int, float)) and isinstance(r[2], (int, float))}
    INI, LIC = planilha("starts_cust.xlsx"), planilha("permits_cust.xlsx")
    FONTE_C = {"inicios": {m: v[0] for m, v in INI.items()}, "iniciosUni": {m: v[1] for m, v in INI.items()},
               "licencas": {m: v[0] for m, v in LIC.items()}, "licencasUni": {m: v[1] for m, v in LIC.items()}}
    for chave_s, f in FONTE_C.items():
        itens += 1
        if max(f) != co["ultimoMes"]:
            falhas.append(f"Construção {chave_s}: último mês painel={co['ultimoMes']} planilha do Census={max(f)}")
        dif = [m for m, v in zip(co["meses"], co[chave_s]) if f.get(m) is None or abs(f[m] - v) > 1e-9]
        confere(f"Construção {chave_s} série ({len(co['meses'])} meses)", len(dif), 0)
        if dif:
            falhas.append(f"Construção {chave_s} difere em {dif[:6]}")
        ult_c = co["ultimoMes"]
        mm3 = [f"{(int(ult_c[:4]) * 12 + int(ult_c[5:]) - 1 - i) // 12}-{(int(ult_c[:4]) * 12 + int(ult_c[5:]) - 1 - i) % 12 + 1:02d}" for i in range(3)]
        aa3 = [f"{int(m[:4]) - 1}{m[4:]}" for m in mm3]
        ind = co["ind"][chave_s]
        a12 = f"{int(ult_c[:4]) - 1}{ult_c[4:]}"
        confere(f"Construção {chave_s} último", ind["ult"], f[ult_c])
        confere(f"Construção {chave_s} um ano antes", ind["ant12"], f[a12])
        confere(f"Construção {chave_s} var 12m", ind["var12"], var(f[ult_c], f[a12]), 0.001)
        confere(f"Construção {chave_s} média 3m", ind["media3"], sum(f[m] for m in mm3) / 3, 0.051)
        confere(f"Construção {chave_s} média 3m ano ant.", ind["media3Ant"], sum(f[m] for m in aa3) / 3, 0.051)
        confere(f"Construção {chave_s} var 3m", ind["var3"], var(sum(f[m] for m in mm3), sum(f[m] for m in aa3)), 0.001)


etapa("6/6 Portos de embarque (Comex Stat)")
po = D.get("portos")
if po:
    j3p = po["janela3"]; a3pp = [f"{int(m[:4]) - 1}{m[4:]}" for m in j3p]
    def por_urf(codigo, meses_q):
        out = defaultdict(int)
        anos = defaultdict(list)
        for m in meses_q:
            anos[m[:4]].append(m)
        for ano, ms in anos.items():
            r = get(CX, {"flow": "export", "monthDetail": True, "period": {"from": min(ms), "to": max(ms)},
                         "filters": [{"filter": "ncm", "values": ["44182900"]}, {"filter": "urf", "values": [codigo]}],
                         "details": ["state"], "metrics": ["metricFOB"]})["data"]["list"]
            for x in r:
                mes = f"{x['year']}-{x['monthNumber']}"
                if mes in ms:
                    out[(mes, x["state"])] += int(x["metricFOB"])
                    out[(mes, "*")] += int(x["metricFOB"])
        return out
    cache = {}
    for escopo, uf_f in (("brasil", "*"), ("sc", "Santa Catarina")):
        t = po[escopo]
        for l in t["linhas"]:
            if l["cod"] not in cache:
                cache[l["cod"]] = por_urf(l["cod"], j3p + a3pp)
            o = cache[l["cod"]]
            f3 = sum(o.get((m, uf_f), 0) for m in j3p); f3a = sum(o.get((m, uf_f), 0) for m in a3pp)
            confere(f"Porto {escopo} {l['nome']} 3m", l["fob3"], f3)
            confere(f"Porto {escopo} {l['nome']} 3m ano ant.", l["fob3Ant"], f3a)
            confere(f"Porto {escopo} {l['nome']} parte", l["part"], round(f3 / t["total3"] * 100, 1), 0.05)
            confere(f"Porto {escopo} {l['nome']} mudança", l["var"], var(f3, f3a), 0.001)

        ref3 = sum(T[m][0] for m in j3p) if escopo == "brasil" else sum(SC[m] for m in j3p)
        ref3a = sum(T[m][0] for m in a3pp) if escopo == "brasil" else sum(SC[m] for m in a3pp)
        confere(f"Portos {escopo}: soma das URFs = total 3m", t["total3"], ref3)
        confere(f"Portos {escopo}: soma das URFs = total 3m ano ant.", t["total3Ant"], ref3a)
        confere(f"Portos {escopo}: linhas + outros = total 3m", sum(l["fob3"] for l in t["linhas"]) + t["outros3"], t["total3"])
    print("Portos de embarque (3m, Brasil):", ", ".join(f"{l['nome']} {l['part']}%" for l in po["brasil"]["linhas"][:4]))


etapa("Tarifas: atos do Federal Register")
for d in (D.get("vigiaTarifas") or {}).get("docs", []):
    f = get(f"https://www.federalregister.gov/api/v1/documents/{d['numero']}.json")
    confere(f"Federal Register {d['numero']} título", f.get("title") == d["titulo"], True)
    confere(f"Federal Register {d['numero']} data", f.get("publication_date") == d["data"], True)

if D.get("tarifaBasica"):
    tb = D["tarifaBasica"]
    try:
        req = urllib.request.Request("https://hts.usitc.gov/reststop/search?keyword=4418.29", headers={"User-Agent": "auditoria-painel"})
        linhas = json.loads(urllib.request.urlopen(req, timeout=60).read().decode("utf-8"))
    except Exception as e:
        linhas = None
        etapa(f"  USITC não respondeu ({type(e).__name__}); a tarifa normal fica com a última conferência")
    if linhas is not None:
        f = next((x for x in linhas if x["htsno"] == "4418.29.40.00"), {})
        confere("USITC tarifa normal 4418.29.40.00", tb["geral"], float(f.get("general", "x").rstrip("%")) if f.get("general", "").endswith("%") else None, 1e-9)
        confere("USITC tarifa especial (acordos)", tb["especial"] == f.get("special"), True)

if PELO_ARQUIVO:
    print("Comex Stat conferido pelo arquivo público do MDIC (a API estava fora do ar).")
    if D.get("comexFonte") == "arquivo":
        print("Atenção: a coleta e a conferência leram o mesmo arquivo; os valores não foram comparados com a API.")
etapa("Fim da auditoria")
print(f"\n{itens} itens conferidos; {len(falhas)} divergência(s).")
for f in falhas:
    print("  DIVERGE:", f)
sys.exit(1 if falhas else 0)
