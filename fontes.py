"""Busca os dados no Banco Central e no Yahoo e guarda a última resposta boa.

Nenhuma função aqui devolve valor padrão: ou a fonte deu o número, ou sobe um erro.
"""

import json
import logging
import math
import os
import re
import time
import tomllib
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from itertools import accumulate
from pathlib import Path
from zoneinfo import ZoneInfo

import yfinance as yf
from bcb import PTAX, Expectativas, sgs
from peewee import OperationalError
from platformdirs import user_data_path
from yfinance.exceptions import YFPricesMissingError, YFTickerMissingError

BRASILIA = ZoneInfo("America/Sao_Paulo")
ESPERA = 8  # segundos por pedido; o prazo total de cada dado fica na tela
PROJETO = Path(__file__).resolve().parent
PASTA = Path(os.environ.get("MERCADO_DADOS") or user_data_path("Terminal-Mercado", appauthor=False) / "dados")

BC = "Banco Central"
YAHOO = "Yahoo Finance"

yf.config.debug.hide_exceptions = False  # erro do Yahoo tem de subir, não virar tabela vazia
logging.getLogger("yfinance").setLevel(logging.CRITICAL)


class SemDado(Exception):
    """A fonte respondeu, mas sem um número utilizável."""


@dataclass(frozen=True)
class Ativo:
    codigo: str  # código no Yahoo
    nome: str
    moeda: str
    unidade: str  # texto com {} no lugar do número

    @property
    def curto(self) -> str:
        return self.codigo.removesuffix(".SA")


INDICES = [
    Ativo("^BVSP", "Ibovespa", "BRL", "{} pontos"),
    Ativo("IFIX.SA", "IFIX", "BRL", "{} pontos"),
    Ativo("BZ=F", "Petróleo Brent", "USD", "US$ {}/barril"),
    Ativo("GC=F", "Ouro", "USD", "US$ {}/onça"),
    Ativo("BTC-USD", "Bitcoin", "USD", "US$ {}"),
]

CODIGO_B3 = r"[A-Z0-9]{4}[0-9]{1,2}"
CODIGO_EUA = r"[A-Z]{1,5}([.-][A-Z])?"
MEDIAS = (50, 200)  # pregões de cada média móvel
PREGOES = 252  # cerca de 1 ano, o maior período que a tela mostra
SECOES = {"acoes": "Ações", "fiis": "FIIs"}  # seção do arquivo e título na tela


@dataclass(frozen=True)
class Grupo:
    secao: str
    ativos: list[Ativo]

    @property
    def titulo(self) -> str:
        return SECOES[self.secao]


def da_b3(codigo: str, nome: str) -> Ativo:
    return Ativo(f"{codigo}.SA", nome, "BRL", "R$ {}")


def do_codigo(codigo: str) -> Ativo | None:
    """O ativo de um código digitado: com número no fim, é da B3; só com letras, dos Estados Unidos."""
    codigo = codigo.upper().removesuffix(".SA")
    if re.fullmatch(CODIGO_B3, codigo):
        return da_b3(codigo, "")
    if re.fullmatch(CODIGO_EUA, codigo):
        return Ativo(codigo.replace(".", "-"), "", "USD", "US$ {}")  # BRK.B é BRK-B no Yahoo
    return None


def arquivo_de_ativos() -> Path:
    """A lista da própria pessoa, se existir; senão, a de exemplo."""
    if escolhido := os.environ.get("MERCADO_ATIVOS"):
        return Path(escolhido)
    proprio = PROJETO / "meus_ativos.toml"
    return proprio if proprio.exists() else PROJETO / "ativos.toml"


def ler_grupos(arquivo: Path) -> list[Grupo]:
    """Ações e FIIs da lista. Arquivo com erro fecha o programa e diz o que corrigir."""
    try:
        tabela = tomllib.loads(arquivo.read_text(encoding="utf-8"))
    except (OSError, ValueError) as erro:
        raise SystemExit(f"Não foi possível ler {arquivo}: {erro}")
    grupos = []
    for secao in SECOES:
        ativos = []
        for codigo, nome in tabela.get(secao, {}).items():
            if not re.fullmatch(CODIGO_B3, codigo):
                raise SystemExit(f"Código inválido em {arquivo}: {codigo}. Use o código da B3, como PETR4 ou HGLG11.")
            ativos.append(da_b3(codigo, str(nome)))
        if ativos:
            grupos.append(Grupo(secao, ativos))
    if not grupos:
        raise SystemExit(f"{arquivo} não tem nenhum ativo em [acoes] ou [fiis].")
    return grupos


