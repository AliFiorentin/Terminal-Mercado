"""Testes sem internet. Os números daqui são inventados e só existem nos testes."""

import asyncio
import os
import shutil
import time
import tomllib
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest
from yfinance.exceptions import YFPricesMissingError

# Os testes usam sempre a lista de exemplo, mesmo que exista um meus_ativos.toml.
EXEMPLO = Path(__file__).with_name("ativos.toml")
os.environ["MERCADO_ATIVOS"] = str(EXEMPLO)

import desenho
import fontes
import tela
from fontes import BC, ITENS, YAHOO

DIAS = [(date(2026, 1, 1) + timedelta(days=n)).isoformat() for n in range(125)]


def exemplo(item):
    if item.fonte == YAHOO:
        serie = [167000.0 + n if item.chave == "^BVSP" else 1234.5 + n for n in range(125)]
        return {"valor": serie[-1], "anterior": serie[-1] * 1.12, "variacao": -10.71,
                "data": "2026-12-29T10:44:00-03:00", "dias": DIAS, "fechamentos": serie}
    if item.chave == "focus":
        return {"ano": 2027, "data": "2026-12-24",
                "medianas": {"Selic": 12.75, "IPCA": 5.38, "Câmbio": 5.55, "PIB Total": -0.6}}
    return {"valor": 13.75, "data": "2026-12-28T13:04:12" if item.chave == "ptax" else "2026-11-01"}


@pytest.fixture(autouse=True)
def pasta(tmp_path, monkeypatch):
    """Nenhum teste lê ou grava nos arquivos de verdade."""
    monkeypatch.setattr(fontes, "PASTA", tmp_path)
    monkeypatch.setattr(fontes, "PROJETO", tmp_path)
    monkeypatch.setenv("MERCADO_ATIVOS", str(tmp_path / "ativos.toml"))
    monkeypatch.setattr(tela, "ESPERA_DIGITAR", 0)
    shutil.copy(EXEMPLO, tmp_path)
    return tmp_path


def preparar(monkeypatch, falham=(), guardado=False):
    itens = []
    for i in ITENS:
        def buscar(i=i):
            if i.fonte in falham:
                raise ConnectionError
            return exemplo(i)
        itens.append(fontes.Item(i.chave, i.nome, i.fonte, buscar))
        if guardado:
            fontes.guardar(i.chave, exemplo(i))
    monkeypatch.setattr(tela, "ITENS", itens)


def abrir(tamanho=(80, 24), roteiro=None):
    async def rodar():
        app = tela.Terminal()
        async with app.run_test(size=tamanho) as piloto:
            for _ in range(100):
                await piloto.pause(0.02)
                if all(l.estado != "buscando" for l in app.leituras.values()):
                    break
            if roteiro:
                await roteiro(app, piloto)
            await piloto.pause()
            for painel in [*app.query(tela.Painel), app.query_one(tela.Situacao)]:
                linhas = painel.render().split("\n")
                assert len(linhas) <= painel.content_size.height, type(painel).__name__
                assert all(l.cell_len <= painel.content_size.width for l in linhas), type(painel).__name__
            texto = "\n".join("".join(p.text for p in f) for f in app.screen._compositor.render_strips())
            assert "…" not in texto  # nada cortado, nem nos títulos
            return texto
    return asyncio.run(rodar())


@pytest.mark.parametrize("tamanho", [(80, 24), (100, 30), (120, 36), (200, 50)])
@pytest.mark.parametrize("falham", [(), (BC,), (YAHOO,), (BC, YAHOO)])
@pytest.mark.parametrize("guardado", [True, False])
def test_nada_cortado_e_aviso_certo(monkeypatch, tamanho, falham, guardado):
    preparar(monkeypatch, falham, guardado)
    texto = abrir(tamanho)
    assert "PIB no ano" in texto
    assert ("não respondeu" in texto) == bool(falham)
    assert ("antigo" in texto) == bool(falham and guardado)
    assert ("sem dado" in texto.lower()) == bool(falham and not guardado)
    assert ("13,75%" in texto) == (BC not in falham or guardado)
    assert ("1.358,50" in texto) == (YAHOO not in falham or guardado)


