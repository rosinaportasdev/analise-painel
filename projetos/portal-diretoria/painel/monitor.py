import base64
import csv
import json
import os
import re
import statistics
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

PASTA = Path(__file__).resolve().parent
ESTADO = Path(os.environ.get("MONITOR_PASTA", PASTA))
ROSINA = "Rosina"
BASE_DATA = "2026-09-27"
INICIO_SEM_BASE = "2026-10-31"

AMARELO_DIAS = 45
VERMELHO_DIAS = 60
QUEDA_PONTOS = 15
MIN_EMBARQUES_JANELA = 4
JANELA_DIAS = 90
CONCORRENTE_PAROU_DIAS = 90
RECUPERADO_LACUNA_DIAS = 60
MIN_DATAS_FREQUENCIA = 4
ITERACOES = 600_000

SINONIMOS = {
    "id": {"id", "bol", "bill_of_lading", "bill of lading", "bill_of_lading_number", "identifier", "conhecimento"},
    "data": {"data", "date", "arrival_date", "arrival date", "data_chegada"},
    "fornecedor": {"fornecedor", "supplier", "shipper", "shipper_name", "exportador"},
    "comprador": {"comprador", "buyer", "consignee", "consignee_name", "importer", "importador"},
    "produto": {"produto", "product", "tipo"},
    "quantidade": {"quantidade", "quantity", "qty", "pecas"},
    "peso": {"peso", "weight", "weight_kg", "peso_kg"},
}


def senha():
    s = os.environ.get("PAINEL_SENHA", "")
    if not s:
        sys.exit("Falta a variável PAINEL_SENHA.")
    return s.encode()


def cifrar(texto):
    sal, iv = os.urandom(16), os.urandom(12)
    chave = PBKDF2HMAC(hashes.SHA256(), 32, sal, ITERACOES).derive(senha())
    c = AESGCM(chave).encrypt(iv, texto.encode("utf8"), None)
    b = lambda x: base64.b64encode(x).decode()
    return json.dumps({"s": b(sal), "i": b(iv), "n": ITERACOES, "c": b(c)})


def decifrar(conteudo):
    d = json.loads(conteudo)
    b = base64.b64decode
    chave = PBKDF2HMAC(hashes.SHA256(), 32, b(d["s"]), d["n"]).derive(senha())
    return AESGCM(chave).decrypt(b(d["i"]), b(d["c"]), None).decode("utf8")


def ler_fonte():
    cru = os.environ.get("MONITOR_FONTE")
    if cru:
        return Path(cru).read_text(encoding="utf8")
    p = PASTA / "index.html"
    if p.exists():
        return p.read_text(encoding="utf8")
    return decifrar((PASTA / "index.html.enc").read_text())


def carregar_base():
    src = ler_fonte()
    pega = lambda nome, fim: src[src.index(f"const {nome}=") + len(f"const {nome}="):src.index(fim, src.index(f"const {nome}="))]
    clientes = json.loads(pega("CLIENTES", ";"))
    comp = json.loads(pega("COMP", "\n};") + "\n}")
    e = json.loads(pega("E", "\n];") + "\n]")
    forn_txt = pega("FORN", "\n// ")
    forn = {}
    for nome, pais in re.findall(r'"?([A-Za-z][\w ]*?)"?:"([A-Z]{2})"', forn_txt):
        forn[nome] = pais
    return clientes, comp, e, forn


def chave_par(f, c):
    return f"{f}|{c}"


def novo_estado():
    return {"baseData": BASE_DATA, "bols": [], "pares": {}, "importacoes": []}


def carregar_estado():
    p = ESTADO / "historico.enc"
    if not p.exists():
        return novo_estado()
    return json.loads(decifrar(p.read_text()))


def salvar_estado(est):
    (ESTADO / "historico.enc").write_text(cifrar(json.dumps(est, ensure_ascii=False, separators=(",", ":"))))


def normaliza_cab(c):
    return c.strip().lower().replace("﻿", "")


