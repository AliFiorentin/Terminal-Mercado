"""Terminal de mercado do Brasil. Só mostra dados: não recomenda nem envia ordens."""

import asyncio
import threading
from dataclasses import dataclass
from datetime import datetime

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Static

import fontes
from desenho import br, linha, mes, mini, quando, variacao
from fontes import BC, GRUPOS, ITENS, MERCADOS, YAHOO, Ativo, Grupo

PRAZO = 20  # segundos até declarar que a fonte não respondeu
INTERVALO = {YAHOO: 120, BC: 1800}
LARGURA_MINIMA, ALTURA_MINIMA = 80, 24
MAIOR_GRUPO = max(len(g.ativos) for g in GRUPOS)

AMBAR, VERDE, VERMELHO, AMARELO = "#ffa028", "#00d26a", "#ff5555", "#ffe000"
BRANCO, CINZA = "#f2f2f2", "#9a9a9a"


@dataclass
class Leitura:
    dado: dict | None  # última resposta boa, nova ou guardada
    estado: str = "buscando"  # buscando, ok ou falhou

    @property
    def antigo(self) -> bool:
        return self.dado is not None and self.estado != "ok"

    @property
    def vazio(self) -> str:
        return "buscando…" if self.estado == "buscando" else "sem dado"


def cor(valor: float) -> str:
    texto = br(abs(valor))
    return BRANCO if texto == "0,00" else VERDE if valor > 0 else VERMELHO


def cabe(largura: int, *opcoes: str) -> str:
    return next((o for o in opcoes if len(o) <= largura), opcoes[-1][:largura])


def pontas(esquerda: Text, direita: Text, largura: int) -> Text:
    espaco = max(largura - esquerda.cell_len - direita.cell_len, 1)
    return Text.assemble(esquerda, " " * espaco, direita)


class Painel(Static):
    """Base: lê as leituras do aplicativo e se redesenha quando elas mudam."""

    titulo = ""
    fonte = YAHOO

    def leituras(self) -> list[Leitura]:
        return []

    def rodape(self) -> str:
        """Fonte e data do dado, na borda de baixo."""
        lidas = [l for l in self.leituras() if l.dado]
        if not lidas:
            falhou = any(l.estado == "falhou" for l in self.leituras())
            return f"{self.fonte} · sem dado guardado" if falhou else f"Fonte: {self.fonte}"
        datas = sorted(l.dado["data"] for l in lidas)
        texto = quando(datas[-1])
        if datas[0][:10] != datas[-1][:10]:
            texto = f"{quando(datas[0][:10])} a {quando(datas[-1][:10])}"
        if all(l.antigo for l in lidas):
            return f"{self.fonte} · antigo · {texto}"
        return f"Fonte: {self.fonte} · {texto}"

    def atualizar(self) -> None:
        self.border_title = self.titulo
        self.border_subtitle = self.rodape()
        self.set_class(any(l.antigo or l.estado == "falhou" for l in self.leituras()), "antigo")
        self.refresh()

    def on_resize(self) -> None:
        self.atualizar()


class Faixa(Painel):
    titulo = "Índices e mercados"

    def ativos(self) -> list[Ativo]:
        return [self.app.grupo.indice, *MERCADOS]

    def leituras(self) -> list[Leitura]:
        return [self.app.leituras[a.codigo] for a in self.ativos()]

    def render(self) -> Text:
        coluna = self.content_size.width // len(self.ativos())
        filas = [Text(), Text(), Text()]
        for ativo, l in zip(self.ativos(), self.leituras()):
            marca = " antigo" if l.antigo else ""
            nome = Text(cabe(coluna - 1 - len(marca), ativo.nome, ativo.nome.split()[-1]), style=f"bold {AMBAR}")
            nome.append(marca, style=AMARELO)
            if l.dado:
                d = l.dado
                valor = Text(ativo.unidade.format(br(d["valor"])), style=f"bold {BRANCO}")
                data = quando(d["data"])
                var = variacao(d["variacao"])
                if len(f"{var} {data}") > coluna - 1:
                    var = var[2:]
                    data = f"{data[:5]}{data[10:]}"
                detalhe = Text.assemble((var, cor(d["variacao"])), " ", (data, CINZA))
            else:
                valor, detalhe = Text(l.vazio, style=AMARELO), Text()
            for fila, parte in zip(filas, (nome, valor, detalhe)):
                parte.truncate(coluna, pad=True)
                fila.append_text(parte)
        return Text("\n").join(filas)