def test_setas_trocam_a_acao_e_o_grafico(monkeypatch):
    preparar(monkeypatch)

    async def descer(app, piloto):
        await piloto.press("down")

    async def subir(app, piloto):
        await piloto.press("up")

    assert "PETR4 · Petrobras" in abrir()
    assert "VALE3 · Vale" in abrir(roteiro=descer)
    assert "RENT3 · Localiza" in abrir(roteiro=subir)


def test_tab_troca_para_fiis_e_volta(monkeypatch):
    preparar(monkeypatch)

    async def fiis(app, piloto):
        await piloto.press("tab", "down")

    async def volta(app, piloto):
        await piloto.press("down", "tab", "down", "tab")

    acoes = abrir()
    assert "Ibovespa" in acoes and "IFIX" not in acoes and "HGLG11" not in acoes
    tela_fiis = abrir(roteiro=fiis)
    assert "KNRI11 · Kinea Renda" in tela_fiis and "IFIX" in tela_fiis
    assert "FIIs 2 de 10" in tela_fiis and "Petrobras" not in tela_fiis
    assert "VALE3 · Vale" in abrir(roteiro=volta)  # cada grupo lembra o ativo escolhido


def test_lista_maior_que_a_tela_acompanha_a_escolha(monkeypatch):
    preparar(monkeypatch)

    async def ultimo(app, piloto):
        await piloto.press("up")

    assert "Petrobras" in abrir() and "Suzano" not in abrir()
    assert "Suzano" in abrir(roteiro=ultimo)
    assert "Petrobras" in abrir((120, 36), ultimo)  # na janela alta cabem todos


def test_fonte_lenta_nao_trava_a_tela(monkeypatch):
    preparar(monkeypatch, guardado=True)
    monkeypatch.setattr(tela, "PRAZO", 0.5)
    lentos = [fontes.Item(i.chave, i.nome, i.fonte, (lambda: time.sleep(5)) if i.fonte == BC else i.buscar)
              for i in tela.ITENS]
    monkeypatch.setattr(tela, "ITENS", lentos)
    inicio = time.time()
    texto = abrir()
    assert "Banco Central não respondeu" in texto
    assert time.time() - inicio < 4


def test_so_uma_acao_falha(monkeypatch):
    preparar(monkeypatch)
    vale = next(n for n, i in enumerate(tela.ITENS) if i.nome == "VALE3")
    def quebra():
        raise ConnectionError
    tela.ITENS[vale] = fontes.Item("VALE3.SA", "VALE3", YAHOO, quebra)
    assert "Yahoo Finance (VALE3) não respondeu" in abrir((120, 36))


def test_guardado_estragado_vira_sem_dado(pasta):
    (pasta / "ptax.json").write_text("{quebrado")
    assert fontes.ler_guardado("ptax") is None
    (pasta / "ptax.json").write_text("[]")
    assert fontes.ler_guardado("ptax") is None


def test_lista_propria(tmp_path, monkeypatch):
    lista = tmp_path / "lista.toml"
    lista.write_text('[fiis]\nMXRF11 = "Maxi Renda"\n', encoding="utf-8")
    [grupo] = fontes.ler_grupos(lista)
    assert (grupo.titulo, grupo.indice.nome) == ("FIIs", "IFIX")
    assert [(a.codigo, a.curto) for a in grupo.ativos] == [("MXRF11.SA", "MXRF11")]

    monkeypatch.delenv("MERCADO_ATIVOS")
    assert fontes.arquivo_de_ativos().name == "ativos.toml"
    (tmp_path / "meus_ativos.toml").touch()
    assert fontes.arquivo_de_ativos().name == "meus_ativos.toml"


@pytest.mark.parametrize("texto", ["", "[acoes]\n", "[acoes]\npetr4 = 'x'\n", "[acoes\n"])
def test_lista_com_erro_explica_e_fecha(tmp_path, texto):
    lista = tmp_path / "lista.toml"
    lista.write_text(texto, encoding="utf-8")
    with pytest.raises(SystemExit, match="lista.toml"):
        fontes.ler_grupos(lista)


def test_cache_travado_tenta_de_novo(monkeypatch):
    respostas = [fontes.OperationalError("database is locked"), {"valor": 1.0}]

    def buscar(ativo):
        r = respostas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(fontes, "_cotacao", buscar)
    assert fontes.cotacao(fontes.IBOVESPA) == {"valor": 1.0}