def mapa_colunas(cab):
    mapa = {}
    for i, c in enumerate(cab):
        n = normaliza_cab(c)
        for campo, nomes in SINONIMOS.items():
            if n in nomes and campo not in mapa:
                mapa[campo] = i
    faltam = [c for c in ("id", "data", "fornecedor", "comprador") if c not in mapa]
    if faltam:
        sys.exit("A planilha precisa ter as colunas: " + ", ".join(faltam) + " (ou o equivalente em inglês).")
    return mapa


def parse_data(t):
    t = t.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(t[:10], fmt).date()
        except ValueError:
            continue
    return None


SUFIXOS = {"ltda", "ltd", "limited", "inc", "corp", "corporation", "co", "company", "llc", "l", "c", "sa", "s", "a",
           "sdn", "bhd", "pt", "tbk", "mfg", "the", "e", "de", "industria", "comercio", "mad", "madeiras"}
PAISES_PT = {"BR": "Brasil", "CL": "Chile", "EC": "Equador", "ES": "Espanha", "ID": "Indonésia", "ZA": "África do Sul",
             "PT": "Portugal", "IN": "Índia", "CN": "China", "DE": "Alemanha", "Brazil": "Brasil", "Vietnam": "Vietnã",
             "Indonesia": "Indonésia", "Malaysia": "Malásia", "Mexico": "México", "Peru": "Peru", "Panama": "Panamá",
             "Spain": "Espanha", "Republic of Korea": "Coreia do Sul", "South Korea": "Coreia do Sul",
             "Taiwan": "Taiwan", "Thailand": "Tailândia", "Philippines": "Filipinas", "Ecuador": "Equador",
             "South Africa": "África do Sul", "Canada": "Canadá", "Italy": "Itália", "Germany": "Alemanha"}


AGENTE = re.compile(r"logist|logistic|cargo|freight|shipping|maritime|forward|ocean|\blines?\b|transport|express|servicos e log|comissaria|despach|customs|broker|ceva|expeditors|kuehne|dhl|schenker|landstar|panalpina|pyramid", re.I)


def primeiro_token(nome):
    toks = [t for t in re.sub(r"[^a-z0-9 ]", " ", nome.lower()).split() if t not in SUFIXOS]
    return toks[0] if toks and len(toks[0]) >= 5 else ""


def chave_nome(nome):
    toks = [t for t in re.sub(r"[^a-z0-9 ]", " ", nome.lower()).split() if t not in SUFIXOS]
    return " ".join(toks[:2])


def casar(nome, conhecidos):
    alvo = re.sub(r"[^a-z0-9 ]", "", nome.lower()).strip()
    for k in conhecidos:
        kk = re.sub(r"[^a-z0-9 ]", "", k.lower()).strip()
        if kk == alvo or (len(kk) >= 4 and (kk in alvo or alvo in kk)):
            return k
    kn = chave_nome(nome)
    if kn:
        for k in conhecidos:
            if chave_nome(k) == kn:
                return k
    return nome.strip()