def acrescentar(codigo: str, nome: str, secao: str) -> Path:
    """Grava o ativo na lista da pessoa. A lista de exemplo, que vai para o Git, nunca muda."""
    exemplo = PROJETO / "ativos.toml"
    destino = arquivo_de_ativos()
    if destino.resolve() == exemplo.resolve():
        destino = PROJETO / "meus_ativos.toml"
    if destino.exists():
        linhas = destino.read_text(encoding="utf-8").splitlines()
    else:
        linhas = exemplo.read_text(encoding="utf-8").splitlines()
        while linhas and not linhas[0].startswith("["):
            del linhas[0]
        linhas[:0] = ["# Sua lista: código na B3 = nome (até 15 letras). Este arquivo fica fora do Git.", ""]
    if codigo in tomllib.loads("\n".join(linhas)).get(secao, {}):
        return destino

    nova = f"{codigo} = {json.dumps(nome, ensure_ascii=False)}"
    inicio = next((n for n, l in enumerate(linhas) if re.match(rf"\s*\[\s*{secao}\s*\]", l)), None)
    if inicio is None:
        linhas += ["", f"[{secao}]", nova]
    else:
        fim = next((n for n in range(inicio + 1, len(linhas)) if linhas[n].lstrip().startswith("[")), len(linhas))
        while not linhas[fim - 1].strip():
            fim -= 1
        linhas.insert(fim, nova)
    texto = "\n".join(linhas) + "\n"
    if tomllib.loads(texto)[secao].get(codigo) != nome:
        raise ValueError(f"não foi possível incluir {codigo} em {destino}")
    provisorio = destino.with_suffix(".tmp")
    provisorio.write_text(texto, encoding="utf-8")
    provisorio.replace(destino)
    return destino


GRUPOS = ler_grupos(arquivo_de_ativos())


def hoje() -> date:
    return datetime.now(BRASILIA).date()


def numero(valor) -> float:
    n = float(valor)
    if not math.isfinite(n):
        raise SemDado("número inválido")
    return n


# --- Banco Central ---------------------------------------------------------


def serie_sgs(codigo: int, dias: int) -> dict:
    """Último valor da série, sem passar de hoje (a meta da Selic vem com datas futuras)."""
    fim = hoje()
    tabela = sgs.get({"v": codigo}, start=fim - timedelta(days=dias), end=fim, timeout=ESPERA)
    valores = tabela["v"].dropna()
    if valores.empty:
        raise SemDado(f"série {codigo} vazia")
    return {"valor": numero(valores.iloc[-1]), "data": valores.index[-1].date().isoformat()}


def ptax() -> dict:
    fim = hoje()
    cotacoes = PTAX(timeout=ESPERA).get_endpoint("CotacaoDolarPeriodo")
    tabela = (
        cotacoes.query()
        .parameters(
            dataInicial=(fim - timedelta(days=15)).strftime("%m-%d-%Y"),
            dataFinalCotacao=fim.strftime("%m-%d-%Y"),
        )
        .collect(timeout=ESPERA)
    )
    if tabela.empty:
        raise SemDado("PTAX vazia")
    ultima = tabela.sort_values("dataHoraCotacao").iloc[-1]
    return {
        "valor": numero(ultima["cotacaoVenda"]),
        "data": ultima["dataHoraCotacao"].to_pydatetime().replace(microsecond=0).isoformat(),
    }


FOCUS = ["Selic", "IPCA", "Câmbio", "PIB Total"]


