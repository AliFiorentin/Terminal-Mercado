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
from pathlib import Path
from zoneinfo import ZoneInfo

import yfinance as yf
from bcb import PTAX, Expectativas, sgs
from peewee import OperationalError
from platformdirs import user_data_path
from yfinance.exceptions import YFPricesMissingError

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


@dataclass(frozen=True)
class Grupo:
    titulo: str
    indice: Ativo
    ativos: list[Ativo]


IBOVESPA = Ativo("^BVSP", "Ibovespa", "BRL", "{} pontos")
IFIX = Ativo("IFIX.SA", "IFIX", "BRL", "{} pontos")
MERCADOS = [
    Ativo("BZ=F", "Petróleo Brent", "USD", "US$ {}/barril"),
    Ativo("GC=F", "Ouro", "USD", "US$ {}/onça"),
    Ativo("BTC-USD", "Bitcoin", "USD", "US$ {}"),
]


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
    for secao, titulo, indice in (("acoes", "Ações", IBOVESPA), ("fiis", "FIIs", IFIX)):
        ativos = []
        for codigo, nome in tabela.get(secao, {}).items():
            if not re.fullmatch(r"[A-Z0-9]{4}[0-9]{1,2}", codigo):
                raise SystemExit(f"Código inválido em {arquivo}: {codigo}. Use o código da B3, como PETR4 ou HGLG11.")
            ativos.append(Ativo(f"{codigo}.SA", str(nome), "BRL", "R$ {}"))
        if ativos:
            grupos.append(Grupo(titulo, indice, ativos))
    if not grupos:
        raise SystemExit(f"{arquivo} não tem nenhum ativo em [acoes] ou [fiis].")
    return grupos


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


def cotacao(ativo: Ativo) -> dict:
    for espera in (0.2, 0.5, 1):
        try:
            return _cotacao(ativo)
        except OperationalError:  # o cache do yfinance trava quando muitas buscas gravam juntas
            time.sleep(espera)
    return _cotacao(ativo)


def _cotacao(ativo: Ativo) -> dict:
    papel = yf.Ticker(ativo.codigo)
    historico = papel.history(period="6mo", auto_adjust=False, timeout=ESPERA)["Close"].dropna()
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
    anterior = numero(resumo["chartPreviousClose"])
    if preco <= 0 or anterior <= 0 or historico.empty:
        raise SemDado(f"{ativo.codigo} sem preço")
    momento = resumo["regularMarketTime"]
    dias = [d.date().isoformat() for d in historico.index]
    fechamentos = [numero(v) for v in historico]
    if dias[-1] == momento.date().isoformat():
        fechamentos[-1] = preco
    return {
        "valor": preco,
        "anterior": anterior,
        "variacao": (preco / anterior - 1) * 100,
        "data": momento.tz_convert(BRASILIA).isoformat(),
        "dias": dias,
        "fechamentos": fechamentos,
    }


# --- Lista do que a tela usa -----------------------------------------------


@dataclass(frozen=True)
class Item:
    chave: str
    nome: str
    fonte: str
    buscar: object


ITENS = [
    Item("selic_meta", "Selic meta", BC, lambda: serie_sgs(432, 15)),
    Item("selic_efetiva", "Selic efetiva", BC, lambda: serie_sgs(1178, 20)),
    Item("ipca_mes", "IPCA do mês", BC, lambda: serie_sgs(433, 150)),
    Item("ipca_12m", "IPCA 12 meses", BC, lambda: serie_sgs(13522, 150)),
    Item("ptax", "PTAX", BC, ptax),
    Item("focus", "Focus", BC, focus),
] + [
    Item(a.codigo, a.nome, YAHOO, lambda a=a: cotacao(a)) for a in [g.indice for g in GRUPOS] + MERCADOS
] + [
    Item(a.codigo, a.curto, YAHOO, lambda a=a: cotacao(a)) for g in GRUPOS for a in g.ativos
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
