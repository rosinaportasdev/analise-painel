import csv
import io
import urllib.request

BASE = "https://balanca.mdic.gov.br/balanca/bd"
NCM = "44182900"
_cache = {}


def _abrir(url):
    req = urllib.request.Request(url, headers={"User-Agent": "analise-painel"})
    return urllib.request.urlopen(req, timeout=180)


def _tabela(nome, chave, valor):
    with _abrir(f"{BASE}/tabelas/{nome}.csv") as r:
        texto = r.read().decode("latin-1")
    return {l[chave]: l[valor] for l in csv.DictReader(io.StringIO(texto), delimiter=";")}


def _linhas_ano(ano):
    if ano in _cache:
        return _cache[ano]
    alvo = f'"{NCM}"'.encode()
    cab, out = None, []
    with _abrir(f"{BASE}/comexstat-bd/ncm/EXP_{ano}.csv") as r:
        for bruto in r:
            if cab is None:
                cab = [c.strip('"') for c in bruto.decode().strip().split(";")]
                continue
            if alvo not in bruto:
                continue
            campos = [c.strip('"') for c in bruto.decode().strip().split(";")]
            d = dict(zip(cab, campos))
            if d["CO_NCM"] == NCM:
                out.append(d)
    _cache[ano] = out
    return out


def _nomes():
    if "nomes" not in _cache:
        _cache["nomes"] = {
            "pais": _tabela("PAIS", "CO_PAIS", "NO_PAIS"),
            "uf": _tabela("UF", "SG_UF", "NO_UF"),
            "urf": _tabela("URF", "CO_URF", "NO_URF"),
        }
    return _cache["nomes"]


def responder(corpo):
    if corpo.get("flow") != "export":
        raise RuntimeError("o arquivo público só foi preparado para exportações")
    de, ate = corpo["period"]["from"], corpo["period"]["to"]
    filtros = {f["filter"]: {str(v) for v in f["values"]} for f in corpo.get("filters", [])}
    detalhes = set(corpo.get("details", []))
    por_mes = corpo.get("monthDetail", False)
    nomes = _nomes()
    soma = {}
    for ano in range(int(de[:4]), int(ate[:4]) + 1):
        for d in _linhas_ano(ano):
            mes = f"{d['CO_ANO']}-{d['CO_MES']}"
            if not (de <= mes <= ate):
                continue
            if "country" in filtros and d["CO_PAIS"].lstrip("0") not in {v.lstrip("0") for v in filtros["country"]}:
                continue
            if "urf" in filtros and d["CO_URF"] not in filtros["urf"]:
                continue
            chave = (
                d["CO_ANO"] if por_mes else None,
                d["CO_MES"] if por_mes else None,
                nomes["pais"].get(d["CO_PAIS"], d["CO_PAIS"]) if "country" in detalhes else None,
                nomes["uf"].get(d["SG_UF_NCM"], d["SG_UF_NCM"]) if "state" in detalhes else None,
                nomes["urf"].get(d["CO_URF"], d["CO_URF"]) if "urf" in detalhes else None,
            )
            s = soma.setdefault(chave, [0, 0])
            s[0] += int(d["VL_FOB"])
            s[1] += int(d["KG_LIQUIDO"])
    lista = []
    for (ano, mes, pais, uf, urf), (fob, kg) in soma.items():
        linha = {"metricFOB": str(fob), "metricKG": str(kg)}
        if por_mes:
            linha["year"], linha["monthNumber"] = ano, mes
        if pais is not None:
            linha["country"] = pais
        if uf is not None:
            linha["state"] = uf
        if urf is not None:
            linha["urf"] = urf
        lista.append(linha)
    return {"success": True, "data": {"list": lista}}