def focus() -> dict:
    """Mediana do mercado para o ano que vem, na pesquisa mais recente."""
    ano = hoje().year + 1
    anuais = Expectativas(timeout=ESPERA).get_endpoint("ExpectativasMercadoAnuais")
    tabela = (
        anuais.query()
        .filter(
            anuais.DataReferencia == str(ano),
            anuais.Data >= (hoje() - timedelta(days=30)).isoformat(),
            anuais.baseCalculo == 0,  # respostas dos últimos 30 dias, como no boletim
        )
        .orderby(anuais.Data.desc())
        .limit(200)
        .collect(timeout=ESPERA)
    )
    tabela = tabela[tabela["Indicador"].isin(FOCUS)].dropna(subset=["Mediana"])
    if tabela.empty:
        raise SemDado("Focus vazio")
    data = tabela["Data"].max()
    ultima = tabela[tabela["Data"] == data].set_index("Indicador")["Mediana"]
    return {
        "ano": ano,
        "medianas": {nome: numero(ultima[nome]) for nome in FOCUS if nome in ultima},
        "data": str(data)[:10],
    }


# --- Yahoo -----------------------------------------------------------------


def insistir(funcao, *args):
    for espera in (0.2, 0.5, 1):
        try:
            return funcao(*args)
        except OperationalError:  # o cache do yfinance trava quando muitas buscas gravam juntas
            time.sleep(espera)
    return funcao(*args)


def media_movel(valores: list[float], n: int) -> list[float | None]:
    """Média dos últimos n valores em cada posição; sem n valores ainda, None."""
    somas = [0, *accumulate(valores)]
    return [(somas[i] - somas[i - n]) / n if i >= n else None for i in range(1, len(somas))]


def cotacao(ativo: Ativo) -> dict:
    return insistir(_cotacao, ativo)


def _cotacao(ativo: Ativo) -> dict:
    papel = yf.Ticker(ativo.codigo)
    try:  # 2 anos: a média de 200 pregões precisa de história antes do período mostrado
        historico = papel.history(period="2y", auto_adjust=False, timeout=ESPERA)["Close"].dropna()
    except YFTickerMissingError as erro:
        raise SemDado(f"{ativo.codigo} não existe no Yahoo") from erro
    # O pedido de um dia traz o fechamento anterior oficial da cotação. O do histórico
    # pode ser de outro contrato (caso do petróleo) e daria uma variação errada.
    try:
        papel.history(period="1d", auto_adjust=False, timeout=ESPERA)
    except YFPricesMissingError:
        pass  # a tabela do dia pode vir vazia (petróleo e ouro), mas o resumo vem completo
    resumo = papel.history_metadata
    if resumo.get("currency") != ativo.moeda:
        raise SemDado(f"{ativo.codigo} veio em {resumo.get('currency')}")
    preco = numero(resumo["regularMarketPrice"])
    momento = resumo["regularMarketTime"]
    anterior = resumo.get("chartPreviousClose")
    if anterior is None and ativo.codigo.endswith(".SA"):
        # Papel da B3 sem negócios no dia vem sem esse campo: vale o último fechamento antes da cotação.
        antes = historico[[d.date() < momento.date() for d in historico.index]]
        anterior = None if antes.empty else antes.iloc[-1]
    if anterior is None or historico.empty:
        raise SemDado(f"{ativo.codigo} sem histórico")
    anterior = numero(anterior)
    if preco <= 0 or anterior <= 0:
        raise SemDado(f"{ativo.codigo} sem preço")
    maxima, minima = resumo.get("regularMarketDayHigh"), resumo.get("regularMarketDayLow")
    dias = [d.date().isoformat() for d in historico.index]
    fechamentos = [numero(v) for v in historico]
    if dias[-1] == momento.date().isoformat():
        fechamentos[-1] = preco
    return {
        "nome": resumo.get("longName") or "",
        "valor": preco,
        "anterior": anterior,
        "variacao": (preco / anterior - 1) * 100,
        "maxima": numero(maxima) if maxima else None,
        "minima": numero(minima) if minima else None,
        "data": momento.tz_convert(BRASILIA).isoformat(),
        "dias": dias[-PREGOES:],
        "fechamentos": fechamentos[-PREGOES:],
        "medias": {str(n): media_movel(fechamentos, n)[-PREGOES:] for n in MEDIAS},
    }