class Lista(Painel):
    def leituras(self) -> list[Leitura]:
        return [self.app.leituras[a.codigo] for a in self.app.grupo.ativos]

    def colunas(self) -> tuple[bool, bool, int]:
        """Se mostra o código, se mostra a data e quantos pregões cabem no gráfico."""
        largura = self.content_size.width
        com_codigo = largura >= 58
        com_data = largura >= 78
        resto = largura - 36 - (7 if com_codigo else 0) - (18 if com_data else 0)
        return com_codigo, com_data, max(resto, 1)

    def atualizar(self) -> None:
        grupo = self.app.grupo
        grafico = f"gráfico: últimos {min(self.colunas()[2], 60)} pregões"
        self.titulo = cabe(
            self.content_size.width - 4,
            f"{grupo.titulo} {self.app.escolhida + 1} de {len(grupo.ativos)} · {grafico}",
            f"{grupo.titulo} · {grafico}",
        )
        super().atualizar()

    def render(self) -> Text:
        com_codigo, com_data, espaco = self.colunas()
        largura = self.content_size.width
        ativos, altura = self.app.grupo.ativos, self.content_size.height
        # Se a lista não cabe inteira, mostra o trecho em volta do ativo escolhido.
        inicio = max(0, min(self.app.escolhida - altura // 2, len(ativos) - altura))
        filas = []
        for n, (ativo, l) in list(enumerate(zip(ativos, self.leituras())))[inicio:inicio + altura]:
            fila = Text()
            if com_codigo:
                fila.append(f"{ativo.curto:<7}", style=AMBAR)
            fila.append(f"{ativo.nome[:15]:<15}", style=BRANCO)
            if l.dado:
                d = l.dado
                tom = cor(d["variacao"])
                data = quando(d["data"])
                fila.append(f"{ativo.unidade.format(br(d['valor'])):>10}", style=f"bold {BRANCO}")
                fila.append(f"{variacao(d['variacao'])[2:]:>9}", style=tom)
                fila.append("  ")
                if l.antigo and not com_data:
                    fila.append(cabe(espaco, data, f"{data[:5]}{data[10:]}"), style=AMARELO)
                else:
                    fila.append(mini(d["fechamentos"], min(espaco, 60)), style=tom)
                    if com_data:
                        fila.truncate(largura - 17, pad=True)
                        fila.append(f"{data:>17}", style=AMARELO if l.antigo else CINZA)
            else:
                fila.append(f"  {l.vazio}", style=AMARELO)
            fila.truncate(largura, pad=True)
            if n == self.app.escolhida:
                fila.stylize("on #3a2a08")
            filas.append(fila)
        return Text("\n").join(filas)


class Grafico(Painel):
    def leituras(self) -> list[Leitura]:
        return [self.app.leituras[self.app.ativo.codigo]]

    def atualizar(self) -> None:
        ativo = self.app.ativo
        nome = f"{ativo.curto} · {ativo.nome}"
        self.titulo = cabe(
            self.content_size.width - 4,
            f"{nome} · fechamentos diários em 6 meses, em R$",
            f"{nome} · 6 meses, em R$",
        )
        super().atualizar()

    def render(self) -> Text:
        [l] = self.leituras()
        largura, altura = self.content_size
        if not l.dado:
            return Text(l.vazio, style=AMARELO)
        d = l.dado
        serie = d["fechamentos"]
        resumo = Text.assemble(
            (f"R$ {br(d['valor'])}", f"bold {BRANCO}"), "  ", (variacao(d["variacao"]), cor(d["variacao"]))
        )
        if l.antigo:
            resumo.append("  antigo", style=AMARELO)
        extra = Text(f"anterior R$ {br(d['anterior'])}", style=CINZA)
        if resumo.cell_len + extra.cell_len < largura:
            resumo = pontas(resumo, extra, largura)

        menor, maior = min(serie), max(serie)
        eixo = max(len(br(maior)), len(br(menor))) + 1
        larg_g, alt_g = largura - eixo, altura - 2
        if larg_g < 10 or alt_g < 2:
            return resumo
        marcas = {0: maior, alt_g - 1: menor}
        if alt_g >= 5 and alt_g % 2:
            marcas[alt_g // 2] = (maior + menor) / 2
        filas = [resumo]
        for n, desenho in enumerate(linha(serie, larg_g, alt_g)):
            rotulo = br(marcas[n]) if n in marcas else ""
            filas.append(Text.assemble((f"{rotulo:>{eixo - 1}} ", CINZA), (desenho, AMBAR)))
        inicio, fim = quando(d["dias"][0]), quando(d["dias"][-1])
        meio = quando(d["dias"][(len(serie) - 1) // 2])
        datas = f"{inicio}{meio:^{larg_g - 20}}{fim}" if larg_g >= 34 else f"{inicio}{fim:>{larg_g - 10}}"
        filas.append(Text(" " * eixo + datas, style=CINZA))
        return Text("\n").join(filas)


class Brasil(Painel):
    titulo = "Brasil"
    fonte = BC

    def leituras(self) -> list[Leitura]:
        return [self.app.leituras[i.chave] for i in ITENS if i.fonte == BC]

    def rodape(self) -> str:
        # Cada linha deste painel traz a própria data.
        lidas = self.leituras()
        if any(l.estado == "falhou" for l in lidas):
            return "Banco Central: falhou"
        return "Fonte: Banco Central"

    def render(self) -> Text:
        largura, altura = self.content_size
        folga = altura >= 22  # sobra linha para separar os grupos
        filas: list[Text] = []

        def par(nome: str, valor: Text) -> None:
            filas.append(pontas(Text(nome, style=BRANCO), valor, largura))

        def data(l: Leitura, texto: str, curto: str) -> None:
            if l.antigo:
                filas.append(Text(cabe(largura, f" antigo · {texto}", f" antigo · {curto}"), style=AMARELO))
            elif l.dado:
                filas.append(Text(f" {texto}", style=CINZA))
            else:
                filas.append(Text(" não respondeu" if l.estado == "falhou" else "", style=AMARELO))

        def simples(chave: str, nome: str, valor, texto) -> None:
            l = self.app.leituras[chave]
            v = Text(valor(l.dado["valor"]), style=f"bold {BRANCO}") if l.dado else Text(l.vazio, style=AMARELO)
            par(nome, v)
            data(l, *((texto(l.dado["data"]), quando(l.dado["data"])) if l.dado else ("", "")))
            if folga:
                filas.append(Text())

        simples("selic_meta", "Selic meta", lambda v: f"{br(v)}% ao ano", lambda d: f"em vigor em {quando(d)}")
        simples("selic_efetiva", "Selic efetiva", lambda v: f"{br(v)}% ao ano", lambda d: f"do dia {quando(d)}")
        simples("ipca_mes", "IPCA do mês", lambda v: f"{br(v)}%", lambda d: f"de {mes(d)}")
        simples("ipca_12m", "IPCA em 12 meses", lambda v: f"{br(v)}%", lambda d: f"até {mes(d)}")
        simples("ptax", "Dólar PTAX venda", lambda v: f"R$ {br(v, 4)}", quando)

        l = self.app.leituras["focus"]
        ano = l.dado["ano"] if l.dado else fontes.hoje().year + 1
        filas.append(Text(f"Focus para {ano}", style=f"bold {AMBAR}"))
        dia = quando(l.dado["data"]) if l.dado else ""
        data(l, f"mediana, {dia}", dia)
        formatos = {
            "Selic": ("Selic", lambda v: f"{br(v)}% ao ano"),
            "IPCA": ("IPCA no ano", lambda v: f"{br(v)}%"),
            "Câmbio": ("Dólar", lambda v: f"R$ {br(v)}"),
            "PIB Total": ("PIB no ano", lambda v: f"{br(v)}%"),
        }
        for chave, (nome, formato) in formatos.items():
            v = l.dado["medianas"].get(chave) if l.dado else None
            texto = Text(l.vazio if not l.dado else "sem dado", style=AMARELO) if v is None else Text(formato(v), style=f"bold {BRANCO}")
            par(nome, texto)
        return Text("\n").join(filas)


class Situacao(Static):
    """Última linha: teclas e hora da consulta, ou o aviso de qual fonte falhou."""

    def render(self) -> Text:
        largura = self.content_size.width
        abas = "   tab ações/FIIs" if len(GRUPOS) > 1 else ""
        teclas = f"↑ ↓ trocar ativo{abas}   r atualizar   q sair"
        avisos = [self.aviso(f) for f in (YAHOO, BC)]
        avisos = [a for a in avisos if a]
        if not avisos:
            hora = self.app.ultima_consulta
            texto = f"Última consulta: {hora:%H:%M}" if hora else "Buscando dados…"
            return pontas(Text(teclas, style=CINZA), Text(texto, style=CINZA), largura)
        if len(avisos) == 1:
            curto, longo = avisos[0]
            texto = cabe(largura, f"{longo}   {teclas}", longo, curto)
        else:
            juntos = " ".join(a[1] for a in avisos)
            texto = cabe(largura, f"{juntos}   {teclas}", juntos, " ".join(a[0] for a in avisos),
                         "Yahoo e Banco Central com falhas. Veja as datas em cada painel.")
        return Text(texto, style=f"bold {AMARELO}")

    def aviso(self, fonte: str) -> tuple[str, str] | None:
        itens = [i for i in ITENS if i.fonte == fonte]
        falhas = [i for i in itens if self.app.leituras[i.chave].estado == "falhou"]
        if not falhas:
            return None
        hora = f"{self.app.falha_em[fonte]:%H:%M}"
        quais = "" if len(falhas) == len(itens) else f" ({', '.join(i.nome for i in falhas)})"
        datas = [self.app.leituras[i.chave].dado["data"] for i in falhas if self.app.leituras[i.chave].dado]
        if datas:
            fim = f"Último dado: {quando(max(datas))}."
            fim_curto = f"Dado de {quando(max(datas))[:10]}."
        else:
            fim = fim_curto = "Sem dado guardado."
        longo = f"{fonte}{quais} não respondeu às {hora}. {fim}"
        if quais:
            quais = f" ({len(falhas)} de {len(itens)})"
        sigla = "Yahoo" if fonte == YAHOO else "BC"
        return f"{sigla}{quais} não respondeu. {fim_curto}", longo


class Terminal(App):
    TITLE = "Terminal de mercado"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        Binding("up,left", "mover(-1)", "Anterior", priority=True),
        Binding("down,right", "mover(1)", "Próxima", priority=True),
        Binding("tab", "trocar_grupo", "Ações/FIIs", priority=True),
        Binding("r", "atualizar", "Atualizar"),
        Binding("q,escape", "quit", "Sair"),
    ]
    CSS = f"""
    Screen {{ background: #000000; color: {BRANCO}; overflow: hidden; }}
    Painel {{
        background: #000000; border: round #4a4a4a; height: 1fr; text-wrap: nowrap;
        border-title-color: {AMBAR}; border-title-style: bold;
        border-subtitle-color: {CINZA};
    }}
    Painel.antigo {{ border-subtitle-color: {AMARELO}; }}
    Faixa {{ height: 5; }}
    Lista {{ height: {min(MAIOR_GRUPO, 7) + 2}; }}
    .alta Lista {{ height: {min(MAIOR_GRUPO, 12) + 2}; }}
    Brasil {{ width: 30; }}
    .larga Brasil {{ width: 40; }}
    .larga Painel {{ padding: 0 1; }}
    Situacao {{ height: 1; }}
    #pequena {{ display: none; height: 1fr; content-align: center middle; }}
    .pequena #tudo {{ display: none; }}
    .pequena #pequena {{ display: block; }}
    """

    def __init__(self) -> None:
        super().__init__()
        self.aba = 0
        self.posicao = [0] * len(GRUPOS)  # ativo escolhido em cada grupo
        self.leituras = {i.chave: Leitura(fontes.ler_guardado(i.chave)) for i in ITENS}
        self.falha_em: dict[str, datetime] = {}
        self.ultima_consulta: datetime | None = None

    @property
    def grupo(self) -> Grupo:
        return GRUPOS[self.aba]

    @property
    def escolhida(self) -> int:
        return self.posicao[self.aba]

    @property
    def ativo(self) -> Ativo:
        return self.grupo.ativos[self.escolhida]

    def compose(self) -> ComposeResult:
        with Vertical(id="tudo"):
            yield Faixa()
            with Horizontal():
                with Vertical():
                    yield Lista()
                    yield Grafico()
                yield Brasil()
            yield Situacao()
        yield Static(f"Aumente a janela para pelo menos {LARGURA_MINIMA} x {ALTURA_MINIMA}.", id="pequena")

    def on_mount(self) -> None:
        self.redesenhar()
        for fonte, segundos in INTERVALO.items():
            self.consultar(fonte)
            self.set_interval(segundos, lambda f=fonte: self.consultar(f))

    def on_resize(self, evento) -> None:
        largura, altura = evento.size
        self.screen.set_class(largura < LARGURA_MINIMA or altura < ALTURA_MINIMA, "pequena")
        self.screen.set_class(largura >= 110, "larga")
        self.screen.set_class(altura >= 32, "alta")

    def redesenhar(self) -> None:
        for painel in self.query(Painel):
            painel.atualizar()
        self.query_one(Situacao).refresh()

    def action_mover(self, passo: int) -> None:
        self.posicao[self.aba] = (self.escolhida + passo) % len(self.grupo.ativos)
        self.redesenhar()

    def action_trocar_grupo(self) -> None:
        self.aba = (self.aba + 1) % len(GRUPOS)
        self.redesenhar()

    def action_atualizar(self) -> None:
        for fonte in INTERVALO:
            self.consultar(fonte)

    def consultar(self, fonte: str) -> None:
        for item in ITENS:
            if item.fonte == fonte:
                self.run_worker(self.buscar(item), group=item.chave, exclusive=True)

    async def buscar(self, item: fontes.Item) -> None:
        """Busca em uma linha de execução própria: fonte lenta não trava a tela nem a saída."""
        laco = asyncio.get_running_loop()
        resposta = laco.create_future()

        def entregar(dado, erro) -> None:
            if resposta.done():
                return
            if erro:
                resposta.set_exception(erro)
            else:
                resposta.set_result(dado)

        def trabalho() -> None:
            dado, erro = None, None
            try:
                dado = item.buscar()
            except Exception as e:  # qualquer falha da fonte vira aviso na tela
                erro = e
            try:
                laco.call_soon_threadsafe(entregar, dado, erro)
            except RuntimeError:
                pass  # o programa já foi fechado

        threading.Thread(target=trabalho, daemon=True).start()
        leitura = self.leituras[item.chave]
        try:
            leitura.dado = await asyncio.wait_for(resposta, PRAZO)
            leitura.estado = "ok"
        except Exception:
            leitura.estado = "falhou"
            self.falha_em[item.fonte] = datetime.now(fontes.BRASILIA)
        else:
            try:
                fontes.guardar(item.chave, leitura.dado)
            except OSError:
                self.notify("Não foi possível guardar os dados no disco.", severity="warning")
        self.ultima_consulta = datetime.now(fontes.BRASILIA)
        self.redesenhar()


if __name__ == "__main__":
    Terminal().run()
