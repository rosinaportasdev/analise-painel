import json
import os
import sys
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

MARCA = Path(__file__).resolve().parent / "publicado.json"
HORA_PTAX = 14


def ptax_de_hoje_saiu(hoje):
    url = ("https://olinda.bcb.gov.br/olinda/servico/PTAX/versao/v1/odata/"
           "CotacaoMoedaDia(moeda=@moeda,dataCotacao=@dataCotacao)"
           f"?@moeda='USD'&@dataCotacao='{hoje:%m-%d-%Y}'&$format=json")
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            vals = json.loads(r.read().decode())["value"]
        return any(v["tipoBoletim"].startswith("Fechamento") for v in vals)
    except Exception:
        return True


def decidir():
    if os.environ.get("EVENTO") == "workflow_dispatch":
        return True, "disparo manual"
    agora = datetime.now(ZoneInfo("America/Sao_Paulo"))
    hoje = agora.date()
    marca = json.loads(MARCA.read_text(encoding="utf-8")) if MARCA.exists() else {}
    if marca.get("data") != hoje.isoformat():
        return True, "ainda não publicou hoje"
    if marca.get("ptax") == hoje.isoformat():
        return False, "publicado hoje, já com o dólar do dia"
    if agora.hour < HORA_PTAX:
        return False, "publicado hoje; o dólar do dia sai à tarde"
    if ptax_de_hoje_saiu(hoje):
        return True, "saiu o dólar de fechamento de hoje"
    return False, "publicado hoje; sem dólar de fechamento hoje (feriado?)"


def marcar():
    dados = json.loads((MARCA.parent / "dados.json").read_text(encoding="utf-8"))
    usd = next(c for c in dados["cambio"] if c["moeda"] == "USD")
    agora = datetime.now(ZoneInfo("America/Sao_Paulo"))
    MARCA.write_text(json.dumps({"data": agora.date().isoformat(), "ptax": usd["data"],
                                 "em": agora.isoformat(timespec="minutes")}, ensure_ascii=False) + "\n",
                     encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "marcar":
        marcar()
        sys.exit(0)
    rodar, motivo = decidir()
    print(f"{'Roda' if rodar else 'Pula'}: {motivo}")
    saida = os.environ.get("GITHUB_OUTPUT")
    if saida:
        with open(saida, "a") as f:
            f.write(f"rodar={'true' if rodar else 'false'}\n")