@dataclass(frozen=True)
class Achado:
    codigo: str  # código na B3, sem .SA
    pregao: str  # nome de pregão, até 12 letras
    secao: str
    preco: float | None


def procurar(texto: str) -> list[Achado]:
    """Papéis da B3 com esse nome ou código, sem os do mercado fracionário."""
    tabela = insistir(lambda: yf.Lookup(texto, timeout=ESPERA, raise_errors=True).get_stock(count=100))
    achados = []
    for simbolo, linha in tabela.iterrows():
        if not re.fullmatch(CODIGO_B3 + r"\.SA", simbolo):
            continue
        nome, preco = linha.get("shortName"), linha.get("regularMarketPrice")
        pregao = nome[:12].strip() if isinstance(nome, str) else ""
        secao = "fiis" if pregao.startswith(("FII ", "FIAGRO ")) else "acoes"
        valido = isinstance(preco, (int, float)) and math.isfinite(preco)
        achados.append(Achado(simbolo.removesuffix(".SA"), pregao, secao, float(preco) if valido else None))
    return achados


def nome_curto(achado: Achado, longo: str) -> str:
    """Nome de até 15 letras para a tela, a partir do nome oficial."""
    longo = re.sub(r"^FII ", "", longo)
    longo = re.split(r" S\.?A\b| - | fundo\b| fii\b| fiagro\b| imobili", longo, flags=re.IGNORECASE)[0].strip()
    pregao = re.sub(r"^(FII|FIAGRO) ", "", achado.pregao).title()
    if len(longo) > 15 and achado.secao == "fiis":
        inteiras = longo[:16].rsplit(" ", 1)[0]  # sem partir palavra, se sobrar o bastante
        longo = inteiras if len(inteiras) >= 8 else longo[:15]
    return longo if 0 < len(longo) <= 15 else pregao or achado.codigo


def nome_para_a_tela(achado: Achado) -> str:
    papel = yf.Ticker(f"{achado.codigo}.SA")
    try:
        insistir(lambda: papel.history(period="1d", timeout=ESPERA))
        longo = papel.history_metadata.get("longName") or ""
    except Exception:  # sem o nome oficial, serve o de pregão
        longo = ""
    return nome_curto(achado, longo)


# --- Lista do que a tela usa -----------------------------------------------


@dataclass(frozen=True)
class Item:
    chave: str
    nome: str
    fonte: str
    buscar: object


def item_yahoo(ativo: Ativo, nome: str) -> Item:
    return Item(ativo.codigo, nome, YAHOO, lambda: cotacao(ativo))


ITENS = [
    Item("selic_meta", "Selic meta", BC, lambda: serie_sgs(432, 15)),
    Item("selic_efetiva", "Selic efetiva", BC, lambda: serie_sgs(1178, 20)),
    Item("cdi", "CDI", BC, lambda: serie_sgs(4389, 20)),
    Item("ipca_mes", "IPCA do mês", BC, lambda: serie_sgs(433, 150)),
    Item("ipca_12m", "IPCA 12 meses", BC, lambda: serie_sgs(13522, 150)),
    Item("ptax", "PTAX", BC, ptax),
    Item("focus", "Focus", BC, focus),
] + [
    item_yahoo(a, a.nome) for a in INDICES
] + [
    item_yahoo(a, a.curto) for g in GRUPOS for a in g.ativos
]


# --- Última resposta boa, no disco -----------------------------------------


def _arquivo(chave: str) -> Path:
    return PASTA / f"{chave}.json"


def guardar(chave: str, dado: dict) -> None:
    PASTA.mkdir(parents=True, exist_ok=True)
    destino = _arquivo(chave)
    provisorio = destino.with_suffix(".tmp")
    provisorio.write_text(json.dumps(dado, ensure_ascii=False), encoding="utf-8")
    provisorio.replace(destino)


def ler_guardado(chave: str) -> dict | None:
    try:
        dado = json.loads(_arquivo(chave).read_text(encoding="utf-8"))
        datetime.fromisoformat(dado["data"])
        return dado
    except (OSError, ValueError, KeyError, TypeError):
        return None
