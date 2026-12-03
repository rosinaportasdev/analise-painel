import json
import re
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import monitor

URL = "https://data.importyeti.com"
PASTA = Path(__file__).resolve().parent
RAIZ = PASTA.parents[2]

INICIO_CLIENTES = date(2026, 10, 1)
BUSCAS_MERCADO = {
    "hs441829": ({"hs_code": "441829*"}, date(2026, 11, 19)),
    "hs441820": ({"hs_code": "441820*"}, date(2026, 10, 1)),
    "pinus": ({"product_description": "(door OR doors) AND (pine OR pinus OR radiata OR elliottis)"}, date(2026, 10, 1)),
}
REVISAR_DIAS = 10
ESPERA_MERCADO_DIAS = 7
MAX_CREDITOS_POR_COLETA = float(os.environ.get("IY_MAX_CREDITOS", "40"))
SALDO_MINIMO = 5


def chave():
    k = os.environ.get("IMPORTYETI_KEY", "").strip()
    arq = RAIZ / "importyeti.key"
    if not k and arq.exists():
        k = arq.read_text(encoding="ascii").strip()
    return k


class SemCredito(Exception):
    pass


class Coleta:
    def __init__(self, k):
        self.k = k
        self.gasto = 0.0
        self.saldo = None

    def get(self, caminho, **params):
        q = "?" + urllib.parse.urlencode(params) if params else ""
        req = urllib.request.Request(URL + caminho + q, headers={"IYApiKey": self.k, "Accept": "application/json"})
        for tentativa in range(3):
            try:
                with urllib.request.urlopen(req, timeout=90) as r:
                    dados = json.loads(r.read())
                break
            except urllib.error.HTTPError as e:
                if e.code == 403:
                    raise SemCredito("sem créditos na ImportYeti")
                if e.code in (429, 500, 502, 503, 504) and tentativa < 2:
                    time.sleep(20 * (tentativa + 1))
                    continue
                raise RuntimeError(f"ImportYeti respondeu {e.code}")
        self.gasto += dados.get("requestCost") or 0
        if dados.get("creditsRemaining") is not None:
            self.saldo = dados["creditsRemaining"]
        return dados

    def embarques(self, inicio, fim, **filtros):
        saida, pagina = [], 1
        while True:
            if self.saldo is not None and self.saldo < SALDO_MINIMO:
                raise SemCredito(f"saldo abaixo de {SALDO_MINIMO} créditos")
            if self.gasto >= MAX_CREDITOS_POR_COLETA:
                raise SemCredito(f"limite de {MAX_CREDITOS_POR_COLETA} créditos por coleta atingido")
            r = self.get("/v1.0/powerquery/us-import/bols", start_date=f"{inicio:%m/%d/%Y}", end_date=f"{fim:%m/%d/%Y}",
                         page_size=100, page=pagina, **filtros)
            bloco = (r.get("data") or {}).get("data") or []
            saida += bloco
            total = (r.get("data") or {}).get("totalCount") or 0
            if len(bloco) < 100 or len(saida) >= total:
                return saida
            pagina += 1


PORTA = re.compile(r"\bdoors?\b", re.I)
MADEIRA = re.compile(r"\b(wood|wooden|pine|pinus|radiata|elliottis|timber|mdf|veneer)", re.I)
NAO_PORTA = re.compile(r"sill|hinge|lock|handle|knob|screw|hardware|extender|weatherstrip|glass panel|plastic|steel|fiberglass|aluminum|pvc|vinyl", re.I)


def e_porta(x):
    hs = str(x.get("hs_code") or "")
    desc = x.get("product_description") or ""
    if NAO_PORTA.search(desc):
        return False
    return hs.startswith("4418") or (bool(PORTA.search(desc)) and bool(MADEIRA.search(desc)))


def registro(x, comprador):
    try:
        d = datetime.strptime(x.get("arrival_date", ""), "%m/%d/%Y").date()
    except ValueError:
        d = None
    conteineres = ",".join(sorted(c.get("id") or "" for c in (x.get("containers") or [])))
    ident = x.get("bol_number") or (x.get("master_bol_number") and f"{x['master_bol_number']}|{conteineres}")
    if not ident and d and conteineres:
        ident = f"{d}|{conteineres}"
    return {"id": ident, "data": d, "fornecedor": x.get("supplier_name") or "Fornecedor sigiloso",
            "comprador": comprador or "Comprador sigiloso", "produto": "p", "pais": x.get("supplier_country") or ""}


def main():
    forcar = "--forcar" in sys.argv
    k = chave()
    if not k:
        print("ImportYeti: sem chave, coleta pulada")
        return
    hoje = date.today()
    est = monitor.carregar_estado()
    anterior = est.get("coleta") or {}
    if anterior.get("dia") == hoje.isoformat() and not forcar:
        print("ImportYeti: coleta de hoje já feita")
        return
    cli_ate = date.fromisoformat(anterior["clientesAte"]) if anterior.get("clientesAte") else None
    ini_cli = max(INICIO_CLIENTES, cli_ate - timedelta(days=REVISAR_DIAS)) if cli_ate else INICIO_CLIENTES
    mercado = dict(anterior.get("mercado") or {})
    if anterior.get("mercadoAte") and "hs441829" not in mercado:
        mercado["hs441829"] = anterior["mercadoAte"]
    mer_fim = hoje - timedelta(days=ESPERA_MERCADO_DIAS)
    c = Coleta(k)
    regs, erro = [], None
    clientes = est.get("slugs") or {}
    por_slug = {v: n for n, v in clientes.items() if v}
    try:
        for nome, slug in clientes.items():
            if not slug:
                continue
            regs += [registro(x, nome) for x in c.embarques(ini_cli, hoje, company=slug) if e_porta(x)]
        for chave_busca, (filtro, inicio) in BUSCAS_MERCADO.items():
            feito = date.fromisoformat(mercado[chave_busca]) if mercado.get(chave_busca) else inicio - timedelta(days=1)
            if mer_fim <= feito:
                continue
            for x in c.embarques(feito + timedelta(days=1), mer_fim, **filtro):
                if not e_porta(x):
                    continue
                slug = (x.get("company_link") or "").rsplit("/", 1)[-1]
                regs.append(registro(x, por_slug.get(slug) or x.get("company_name")))
            mercado[chave_busca] = mer_fim.isoformat()
    except (SemCredito, RuntimeError) as e:
        erro = str(e)
    t = monitor.importar_registros(regs, f"ImportYeti {hoje:%d/%m/%Y}")
    est = monitor.carregar_estado()
    est["coleta"] = {"dia": hoje.isoformat() if not erro else anterior.get("dia"),
                     "clientesAte": hoje.isoformat() if not erro else anterior.get("clientesAte"),
                     "mercado": mercado,
                     "cobertura": "clientes desde 01/10/2026; mercado: código 4418.29 desde 19/11/2026, código 4418.20 e portas de pinus pela descrição desde 01/10/2026",
                     "em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                     "gasto": round(c.gasto, 1), "saldo": c.saldo, "erro": erro}
    monitor.salvar_estado(est)
    print(f"ImportYeti: {t['novos']} embarques novos, {t['repetidos']} já vistos, {t['invalidos']} sem identificação"
          f" | gasto {c.gasto:.1f} créditos | saldo {c.saldo}" + (f" | PAROU: {erro}" if erro else ""))


if __name__ == "__main__":
    main()