def test_tabela_do_dia_vazia_ainda_da_a_cotacao(monkeypatch):
    class Papel:
        def __init__(self, codigo):
            self.history_metadata = {}

        def history(self, period, **_):
            if period == "1d":
                self.history_metadata = {"currency": "USD", "regularMarketPrice": 90.0, "chartPreviousClose": 80.0,
                                         "regularMarketTime": pd.Timestamp("2026-12-31 10:04", tz="America/New_York")}
                raise YFPricesMissingError("BZ=F", "")
            return pd.DataFrame({"Close": [70.0, 71.0]}, index=pd.to_datetime(["2026-12-30", "2026-12-31"]))

    monkeypatch.setattr(fontes.yf, "Ticker", Papel)
    d = fontes.cotacao(fontes.MERCADOS[0])
    assert (d["valor"], d["anterior"], d["variacao"]) == (90.0, 80.0, 12.5)
    assert d["fechamentos"] == [70.0, 90.0]


def test_numero_invalido_e_recusado():
    with pytest.raises(fontes.SemDado):
        fontes.numero(float("nan"))


def test_formatos():
    assert desenho.br(167738.734) == "167.738,73"
    assert desenho.variacao(-8.54) == "▼ -8,54%"
    assert desenho.variacao(-0.001) == "= 0,00%"
    assert desenho.mes("2026-11-01") == "nov/2026"
    assert desenho.quando("2026-12-29T10:44:11-03:00") == "29/12/2026 10:44"


# --- Pesquisa ----------------------------------------------------------------

TAESA = fontes.Achado("TAEE11", "TAESA", "acoes", 39.11)
VALORA = fontes.Achado("VGIR11", "FII VALREIII", "fiis", 8.1)
PETRO = fontes.Achado("PETR4", "PETROBRAS", "acoes", 41.8)


async def ate(piloto, condicao):
    for _ in range(100):
        await piloto.pause(0.02)
        if condicao():
            return
    raise AssertionError("não aconteceu a tempo")


def pesquisar(monkeypatch, achados, *teclas, grupos=None):
    """Abre a pesquisa, digita, aperta as teclas e devolve o aplicativo já fechado."""
    preparar(monkeypatch)
    if grupos:
        monkeypatch.setattr(tela, "GRUPOS", grupos)
    monkeypatch.setattr(fontes, "procurar", achados if callable(achados) else lambda texto: achados)
    monkeypatch.setattr(fontes, "nome_para_a_tela", lambda a: fontes.nome_curto(a, ""))
    monkeypatch.setattr(fontes, "cotacao", lambda a: exemplo(fontes.item_yahoo(a, a.curto)))
    visto = {}

    async def roteiro(app, piloto):
        await piloto.press("slash", "q", "r")  # letras vão para a barra, não para os atalhos
        await ate(piloto, lambda: "Pesquisando" not in str(app.screen.query_one("#aviso").render()))
        assert app.screen.query_one(tela.Input).value == "qr"
        app.redesenhar()  # uma cotação que chega com a pesquisa aberta não derruba a tela
        visto["aviso"] = str(app.screen.query_one("#aviso").render())
        visto["opcoes"] = app.screen.query_one(tela.OptionList).option_count
        await piloto.press(*teclas)
        await ate(piloto, lambda: len(app.screen_stack) == 1 and not any(
            w.group == "adicionar" and not w.is_finished for w in app.workers))
        await ate(piloto, lambda: all(l.estado == "ok" for l in app.leituras.values()))
        visto.update(ativo=app.ativo.curto, nome=app.ativo.nome, grupo=app.grupo.titulo,
                     titulos=[g.titulo for g in app.grupos])

    visto["texto"] = abrir((120, 36), roteiro)
    return visto


def test_pesquisa_adiciona_mostra_e_salva(monkeypatch, pasta):
    antes = (pasta / "ativos.toml").read_text(encoding="utf-8")
    v = pesquisar(monkeypatch, [TAESA, VALORA], "down", "enter")
    assert (v["opcoes"], v["ativo"], v["grupo"]) == (2, "VGIR11", "FIIs")
    assert "FIIs 11 de 11" in v["texto"] and "VGIR11" in v["texto"]
    salvo = tomllib.loads((pasta / "meus_ativos.toml").read_text(encoding="utf-8"))
    assert list(salvo["fiis"])[-1] == "VGIR11" and len(salvo["acoes"]) == 10
    assert (pasta / "ativos.toml").read_text(encoding="utf-8") == antes  # a lista do Git não muda


