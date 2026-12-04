# analise-painel

Acompanhamento do mercado de portas de pinus para a Rosina Portas.

Códigos usados: NCM 4418.29.00 no Brasil e HTS 4418.29.80.60 nos EUA, a linha mais específica para
portas de pinus. A página publicada pede senha e pode ser instalada no celular como aplicativo.

## O que o painel mostra

- Dólar e euro (PTAX do Banco Central).
- Exportações brasileiras de portas por mês, destino e porto (Comex Stat, NCM 4418.29.00).
- Compras de portas dos EUA por país e preço por unidade (Census, HTS 4418.29.80.60) e construção
  de casas nos EUA (Census/HUD).
- Tarifas: quadro conferido à mão nos atos oficiais, tarifa normal da linha 4418.29.80 conferida
  no USITC e aviso de atos novos no Federal Register.
- Clientes e concorrentes: embarques de portas de madeira registrados pela alfândega americana
  (ImportYeti). Nomes e histórico ficam só no conteúdo cifrado.

## Como atualiza

O GitHub Actions (`.github/workflows/atualizar.yml`) roda de hora em hora, das 8h às 18h, em dias
úteis. A primeira rodada do dia faz tudo; as outras só conferem e param. Depois das 14h roda de novo
para pegar o dólar de fechamento do dia. Se algo falhar, tenta de novo na hora seguinte.

1. `atualizar_dados.py` busca os números oficiais. Se a API do Comex Stat cair, lê o arquivo
   público do MDIC (`comex_arquivo.py`).
2. `auditar.py` refaz cada número por outra consulta. Só segue com 0 divergência; senão fica a
   versão anterior. Se o USITC não responder, só a conferência da tarifa normal é pulada.
3. `importyeti.py` busca os embarques novos uma vez por dia e grava em `historico.enc`.
4. `monitor.py avaliar` gera os alertas de clientes.
5. `construir_trava.py` monta a página cifrada, junta os arquivos do aplicativo (`pwa/`) e o
   GitHub Pages publica.

`deve_rodar.py` decide se a rodada precisa trabalhar e marca o dia em `publicado.json`.

## Clientes

- A carteira é montada sozinha: uma vez por semana a rotina consulta quem recebeu embarques da
  Rosina nos últimos 12 meses. Quem aparece pela primeira vez entra no monitoramento e gera o
  alerta "Cliente novo da Rosina". Os clientes confirmados pela empresa continuam na lista mesmo
  sem embarque recente.
- Para cada cliente, a rotina busca todo dia os embarques de portas de madeira que ele recebe, de
  qualquer fornecedor, e revisa os últimos 10 dias.
- Alertas: fornecedor novo, concorrentes com mais embarques que a Rosina em 30 dias, cliente sem
  embarque da Rosina há 45/60 dias, queda de participação (90 dias contra 90 dias), cliente que
  voltou a comprar e concorrente que parou de embarcar.

## Mercado

- Código 4418.29, código antigo 4418.20 e portas de pinus pela descrição. Os conhecimentos de
  embarque trazem só 6 dígitos, então aqui não dá para separar a linha 4418.29.80.60.
- Cada dia do mercado é buscado com 7 dias de atraso, quando a alfândega já registrou quase tudo.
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