def importar_registros(regs, origem, apelidos=None):
    clientes, comp, e, forn = carregar_base()
    est = carregar_estado()
    est.setdefault("paises", {})
    forn_conhecidos = set(forn) | {x[0] for x in e} | {k.split("|", 1)[0] for k in est["pares"]}
    comp_conhecidos = set(comp) | {x[1] for x in e} | set(clientes)
    novos = ignorados_base = repetidos = invalidos = 0
    vistos = set(est["bols"])
    for r in regs:
        bol = (r.get("id") or "").strip()
        d = r.get("data")
        forn_nome, comp_nome = (r.get("fornecedor") or "").strip(), (r.get("comprador") or "").strip()
        if not bol or not d or not forn_nome or not comp_nome:
            invalidos += 1
            continue
        if bol in vistos:
            repetidos += 1
            continue
        vistos.add(bol)
        if d.isoformat() <= est["baseData"]:
            ignorados_base += 1
            continue
        fn = casar(forn_nome, forn_conhecidos)
        cn = (apelidos or {}).get(comp_nome) or casar(comp_nome, comp_conhecidos)
        forn_conhecidos.add(fn)
        comp_conhecidos.add(cn)
        par = est["pares"].setdefault(chave_par(fn, cn), {"datas": [], "produto": r.get("produto", "")})
        par["datas"].append(d.isoformat())
        if r.get("pais") and fn not in forn:
            est["paises"][fn] = r["pais"]
        est["bols"].append(bol)
        novos += 1
    for p in est["pares"].values():
        p["datas"] = sorted(p["datas"])
    est["importacoes"].append({"arquivo": origem, "em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                               "novos": novos, "repetidos": repetidos, "anterioresABase": ignorados_base, "invalidos": invalidos})
    salvar_estado(est)
    return {"novos": novos, "repetidos": repetidos, "anterioresABase": ignorados_base, "invalidos": invalidos}


def importar(caminho):
    with open(caminho, encoding="utf-8-sig", newline="") as f:
        texto = f.read()
    primeira = texto.splitlines()[0] if texto else ""
    sep = ";" if primeira.count(";") > primeira.count(",") else ","
    linhas = list(csv.reader(texto.splitlines(), delimiter=sep))
    m = mapa_colunas(linhas[0])
    regs = []
    for r in linhas[1:]:
        if not r or len(r) <= max(m.values()):
            regs.append({})
            continue
        regs.append({"id": r[m["id"]], "data": parse_data(r[m["data"]]), "fornecedor": r[m["fornecedor"]],
                     "comprador": r[m["comprador"]],
                     "produto": r[m["produto"]].strip().lower()[:1] if "produto" in m else ""})
    t = importar_registros(regs, Path(caminho).name)
    print(f"{t['novos']} embarques novos | {t['repetidos']} já registrados | {t['anterioresABase']} anteriores à base | {t['invalidos']} linhas inválidas")


def fundir_compradores(est, clientes):
    chaves = {chave_nome(n): n for n in clientes if chave_nome(n)}
    novos = {}
    movidos = 0
    for k, p in est["pares"].items():
        f, cc = k.split("|", 1)
        alvo = cc
        if cc not in clientes and chave_nome(cc) in chaves:
            alvo = chaves[chave_nome(cc)]
            movidos += 1
        q = novos.setdefault(chave_par(f, alvo), {"datas": [], "produto": p.get("produto", "")})
        q["datas"] += p["datas"]
    for p in novos.values():
        p["datas"] = sorted(p["datas"])
    est["pares"] = novos
    return movidos


def hoje_ref():
    t = os.environ.get("MONITOR_HOJE")
    return date.fromisoformat(t) if t else date.today()


def dias(a, b):
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def avaliar():
    clientes, comp, e, forn = carregar_base()
    est = carregar_estado()
    hoje = hoje_ref()
    hj = hoje.isoformat()
    base = {chave_par(x[0], x[1]): x for x in e}
    paises_novos = est.get("paises", {})
    pais = lambda f: PAISES_PT.get(forn[f], forn[f]) if f in forn else PAISES_PT.get(paises_novos.get(f, ""), paises_novos.get(f, ""))
    novas_datas = any(p["datas"] for p in est["pares"].values())
    alertas, linhas_clientes = [], []

    def fmt(d):
        return datetime.strptime(d, "%Y-%m-%d").strftime("%d/%m/%Y")

    meta = est.get("clientesMeta") or {}
    clientes = list(clientes) + [n for n in (est.get("slugs") or {}) if n not in clientes]
    for c in clientes:
        forns = {}
        for x in e:
            if x[1] == c:
                forns[x[0]] = {"base": x[2] or 0, "datas": []}
        for k, p in est["pares"].items():
            f, cc = k.split("|", 1)
            if cc == c:
                forns.setdefault(f, {"base": 0, "datas": []})["datas"] = p["datas"]
        if not forns:
            localizado = bool((est.get("slugs") or {}).get(c))
            linhas_clientes.append({"nome": c, "status": "sem_mov" if localizado else "sem_dado",
                                    "motivos": ["Sem embarques de portas desde 01/10/2026 (início da coleta)" if localizado else "Não localizado na fonte consultada."],
                                    "fornecedores": [], "participacao": None, "rosinaUltimo": None, "outrosUltimo": None})
            continue
        tem_base = any(x[1] == c for x in e)
        total = {f: v["base"] + len(v["datas"]) for f, v in forns.items()}
        soma = sum(total.values())
        part = round(total.get(ROSINA, 0) / soma * 100) if soma and ROSINA in total else None
        ros = forns.get(ROSINA, {"datas": []})["datas"]
        outras_datas = sorted(d for f, v in forns.items() if f != ROSINA for d in v["datas"])
        ros_ultimo = ros[-1] if ros else None
        outros_ultimo = outras_datas[-1] if outras_datas else None
        motivos, status = [], "verde"

        def eleva(s):
            nonlocal status
            ordem = {"verde": 0, "amarelo": 1, "vermelho": 2}
            if ordem[s] > ordem[status]:
                status = s

        for f, v in forns.items():
            if f == ROSINA or chave_par(f, c) in base:
                continue
            if v["datas"] and (tem_base or v["datas"][0] > INICIO_SEM_BASE):
                alertas.append({"nivel": "atencao", "tipo": "novo_concorrente", "cliente": c, "fornecedor": f,
                                "titulo": f"{c}: novo fornecedor identificado, {f}",
                                "texto": f"Primeiro embarque em {fmt(v['datas'][0])}; {len(v['datas'])} embarque(s) desde então (contados por conhecimento de embarque, não por volume)."})
                motivos.append(f"Novo fornecedor: {f}")
                eleva("amarelo")

        ini30 = (hoje - timedelta(days=30)).isoformat()
        r30 = sum(1 for d in ros if d > ini30)
        o30 = {f: sum(1 for d in v["datas"] if d > ini30) for f, v in forns.items() if f != ROSINA}
        o30 = {f: n for f, n in o30.items() if n}
        if o30 and sum(o30.values()) > r30:
            eleva("amarelo")
            quem = ", ".join(f"{f} ({n})" for f, n in sorted(o30.items(), key=lambda z: -z[1]))
            motivos.append(f"Últimos 30 dias: {r30} embarque(s) da Rosina contra {sum(o30.values())} de concorrentes ({quem})")
            alertas.append({"nivel": "atencao", "tipo": "concorrente_mais", "cliente": c,
                            "titulo": f"{c}: concorrentes embarcaram mais que a Rosina nos últimos 30 dias",
                            "texto": f"Rosina: {r30} embarque(s). Concorrentes: {quem}. Contado por conhecimento de embarque, não por volume."})

        if ros:
            gaps = [dias(a, b) for a, b in zip(ros, ros[1:])]
            med = statistics.median(gaps) if len(ros) >= MIN_DATAS_FREQUENCIA else None
            lim_am = max(AMARELO_DIAS, 1.5 * med) if med else AMARELO_DIAS
            lim_vm = max(VERMELHO_DIAS, 2 * med) if med else VERMELHO_DIAS
            parado = dias(ros_ultimo, hj)
            outros_recentes = outros_ultimo and dias(outros_ultimo, hj) <= parado
            if parado >= lim_am and outros_recentes:
                nivel = "vermelho" if parado >= lim_vm else "amarelo"
                eleva(nivel)
                motivos.append(f"Sem embarque da Rosina há {parado} dias, e outros fornecedores seguem embarcando")
                alertas.append({"nivel": "critico" if nivel == "vermelho" else "atencao", "tipo": "sem_embarque", "cliente": c, "fornecedor": ROSINA,
                                "titulo": f"{c}: {parado} dias sem embarque da Rosina",
                                "texto": f"Último embarque da Rosina em {fmt(ros_ultimo)}; outros fornecedores embarcaram até {fmt(outros_ultimo)}. Ausência de registro não prova que o cliente parou de comprar."})
            for a, b in zip(ros, ros[1:]):
                if dias(a, b) >= RECUPERADO_LACUNA_DIAS and dias(b, hj) <= AMARELO_DIAS:
                    alertas.append({"nivel": "bom", "tipo": "recuperado", "cliente": c, "fornecedor": ROSINA,
                                    "titulo": f"{c}: voltou a embarcar da Rosina",
                                    "texto": f"Ficou {dias(a, b)} dias sem embarque (de {fmt(a)} a {fmt(b)}) e voltou em {fmt(b)}."})
                    motivos.append("Cliente recuperado")
                    break

        jan = lambda ini, fim: [d for f, v in forns.items() for d in v["datas"] if ini < d <= fim and f == ROSINA]
        atual_ini = (hoje - timedelta(days=JANELA_DIAS)).isoformat()
        ant_ini = (hoje - timedelta(days=2 * JANELA_DIAS)).isoformat()
        todas = lambda ini, fim: [d for v in forns.values() for d in v["datas"] if ini < d <= fim]
        n_at, n_an = len(todas(atual_ini, hj)), len(todas(ant_ini, atual_ini))
        if n_at >= MIN_EMBARQUES_JANELA and n_an >= MIN_EMBARQUES_JANELA:
            p_at = len(jan(atual_ini, hj)) / n_at * 100
            p_an = len(jan(ant_ini, atual_ini)) / n_an * 100
            if p_an - p_at >= QUEDA_PONTOS:
                eleva("vermelho" if p_an - p_at >= 2 * QUEDA_PONTOS else "amarelo")
                motivos.append(f"Participação da Rosina caiu de {p_an:.0f}% para {p_at:.0f}% dos embarques")
                alertas.append({"nivel": "atencao", "tipo": "queda_participacao", "cliente": c,
                                "titulo": f"{c}: participação da Rosina caiu {p_an - p_at:.0f} pontos",
                                "texto": f"Últimos {JANELA_DIAS} dias: {p_at:.0f}% dos embarques ({n_at} no total); {JANELA_DIAS} dias antes: {p_an:.0f}% ({n_an}). Calculado por número de embarques, não por volume."})

        for f, v in forns.items():
            if f == ROSINA or len(v["datas"]) < MIN_DATAS_FREQUENCIA:
                continue
            g = [dias(a, b) for a, b in zip(v["datas"], v["datas"][1:])]
            lim = max(CONCORRENTE_PAROU_DIAS, 3 * statistics.median(g))
            sem = dias(v["datas"][-1], hj)
            if sem >= lim:
                alertas.append({"nivel": "info", "tipo": "concorrente_parou", "cliente": c, "fornecedor": f,
                                "titulo": f"{c}: {f} parou de embarcar",
                                "texto": f"Último embarque em {fmt(v['datas'][-1])}, há {sem} dias. Antes embarcava a cada {statistics.median(g):.0f} dias, em média."})

        if soma == 0:
            motivos.append("A base não traz contagem de embarques para este cliente")
        lista = sorted(({"nome": f, "pais": pais(f), "embarques": total[f], "ultimo": (v["datas"][-1] if v["datas"] else None)}
                        for f, v in forns.items()), key=lambda z: -z["embarques"])
        linhas_clientes.append({"nome": c, "status": status, "motivos": motivos, "fornecedores": lista, "participacao": part,
                                "rosinaUltimo": ros_ultimo, "outrosUltimo": outros_ultimo,
                                "ult30": {"rosina": r30, "total": r30 + sum(o30.values())}})

    for x in linhas_clientes:
        m = meta.get(x["nome"], {})
        x["origem"] = m.get("origem", "lista")
        x["rosina12m"] = m.get("rosina12m")
        if x["origem"] == "lista" and m.get("rosina12m") == 0 and x["status"] not in ("sem_dado",):
            x["motivos"].append("Nenhum embarque da Rosina nos últimos 12 meses nos registros da alfândega"
                                + ("; cliente confirmado pela Rosina, pode comprar por outro nome ou agente" if m.get("confirmado") else ""))
            if x["status"] in ("verde", "sem_mov"):
                x["status"] = "amarelo"
    for nome, m in meta.items():
        if m.get("novoEm") and dias(m["novoEm"], hj) <= 30:
            alertas.append({"nivel": "bom", "tipo": "cliente_novo", "cliente": nome,
                            "titulo": f"Cliente novo da Rosina identificado: {nome}",
                            "texto": f"Apareceu nos registros da alfândega americana recebendo portas da Rosina; entrou no monitoramento em {fmt(m['novoEm'])}."})
    conhecidos = set(comp) | {x[1] for x in e}
    conhecidos_forn = set(forn) | {x[0] for x in e}
    por_comprador, por_fornecedor = {}, {}
    for k, p in est["pares"].items():
        f, cc = k.split("|", 1)
        n = len(p["datas"])
        if not n:
            continue
        conhecido = cc in conhecidos or cc in clientes or (primeiro_token(cc) and primeiro_token(cc) in {primeiro_token(x) for x in conhecidos | set(clientes)})
        if not conhecido and not AGENTE.search(cc) and cc != "Comprador sigiloso":
            c = por_comprador.setdefault(cc, {"nome": cc, "embarques": 0, "fornecedores": set(), "primeiro": p["datas"][0]})
            c["embarques"] += n
            c["fornecedores"].add(f)
            c["primeiro"] = min(c["primeiro"], p["datas"][0])
        if AGENTE.search(f) or f == "Fornecedor sigiloso":
            continue
        fo = por_fornecedor.setdefault(f, {"nome": f, "pais": pais(f), "embarques": 0, "compradores": 0, "novo": f not in conhecidos_forn})
        fo["embarques"] += n
        fo["compradores"] += 1
    compradores_novos = sorted(por_comprador.values(), key=lambda c: -c["embarques"])
    for c in compradores_novos:
        c["fornecedores"] = sorted(c["fornecedores"])
    destaque = [c for c in compradores_novos if c["embarques"] >= 2][:5]
    if destaque:
        alertas.append({"nivel": "info", "tipo": "comprador_novo", "cliente": "",
                        "titulo": f"{len(destaque)} compradores de portas fora da carteira com embarques recentes",
                        "texto": "; ".join(f"{c['nome']} ({c['embarques']} embarques, de {', '.join(c['fornecedores'][:2])})" for c in destaque)
                                 + ". Podem ser oportunidades; confirme antes de contatar."})
    mercado = sorted(por_fornecedor.values(), key=lambda f: -f["embarques"])[:15]

    resumo = {
        "monitorados": sum(1 for x in linhas_clientes if x["status"] != "sem_dado"),
        "semMovimento": sum(1 for x in linhas_clientes if x["status"] == "sem_mov"),
        "naoLocalizados": [x["nome"] for x in linhas_clientes if x["status"] == "sem_dado"],
        "novosConcorrentes": len({a["cliente"] for a in alertas if a["tipo"] == "novo_concorrente"}),
        "quedaParticipacao": len({a["cliente"] for a in alertas if a["tipo"] == "queda_participacao"}),
        "semEmbarque": len({a["cliente"] for a in alertas if a["tipo"] == "sem_embarque"}),
        "recuperados": len({a["cliente"] for a in alertas if a["tipo"] == "recuperado"}),
        "concorrenteMais": len({a["cliente"] for a in alertas if a["tipo"] == "concorrente_mais"}),
        "pelosEmbarques": sum(1 for m in meta.values() if m.get("origem") == "embarques"),
        "clientesNovos": len({a["cliente"] for a in alertas if a["tipo"] == "cliente_novo"}),
    }
    ordem = {"critico": 0, "atencao": 1, "bom": 2, "info": 3}
    alertas.sort(key=lambda a: ordem[a["nivel"]])
    limit = ["A participação é calculada por número de embarques (conhecimentos de embarque), nunca por volume de portas.",
             "Ausência de registro não prova que o cliente parou de comprar: a fonte pode não ter o embarque."]
    if not novas_datas:
        limit.insert(0, f"Ainda não entraram embarques novos depois de {fmt(est['baseData'])}; os alertas de datas dependem deles.")
    ult = est["importacoes"][-1] if est["importacoes"] else None
    return {"geradoEm": datetime.now(timezone.utc).isoformat(timespec="seconds"), "baseData": est["baseData"],
            "ultimaImportacao": ult, "coleta": est.get("coleta"), "resumo": resumo, "clientes": linhas_clientes,
            "alertas": alertas, "limitacoes": limit, "mercado": mercado, "compradoresNovos": compradores_novos[:15]}


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "importar":
        importar(sys.argv[2])
        return
    if len(sys.argv) >= 2 and sys.argv[1] == "avaliar":
        saida = Path(sys.argv[2]) if len(sys.argv) > 2 else ESTADO / "monitor.json"
        r = avaliar()
        saida.write_text(json.dumps(r, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print(f"ok: {r['resumo']['monitorados']} clientes monitorados, {len(r['alertas'])} alertas")
        return
    sys.exit("Uso: monitor.py importar arquivo.csv | monitor.py avaliar [saida.json]")


if __name__ == "__main__":
    main()