def test_pesquisa_de_quem_ja_esta_na_lista_so_seleciona(monkeypatch, pasta):
    v = pesquisar(monkeypatch, [PETRO], "enter")
    assert v["ativo"] == "PETR4"
    assert not (pasta / "meus_ativos.toml").exists()


def test_pesquisa_cria_o_grupo_que_faltava(monkeypatch):
    so_fiis = [g for g in tela.GRUPOS if g.secao == "fiis"]
    v = pesquisar(monkeypatch, [TAESA], "enter", grupos=so_fiis)
    assert v["titulos"] == ["Ações", "FIIs"]
    assert (v["ativo"], v["nome"], v["grupo"]) == ("TAEE11", "Taesa", "Ações")


def test_pesquisa_vazia_ou_com_falha_avisa(monkeypatch, pasta):
    assert "Nada encontrado" in pesquisar(monkeypatch, [], "enter", "escape")["aviso"]

    def falha(texto):
        raise ConnectionError

    assert "não respondeu" in pesquisar(monkeypatch, falha, "escape")["aviso"]
    assert not (pasta / "meus_ativos.toml").exists()


def test_procurar_so_traz_papeis_da_b3(monkeypatch):
    class Lista:
        def __init__(self, texto, **_):
            pass

        def get_stock(self, count):
            return pd.DataFrame({
                "shortName": ["TAESA       UNT     N2", "TAESA       UNT     N2", "FII HGLG PAXCI", "XP Inc.", None],
                "regularMarketPrice": [39.11, 39.0, 148.99, 17.0, float("nan")],
            }, index=["TAEE11.SA", "TAEE11F.SA", "HGLG11.SA", "XP", "ABCD3.SA"])

    monkeypatch.setattr(fontes.yf, "Lookup", Lista)
    assert fontes.procurar("x") == [
        TAESA,
        fontes.Achado("HGLG11", "FII HGLG PAX", "fiis", 148.99),
        fontes.Achado("ABCD3", "", "acoes", None),
    ]


@pytest.mark.parametrize("pregao, secao, longo, curto", [
    ("PETROBRAS", "acoes", "Petróleo Brasileiro S.A. - Petrobras", "Petrobras"),
    ("BRASIL", "acoes", "Banco do Brasil S.A.", "Banco do Brasil"),
    ("B3", "acoes", "B3 S.A. - Brasil, Bolsa, Balcão", "B3"),
    ("FII VALREIII", "fiis", "Valora Re III Fundo De Investimento Imobiliario", "Valora Re III"),
    ("FII VINCI SC", "fiis", "Vinci Shopping Centers Fundo Investimento Imobiliario - Fii", "Vinci Shopping"),
    ("FII KINEA HF", "fiis", "Kinea Hedge Fund Fundo De Investimento Imobiliario", "Kinea Hedge"),
    ("FII KINEA RI", "fiis", "Kinea Rendimentos Imobiliários Fundo de Investimento", "Kinea Rendiment"),
    ("FII KINEA RI", "fiis", "", "Kinea Ri"),
    ("", "acoes", "", "ABCD3"),
])
def test_nome_curto(pregao, secao, longo, curto):
    assert fontes.nome_curto(fontes.Achado("ABCD3", pregao, secao, None), longo) == curto


def test_acrescentar_preserva_o_arquivo_da_pessoa(pasta, monkeypatch):
    lista = pasta / "minha.toml"
    lista.write_text('# minha lista\n[acoes]  # comentário\nPETR4 = "Petrobras"\n\n# fim\n', encoding="utf-8")
    monkeypatch.setenv("MERCADO_ATIVOS", str(lista))
    for _ in range(2):  # repetir não duplica
        fontes.acrescentar("TAEE11", 'Taesa "T"', "acoes")
        fontes.acrescentar("VGIR11", "Valora", "fiis")
    assert lista.read_text(encoding="utf-8") == (
        '# minha lista\n[acoes]  # comentário\nPETR4 = "Petrobras"\n\n# fim\nTAEE11 = "Taesa \\"T\\""\n'
        '\n[fiis]\nVGIR11 = "Valora"\n')
