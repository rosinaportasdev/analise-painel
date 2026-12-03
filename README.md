# analise-painel

Acompanhamento do mercado de portas de pinus (NCM 4418.29.00) para a Rosina Portas.

A página publicada pede senha.

## O que o painel mostra

- Dólar e euro (PTAX do Banco Central).
- Exportações brasileiras de portas por mês, destino e porto (Comex Stat).
- Compras de portas dos EUA por país, construção de casas nos EUA e preço por unidade (Census).
- Tarifas: quadro conferido à mão nos atos oficiais, tarifa normal conferida todo dia no USITC e
  aviso de atos novos no Federal Register.
- Clientes e concorrentes: embarques de portas de madeira registrados pela alfândega americana
  (ImportYeti). Nomes e histórico ficam só no conteúdo cifrado.

## Como atualiza

O GitHub Actions (`.github/workflows/atualizar.yml`) roda de hora em hora, das 8h às 18h, em dias
úteis. A primeira rodada do dia faz tudo; as outras só conferem e param. Depois das 14h roda de novo
para pegar o dólar de fechamento do dia. Se algo falhar, tenta de novo na hora seguinte.

1. `atualizar_dados.py` busca os números oficiais. Se a API do Comex Stat cair, lê o arquivo
   público do MDIC (`comex_arquivo.py`).
2. `auditar.py` refaz cada número por outra consulta. Só segue com 0 divergência; senão fica a
   versão anterior.
3. `importyeti.py` busca os embarques novos uma vez por dia e grava em `historico.enc`.
4. `monitor.py avaliar` gera os alertas de clientes.
5. `construir_trava.py` monta a página cifrada e o GitHub Pages publica.

`deve_rodar.py` decide se a rodada precisa trabalhar e marca o dia em `publicado.json`.

## Embarques

- Mercado: código 4418.29, código antigo 4418.20 e portas de pinus pela descrição. Cada dia do
  mercado é buscado com 7 dias de atraso, quando a alfândega já registrou quase tudo.
- Só portas de madeira contam. Portas de plástico, aço e fibra, peças e vidros ficam de fora.
  Agentes de carga não entram nas listas.
- Participação é contada por número de embarques, nunca por quantidade de portas.

## Créditos da ImportYeti

A API cobra créditos pré-pagos: 10 embarques = 1 crédito. A rotina gasta no máximo 40 créditos por
dia e para se o saldo cair abaixo de 5. O saldo aparece no painel, com aviso abaixo de 60.

## Segredos (Settings > Secrets and variables > Actions)

- `PAINEL_SENHA`: senha da página. Também cifra `historico.enc` e `index.html.enc`.
- `CENSUS_KEY`: chave da API do Census.
- `IMPORTYETI_KEY`: chave da API da ImportYeti.

Trocar a senha exige recifrar `index.html.enc` e `historico.enc` com a senha nova.

## Rodar à mão

Disparar a rotina: aba Actions > Atualizar > Run workflow.

No computador, com `PAINEL_SENHA` e `IMPORTYETI_KEY` definidos:

```
python projetos/portal-diretoria/painel/atualizar_dados.py
python projetos/portal-diretoria/painel/auditar.py
python projetos/portal-diretoria/painel/importyeti.py --forcar
python projetos/portal-diretoria/painel/monitor.py avaliar
```
