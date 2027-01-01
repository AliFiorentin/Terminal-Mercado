"""Terminal de mercado do Brasil. Só mostra dados: não recomenda nem envia ordens."""

import asyncio
import threading
from contextlib import nullcontext
from dataclasses import dataclass, replace
from datetime import datetime

from rich.text import Text
from textual import events, on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, OptionList, Static
from textual.widgets.option_list import Option

import alertas
import fontes
from alertas import ATINGIDO, VENCIDO, Alerta
from desenho import br, linhas, mes, mini, quando, variacao
from fontes import BC, GRUPOS, INDICES, ITENS, SECOES, YAHOO, Achado, Ativo, Grupo

PRAZO = 20  # segundos até declarar que a fonte não respondeu
JUNTOS = 10  # pedidos ao Yahoo ao mesmo tempo; com muitos de uma vez, ele recusa alguns
INTERVALO = {YAHOO: 120, BC: 1800}
LARGURA_MINIMA, ALTURA_MINIMA = 80, 24
ESPERA_DIGITAR = 0.4  # segundos sem digitar até pesquisar

AMBAR, VERDE, VERMELHO, AMARELO = "#ffa028", "#00d26a", "#ff5555", "#ffe000"
BRANCO, CINZA = "#f2f2f2", "#9a9a9a"
CORES_MEDIAS = {"50": "#4f9cff", "200": "#e05fb0"}
SEIS_MESES = 126  # pregões


@dataclass
class Leitura:
    dado: dict | None  # última resposta boa, nova ou guardada
    estado: str = "buscando"  # buscando, ok ou falhou
    erro: Exception | None = None  # por que falhou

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


async def em_linha_propria(funcao):
    """Roda em uma linha de execução própria: fonte lenta não trava a tela nem a saída."""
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
            dado = funcao()
        except Exception as e:  # qualquer falha da fonte vira aviso na tela
            erro = e
        try:
            laco.call_soon_threadsafe(entregar, dado, erro)
        except RuntimeError:
            pass  # o programa já foi fechado

    threading.Thread(target=trabalho, daemon=True).start()
    return await asyncio.wait_for(resposta, PRAZO)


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

    def leituras(self) -> list[Leitura]:
        return [self.app.leituras[a.codigo] for a in INDICES]

    def render(self) -> Text:
        coluna = self.content_size.width // len(INDICES)
        filas = [Text(), Text(), Text()]
        for ativo, l in zip(INDICES, self.leituras()):
            marca = " antigo" if l.antigo else ""
            nome = Text(cabe(coluna - 1 - len(marca), ativo.nome, ativo.nome.split()[-1]), style=f"bold {AMBAR}")
            nome.append(marca, style=AMARELO)
            if l.dado:
                d = l.dado
                curta = ativo.unidade[:ativo.unidade.index("}") + 1]  # sem "pontos", "/barril" ou "/onça"
                preco = br(d["valor"])
                valor = Text(cabe(coluna - 1, ativo.unidade.format(preco), curta.format(preco)), style=f"bold {BRANCO}")
                data = quando(d["data"])
                var = variacao(d["variacao"])
                if len(f"{var} {data}") > coluna - 1:
                    var = var[2:]
                    data = cabe(coluna - 2 - len(var), f"{data[:5]}{data[10:]}", data[:5])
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
        resto = largura - 37 - (7 if com_codigo else 0) - (18 if com_data else 0)
        return com_codigo, com_data, max(resto, 1)

    def atualizar(self) -> None:
        grupo = self.app.grupo
        pregoes = f"{min(self.colunas()[2], 60)} pregões"
        onde = f"{grupo.titulo} {self.app.escolhida + 1} de {len(grupo.ativos)}"
        if self.app.paginas > 1:
            onde = f"{onde} · página {self.app.pagina + 1} de {self.app.paginas}"
        self.titulo = cabe(
            self.content_size.width - 4, f"{onde} · gráfico: últimos {pregoes}", f"{onde} · {pregoes}", onde
        )
        super().atualizar()

    def render(self) -> Text:
        com_codigo, com_data, espaco = self.colunas()
        largura = self.content_size.width
        inicio = self.app.pagina * self.app.por_pagina
        filas = []
        for n, ativo in enumerate(self.app.a_vista(), start=inicio):
            l = self.app.leituras[ativo.codigo]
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
                fila.append(f" {self.app.marca(ativo)} ", style=AMARELO)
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
    """O ativo escolhido na lista em 6 meses ou, em tela cheia, o aberto com GP em 1 ano."""

    @property
    def ativo(self) -> Ativo:
        return self.app.aberto or self.app.ativo

    def leituras(self) -> list[Leitura]:
        return [self.app.leituras[self.ativo.codigo]]

    def atualizar(self) -> None:
        ativo = self.ativo
        nome = f"{ativo.curto} · {ativo.nome}"
        periodo = "1 ano" if self.app.aberto else "6 meses"
        moeda = ativo.unidade.split()[0]
        self.titulo = cabe(
            self.content_size.width - 4,
            f"{nome} · fechamentos diários em {periodo}, em {moeda}",
            f"{nome} · {periodo}, em {moeda}",
            f"{ativo.curto} · {periodo}, em {moeda}",
        )
        super().atualizar()

    def legenda(self, medias: dict[str, list[float | None]], largura: int) -> Text:
        """Cor e valor atual de cada média, no texto mais completo que couber."""
        opcoes = []
        for formato in ("média {} dias {}", "MM{} {}", "MM{}"):
            texto = Text()
            for n, serie in medias.items():
                atual = "sem dado" if serie[-1] is None else br(serie[-1])
                texto.append("  ━ ", style=CORES_MEDIAS[n])
                texto.append(formato.format(n, atual), style=BRANCO)
            opcoes.append(texto)
        return next((t for t in opcoes if t.cell_len <= largura), Text())

    def render(self) -> Text:
        [l] = self.leituras()
        largura, altura = self.content_size
        if not l.dado:
            return Text(l.vazio, style=AMARELO)
        d = l.dado
        pregoes = fontes.PREGOES if self.app.aberto else SEIS_MESES
        serie, dias = d["fechamentos"][-pregoes:], d["dias"][-pregoes:]
        medias = {n: m[-pregoes:] for n, m in d.get("medias", {}).items()}  # dado guardado antes não tem
        unidade = self.ativo.unidade
        resumo = Text.assemble(
            (unidade.format(br(d["valor"])), f"bold {BRANCO}"), "  ", (variacao(d["variacao"]), cor(d["variacao"]))
        )
        if l.antigo:
            resumo.append("  antigo", style=AMARELO)
        resumo.append_text(self.legenda(medias, largura - resumo.cell_len))
        extra = Text(f"anterior {unidade.format(br(d['anterior']))}", style=CINZA)
        if resumo.cell_len + extra.cell_len < largura:
            resumo = pontas(resumo, extra, largura)

        series = [serie, *medias.values()]
        cores = [AMBAR, *(CORES_MEDIAS[n] for n in medias)]
        valores = [v for s in series for v in s if v is not None]
        menor, maior = min(valores), max(valores)
        eixo = max(len(br(maior)), len(br(menor))) + 1
        larg_g, alt_g = largura - eixo, altura - 2
        if larg_g < 10 or alt_g < 2:
            return resumo
        marcas = {0: maior, alt_g - 1: menor}
        if alt_g >= 5 and alt_g % 2:
            marcas[alt_g // 2] = (maior + menor) / 2
        filas = [resumo]
        for n, trechos in enumerate(linhas(series, larg_g, alt_g)):
            rotulo = br(marcas[n]) if n in marcas else ""
            filas.append(Text.assemble((f"{rotulo:>{eixo - 1}} ", CINZA), *((t, cores[s]) for t, s in trechos)))
        inicio, fim = quando(dias[0]), quando(dias[-1])
        meio = quando(dias[(len(serie) - 1) // 2])
        datas = f"{inicio}{meio:^{larg_g - 20}}{fim}" if larg_g >= 34 else f"{inicio}{fim:>{larg_g - 10}}"
        filas.append(Text(" " * eixo + datas, style=CINZA))
        return Text("\n").join(filas)


class Brasil(Painel):
    titulo = "Brasil"
    fonte = BC

    def leituras(self) -> list[Leitura]:
        return [self.app.leituras[i.chave] for i in self.app.itens if i.fonte == BC]

    def rodape(self) -> str:
        # Cada linha deste painel traz a própria data.
        lidas = self.leituras()
        if any(l.estado == "falhou" for l in lidas):
            return "Banco Central: falhou"
        return "Fonte: Banco Central"

    def render(self) -> Text:
        largura, altura = self.content_size
        folga = altura >= 24  # sobra linha para separar os grupos
        apertado = altura < 18  # Selic efetiva e CDI dividem a linha da data; o Focus também encolhe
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

        def simples(chave: str, nome: str, valor, texto, com_data: bool = True) -> None:
            l = self.app.leituras[chave]
            v = Text(valor(l.dado["valor"]), style=f"bold {BRANCO}") if l.dado else Text(l.vazio, style=AMARELO)
            par(nome, v)
            if not com_data:
                return
            data(l, *((texto(l.dado["data"]), quando(l.dado["data"])) if l.dado else ("", "")))
            if folga:
                filas.append(Text())

        simples("selic_meta", "Selic meta", lambda v: f"{br(v)}% ao ano", lambda d: f"em vigor em {quando(d)}")
        simples("selic_efetiva", "Selic efetiva", lambda v: f"{br(v)}% ao ano", lambda d: f"do dia {quando(d)}",
                com_data=not apertado)
        efetiva, cdi = self.app.leituras["selic_efetiva"], self.app.leituras["cdi"]
        iguais = efetiva.estado == cdi.estado and (efetiva.dado or {}).get("data") == (cdi.dado or {}).get("data")
        simples("cdi", "CDI", lambda v: f"{br(v)}% ao ano", lambda d: f"do dia {quando(d)}",
                com_data=not apertado or iguais)
        if apertado and not iguais:
            partes = [
                (f"{'antigo ' if x.antigo else ''}{quando(x.dado['data'])[:5]}" if x.dado else x.vazio.rstrip("…"),
                 CINZA if x.estado == "ok" else AMARELO)
                for x in (efetiva, cdi)
            ]
            filas.append(Text.assemble(" ", partes[0], (" · ", CINZA), partes[1]))
        simples("ipca_mes", "IPCA do mês", lambda v: f"{br(v)}%", lambda d: f"de {mes(d)}")
        simples("ipca_12m", "IPCA em 12 meses", lambda v: f"{br(v)}%", lambda d: f"até {mes(d)}")
        simples("ptax", "Dólar PTAX venda", lambda v: f"R$ {br(v, 4)}", quando)

        l = self.app.leituras["focus"]
        ano = l.dado["ano"] if l.dado else fontes.hoje().year + 1
        dia = quando(l.dado["data"]) if l.dado else ""
        if apertado:
            texto = (f"antigo {dia}" if l.antigo else dia) or ("não respondeu" if l.estado == "falhou" else "")
            filas.append(pontas(Text(f"Focus {ano}", style=f"bold {AMBAR}"),
                                Text(texto, style=CINZA if l.estado == "ok" else AMARELO), largura))
        else:
            filas.append(Text(f"Focus para {ano}", style=f"bold {AMBAR}"))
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
        hora = self.app.ultima_consulta
        longo = f"Última consulta: {hora:%H:%M}" if hora else "Buscando dados…"
        curto = f"Consulta: {hora:%H:%M}" if hora else longo
        com_paginas, com_grupos = self.app.paginas > 1, len(self.app.grupos) > 1
        outro = "FIIs" if self.app.grupo.secao == "acoes" else "ações"
        fim = ["/ pesquisar", "p alerta", "r atualizar", "q sair"]
        longas = ["↑ ↓ trocar ativo", *["← → página"] * com_paginas, *["tab ações/FIIs"] * com_grupos, *fim]
        curtas = ["↑↓ ativo", *["←→ página"] * com_paginas, *[f"tab {outro}"] * com_grupos, *fim]
        if self.app.aberto:
            longas = curtas = ["enter comando", "esc voltar", "r atualizar", "q sair"]
        # Do texto mais completo ao mais curto; no aperto, "r atualizar" fica só no README.
        opcoes = [("   ".join(longas), longo), ("  ".join(curtas), curto),
                  ("  ".join(t for t in curtas if t != "r atualizar"), curto)]
        teclas, texto = next((o for o in opcoes if len(o[0]) + len(o[1]) < largura), opcoes[-1])
        avisos = [self.aviso(f) for f in (YAHOO, BC)]
        avisos = [a for a in avisos if a]
        if not avisos:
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
        itens = [i for i in self.app.itens if i.fonte == fonte]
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


class Comando(Input):
    """Linha de comando: um código e a função, como NVDA GP."""

    BINDINGS = [Binding("escape", "sair", "Sair do comando")]

    def __init__(self) -> None:
        super().__init__(
            placeholder="enter para digitar · NVDA GP abre o gráfico com médias de 50 e 200 dias",
            select_on_focus=False, id="comando",
        )

    def action_sair(self) -> None:
        self.value = ""
        self.screen.set_focus(None)


class Pesquisa(ModalScreen[Achado | None]):
    """Barra de pesquisa: devolve o papel escolhido, ou nada se a pessoa desistir."""

    AUTO_FOCUS = "Input"
    BINDINGS = [
        Binding("escape", "dismiss(None)", "Fechar"),
        Binding("up", "mover(-1)", "Anterior", priority=True),
        Binding("down", "mover(1)", "Próximo", priority=True),
    ]

    def __init__(self, na_lista: set[str]) -> None:
        super().__init__()
        self.na_lista = na_lista
        self.achados: list[Achado] = []

    def compose(self) -> ComposeResult:
        with Vertical(id="caixa"):
            yield Input(placeholder="Nome ou código: Itaú, logística, HGLG11")
            yield OptionList()
            yield Static(id="aviso")

    def on_mount(self) -> None:
        self.query_one("#caixa").border_title = "Pesquisar ativo da B3"
        self.query_one(OptionList).can_focus = False  # o cursor fica sempre na barra
        self.mostrar([], "Digite pelo menos 2 letras.")

    def mostrar(self, achados: list[Achado], aviso: str) -> None:
        self.achados = achados
        lista = self.query_one(OptionList)
        lista.clear_options()
        for a in achados:
            preco = f"R$ {br(a.preco)}" if a.preco is not None else ""
            nota = "já na lista" if a.codigo in self.na_lista else ""
            lista.add_option(Option(Text.assemble(
                (f"{a.codigo:<8}", AMBAR), (f"{a.pregao:<14}", BRANCO), (f"{SECOES[a.secao]:<7}", CINZA),
                (f"{preco:>12}", BRANCO), (f"  {nota}", CINZA))))
        lista.display = bool(achados)
        lista.highlighted = 0 if achados else None
        self.query_one("#aviso", Static).update(aviso)

    def on_input_changed(self, evento: Input.Changed) -> None:
        self.run_worker(self.procurar(evento.value.strip()), exclusive=True)

    async def procurar(self, texto: str) -> None:
        if len(texto) < 2:
            self.mostrar([], "Digite pelo menos 2 letras.")
            return
        self.mostrar([], "Pesquisando…")
        await asyncio.sleep(ESPERA_DIGITAR)
        try:
            achados = await em_linha_propria(lambda: fontes.procurar(texto))
        except Exception:
            self.mostrar([], "O Yahoo Finance não respondeu. Tente de novo.")
            return
        self.mostrar(achados, "↑ ↓ escolher   enter adicionar   esc fechar" if achados
                     else "Nada encontrado na B3. Tente o código ou parte do nome.")

    def action_mover(self, passo: int) -> None:
        if self.achados:
            lista = self.query_one(OptionList)
            lista.highlighted = ((lista.highlighted or 0) + passo) % len(self.achados)

    def on_input_submitted(self) -> None:
        if self.achados:
            self.dismiss(self.achados[self.query_one(OptionList).highlighted or 0])

    def on_option_list_option_selected(self, evento: OptionList.OptionSelected) -> None:
        self.dismiss(self.achados[evento.option_index])


class Alertas(ModalScreen[float | None]):
    """Devolve o preço do alerta novo. Os que já existem aparecem embaixo e podem ser removidos."""

    AUTO_FOCUS = "Input"
    BINDINGS = [
        Binding("escape", "dismiss(None)", "Fechar"),
        Binding("up", "mover(-1)", "Anterior", priority=True),
        Binding("down", "mover(1)", "Próximo", priority=True),
        Binding("ctrl+x", "remover", "Remover", priority=True),
    ]

    def __init__(self, ativo: Ativo) -> None:
        super().__init__()
        self.ativo = ativo

    def compose(self) -> ComposeResult:
        with Vertical(id="caixa"):
            yield Input(placeholder="Preço, como 43,50", restrict=r"[R$ 0-9.,]*")
            yield Static(id="previa")
            yield OptionList()
            yield Static(id="aviso")

    def on_mount(self) -> None:
        self.query_one("#caixa").border_title = f"Alerta de preço · {self.ativo.curto}"
        self.query_one(OptionList).can_focus = False
        self.on_input_changed()
        self.mostrar()

    def mostrar(self) -> None:
        todos, lista = self.app.alertas, self.query_one(OptionList)
        escolhido = lista.highlighted or 0
        lista.clear_options()
        for a in todos:
            estado = f"atingido {a.atingido[11:16]}" if a.atingido else "esperando"
            lista.add_option(Option(Text.assemble(
                (f"{a.codigo.removesuffix('.SA'):<8}", AMBAR), (f"{a.texto:<28}", BRANCO),
                (f"{self.app.simbolo(a)} {estado}", AMARELO if a.atingido else CINZA))))
        lista.display = bool(todos)
        lista.highlighted = min(escolhido, len(todos) - 1) if todos else None
        teclas = "enter criar   esc fechar"
        self.query_one("#aviso", Static).update(f"{teclas}   ↑ ↓ e ctrl+x remover" if todos else teclas)

    def ler(self) -> tuple[float | None, str]:
        """O preço digitado, se servir para um alerta, e a frase que explica o que vai acontecer."""
        dado = self.app.leituras[self.ativo.codigo].dado
        if not dado:
            return None, f"Ainda sem cotação de {self.ativo.curto} para comparar."
        texto = self.query_one(Input).value
        if not texto.strip():
            return None, f"Agora em R$ {br(dado['valor'])}. Digite o preço que quer esperar."
        preco = alertas.ler_preco(texto)
        if preco is None:
            return None, "Digite um preço, como 43,50."
        if preco == round(dado["valor"], 2):
            return None, f"{self.ativo.curto} já está em R$ {br(preco)}."
        if any(a.codigo == self.ativo.codigo and a.preco == preco and not a.atingido for a in self.app.alertas):
            return None, "Esse alerta já existe."
        distancia = variacao((preco / dado["valor"] - 1) * 100)[2:]
        return preco, f"Avisa se {alertas.criar(self.ativo.codigo, preco, dado).texto} ({distancia})."

    def on_input_changed(self) -> None:
        self.query_one("#previa", Static).update(self.ler()[1])

    def on_input_submitted(self) -> None:
        preco, _ = self.ler()
        if preco:
            self.dismiss(preco)

    def action_mover(self, passo: int) -> None:
        if self.app.alertas:
            lista = self.query_one(OptionList)
            lista.highlighted = ((lista.highlighted or 0) + passo) % len(self.app.alertas)

    def action_remover(self) -> None:
        if self.app.alertas:
            self.app.remover_alerta(self.app.alertas[self.query_one(OptionList).highlighted or 0])
            self.mostrar()
            self.on_input_changed()


class Terminal(App):
    TITLE = "Terminal de mercado"
    ENABLE_COMMAND_PALETTE = False
    AUTO_FOCUS = None  # a linha de comando só recebe as teclas quando a pessoa começa a digitar
    BINDINGS = [
        Binding("enter", "comandar", "Comando"),
        Binding("up", "mover(-1)", "Anterior", priority=True),
        Binding("down", "mover(1)", "Próximo", priority=True),
        Binding("left,pageup", "virar(-1)", "Página anterior", priority=True),
        Binding("right,pagedown", "virar(1)", "Próxima página", priority=True),
        Binding("tab", "trocar_grupo", "Ações/FIIs", priority=True),
        Binding("slash,a", "pesquisar", "Pesquisar"),
        Binding("p", "alertar", "Alerta de preço"),
        Binding("r", "atualizar", "Atualizar"),
        Binding("q", "quit", "Sair"),
        Binding("escape", "voltar", "Voltar ou sair"),
    ]
    CSS = f"""
    Screen {{ background: #000000; color: {BRANCO}; overflow: hidden; }}
    Painel {{
        background: #000000; border: round #4a4a4a; height: 1fr; text-wrap: nowrap;
        border-title-color: {AMBAR}; border-title-style: bold;
        border-subtitle-color: {CINZA};
    }}
    Painel.antigo {{ border-subtitle-color: {AMARELO}; }}
    #linha {{ height: 1; }}
    #linha Static {{ width: auto; color: {AMBAR}; text-style: bold; }}
    #comando {{ width: 1fr; height: 1; border: none; padding: 0; background: #000000; color: {AMBAR}; }}
    #comando:focus {{ background: #1a1a1a; }}
    #comando > .input--placeholder {{ color: {CINZA}; }}
    Faixa {{ height: 5; }}
    .baixa Faixa {{ height: 4; border-top: none; }}
    .gp Lista, .gp Brasil {{ display: none; }}
    Brasil {{ width: 30; }}
    .larga Brasil {{ width: 40; }}
    .larga Painel {{ padding: 0 1; }}
    Situacao {{ height: 1; }}
    #pequena {{ display: none; height: 1fr; content-align: center middle; }}
    .pequena #tudo {{ display: none; }}
    .pequena #pequena {{ display: block; }}
    Pesquisa, Alertas {{ align: center top; background: #000000 70%; }}
    #caixa {{
        width: 64; height: auto; margin-top: 3; padding: 0 1; background: #000000;
        border: round {AMBAR}; border-title-color: {AMBAR}; border-title-style: bold;
    }}
    #caixa Input {{ background: #1a1a1a; border: none; height: 1; margin: 1 0; }}
    #caixa OptionList {{ height: auto; max-height: 10; background: #000000; border: none; padding: 0;
        scrollbar-size-vertical: 1; scrollbar-color: #4a4a4a; scrollbar-background: #000000; }}
    #caixa OptionList > .option-list--option-highlighted {{ background: #3a2a08; }}
    #previa {{ margin: 0 0 1 0; }}
    #aviso {{ color: {CINZA}; margin: 1 0 0 0; }}
    """

    def __init__(self) -> None:
        super().__init__()
        self.grupos = [Grupo(g.secao, list(g.ativos)) for g in GRUPOS]
        self.itens = list(ITENS)
        self.aba = 0
        self.posicao = {secao: 0 for secao in SECOES}  # ativo escolhido em cada grupo
        self.linhas_da_lista = 7
        self.vagas = asyncio.Semaphore(JUNTOS)
        self.leituras = {i.chave: Leitura(fontes.ler_guardado(i.chave)) for i in self.itens}
        self.alertas = alertas.carregar()
        for codigo in {a.codigo for a in self.alertas} - set(self.leituras):
            # O ativo saiu da lista, mas o alerta continua: segue sendo consultado.
            curto = codigo.removesuffix(".SA")
            self.itens.append(fontes.item_yahoo(fontes.da_b3(curto, curto), curto))
            self.leituras[codigo] = Leitura(fontes.ler_guardado(codigo))
        self.falha_em: dict[str, datetime] = {}
        self.ultima_consulta: datetime | None = None
        self.comando, self.espera = Comando(), Static()
        self.aberto: Ativo | None = None  # ativo do gráfico em tela cheia
        self.avulso: fontes.Item | None = None  # o que só é consultado enquanto esse gráfico está aberto

    @property
    def digitando(self) -> bool:
        return self.screen_stack[0].focused is self.comando

    @property
    def grupo(self) -> Grupo:
        return self.grupos[self.aba]

    @property
    def escolhida(self) -> int:
        return self.posicao[self.grupo.secao]

    @property
    def ativo(self) -> Ativo:
        return self.grupo.ativos[self.escolhida]

    @property
    def por_pagina(self) -> int:
        return min(max(len(g.ativos) for g in self.grupos), self.linhas_da_lista)

    @property
    def pagina(self) -> int:
        return self.escolhida // self.por_pagina

    @property
    def paginas(self) -> int:
        return -(-len(self.grupo.ativos) // self.por_pagina)

    def a_vista(self) -> list[Ativo]:
        inicio = self.pagina * self.por_pagina
        return self.grupo.ativos[inicio:inicio + self.por_pagina]

    def compose(self) -> ComposeResult:
        with Vertical(id="tudo"):
            with Horizontal(id="linha"):
                yield Static("> ")
                yield self.comando
                yield self.espera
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
        principal = self.screen_stack[0]
        principal.set_class(largura < LARGURA_MINIMA or altura < ALTURA_MINIMA, "pequena")
        principal.set_class(largura >= 110, "larga")
        baixa = altura == ALTURA_MINIMA  # a linha de comando fica no lugar da borda de cima dos índices
        principal.set_class(baixa, "baixa")
        # A lista cresce com a janela; o gráfico fica com pelo menos um terço da altura.
        self.linhas_da_lista = max(altura - (8 if baixa else 9) - max(9, altura // 3), 1)
        self.redesenhar()

    def redesenhar(self) -> None:
        principal = self.screen_stack[0]  # com a pesquisa aberta, a tela da frente é outra
        principal.set_class(self.aberto is not None, "gp")
        for lista in principal.query(Lista):
            lista.styles.height = self.por_pagina + 2
        for painel in principal.query(Painel):
            painel.atualizar()
        for situacao in principal.query(Situacao):
            situacao.refresh()

    def action_mover(self, passo: int) -> None:
        self.posicao[self.grupo.secao] = (self.escolhida + passo) % len(self.grupo.ativos)
        self.redesenhar()

    def action_virar(self, passo: int) -> None:
        """Vai para o primeiro ativo da outra página; depois da última, volta à primeira."""
        if self.paginas > 1:
            self.posicao[self.grupo.secao] = (self.pagina + passo) % self.paginas * self.por_pagina
            self.redesenhar()

    def action_trocar_grupo(self) -> None:
        self.aba = (self.aba + 1) % len(self.grupos)
        self.redesenhar()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action in ("mover", "virar", "trocar_grupo"):
            # Setas e tab têm prioridade sobre tudo; na pesquisa e no comando, elas são do que se digita.
            return len(self.screen_stack) == 1 and not self.digitando and not self.aberto
        return action not in ("pesquisar", "alertar") or not self.aberto  # são da lista

    async def on_event(self, evento: events.Event) -> None:
        """Letra ou número sem atalho já começa um comando, sem apertar enter antes."""
        if (isinstance(evento, events.Key) and evento.character and evento.character.isalnum()
                and len(self.screen_stack) == 1 and not self.digitando
                and evento.key not in self.screen.active_bindings):
            self.comando.value = ""
            self.action_comandar()
            self.comando.insert_text_at_cursor(evento.character)
            return
        await super().on_event(evento)

    def action_comandar(self) -> None:
        self.screen.set_focus(self.comando)
        self.comando.cursor_position = len(self.comando.value)

    @on(Input.Submitted, "#comando")
    def executar(self, evento: Input.Submitted) -> None:
        codigo, *funcao = evento.value.upper().split() or [""]
        ativo = fontes.do_codigo(codigo)
        if funcao not in ([], ["GP"]):
            self.notify(f"Não conheço a função {' '.join(funcao)}. Use GP, como em NVDA GP.", severity="warning")
        elif codigo and ativo is None:
            self.notify(f"{codigo} não é um código válido. Use um como PETR4 ou NVDA.", severity="warning")
        else:
            self.screen.set_focus(None)
            if ativo:
                self.run_worker(self.abrir(ativo), group="comando", exclusive=True)

    async def abrir(self, ativo: Ativo) -> None:
        """Abre o gráfico em tela cheia. O que não está na lista é buscado antes."""
        avulso = None
        if self.selecionar(ativo.curto):
            ativo = self.ativo
        elif self.aberto and self.aberto.codigo == ativo.codigo:
            ativo, avulso = self.aberto, self.avulso
        else:
            item = fontes.item_yahoo(ativo, ativo.curto)
            leitura = self.leituras[item.chave] = Leitura(fontes.ler_guardado(item.chave))
            self.espera.update(f"buscando {ativo.curto}…")
            await self.buscar(item)
            self.espera.update("")
            if not leitura.dado:
                self.notify(f"Não encontrei {ativo.curto} no Yahoo Finance." if isinstance(leitura.erro, fontes.SemDado)
                            else "O Yahoo Finance não respondeu. Tente de novo.", severity="warning")
                return
            ativo = replace(ativo, nome=leitura.dado.get("nome", ""))
            if all(i.chave != item.chave for i in self.itens):
                avulso = item
        self.fechar_grafico()
        self.aberto, self.avulso = ativo, avulso
        if avulso:
            self.itens.append(avulso)
        if not self.digitando:
            self.comando.value = ""
        self.redesenhar()

    def fechar_grafico(self) -> None:
        if self.avulso in self.itens:
            self.itens.remove(self.avulso)
        self.aberto = self.avulso = None
        self.redesenhar()

    async def action_voltar(self) -> None:
        if self.aberto:
            self.fechar_grafico()
        else:
            await self.action_quit()

    def action_pesquisar(self) -> None:
        self.push_screen(Pesquisa({a.curto for g in self.grupos for a in g.ativos}), self.escolheu)

    def escolheu(self, achado: Achado | None) -> None:
        if achado:
            self.fechar_grafico()  # um GP pedido antes pode ter aberto por trás da pesquisa
            if not self.selecionar(achado.codigo):
                self.run_worker(self.adicionar(achado), group="adicionar")

    def selecionar(self, codigo: str) -> bool:
        """Leva a tela até o ativo, se ele já estiver em algum grupo."""
        for aba, grupo in enumerate(self.grupos):
            for n, ativo in enumerate(grupo.ativos):
                if ativo.curto == codigo:
                    self.aba, self.posicao[grupo.secao] = aba, n
                    self.redesenhar()
                    return True
        return False

    async def adicionar(self, achado: Achado) -> None:
        try:
            nome = await em_linha_propria(lambda: fontes.nome_para_a_tela(achado))
        except Exception:
            nome = fontes.nome_curto(achado, "")
        if self.selecionar(achado.codigo):
            return
        grupo = next((g for g in self.grupos if g.secao == achado.secao), None)
        if grupo is None:
            grupo = Grupo(achado.secao, [])
            self.grupos.append(grupo)
            self.grupos.sort(key=lambda g: list(SECOES).index(g.secao))
        ativo = fontes.da_b3(achado.codigo, nome)
        grupo.ativos.append(ativo)
        self.incluir_item(fontes.item_yahoo(ativo, ativo.curto))
        self.selecionar(achado.codigo)
        try:
            arquivo = fontes.acrescentar(achado.codigo, nome, achado.secao)
        except (OSError, ValueError):
            self.notify(f"{achado.codigo} entrou só até você fechar: não foi possível salvar a lista.", severity="warning")
        else:
            self.notify(f"{achado.codigo} adicionado em {grupo.titulo} e salvo em {arquivo.name}.")

    def incluir_item(self, item: fontes.Item) -> None:
        if all(i.chave != item.chave for i in self.itens):
            self.itens.append(item)
            self.leituras[item.chave] = Leitura(fontes.ler_guardado(item.chave))
            self.run_worker(self.buscar(item), group=item.chave, exclusive=True)

    def action_alertar(self) -> None:
        ativo = self.ativo
        self.push_screen(Alertas(ativo), lambda preco: self.criar_alerta(ativo, preco) if preco else None)

    def criar_alerta(self, ativo: Ativo, preco: float) -> None:
        dado = self.leituras[ativo.codigo].dado
        novo = alertas.criar(ativo.codigo, preco, dado)
        self.alertas = [a for a in self.alertas if (a.codigo, a.preco) != (novo.codigo, novo.preco)] + [novo]
        hoje = alertas.pregao(novo, dado) == dado["data"][:10]
        if self.salvar_alertas():
            self.notify(f"Aviso se {ativo.curto} {novo.texto}. Vale no {'pregão de hoje' if hoje else 'próximo pregão'}.")
        self.redesenhar()

    def remover_alerta(self, alerta: Alerta) -> None:
        self.alertas.remove(alerta)
        self.salvar_alertas()
        self.redesenhar()

    def salvar_alertas(self) -> bool:
        try:
            alertas.salvar(self.alertas)
        except OSError:
            self.notify("Os alertas valem só até você fechar: não foi possível salvar.", severity="warning")
            return False
        return True

    def simbolo(self, alerta: Alerta) -> str:
        return "●" if alerta.atingido else "○"

    def marca(self, ativo: Ativo) -> str:
        """Sinal na lista: ○ espera o preço, ● já atingiu."""
        simbolos = [self.simbolo(a) for a in self.alertas if a.codigo == ativo.codigo]
        return "●" if "●" in simbolos else "○" if simbolos else " "

    def conferir_alertas(self, codigo: str, dado: dict) -> None:
        mudou = False
        for a in [a for a in self.alertas if a.codigo == codigo]:
            estado = alertas.conferir(a, dado)
            if estado == VENCIDO:
                self.alertas.remove(a)
            elif estado == ATINGIDO and not a.atingido:
                a.atingido = dado["data"]
                titulo = f"{codigo.removesuffix('.SA')} atingiu R$ {br(a.preco)}"
                texto = f"Cotação das {quando(dado['data'])[-5:]}: R$ {br(dado['valor'])}"
                self.notify(texto, title=titulo, severity="warning", timeout=60)
                self.bell()
                alertas.avisar_sistema(titulo, texto)
            else:
                continue
            mudou = True
        if mudou:
            self.salvar_alertas()
            if isinstance(self.screen, Alertas):
                self.screen.mostrar()

    def action_atualizar(self) -> None:
        for fonte in INTERVALO:
            self.consultar(fonte)

    def consultar(self, fonte: str) -> None:
        primeiro = {a.codigo for a in [*INDICES, *self.a_vista()]}  # o que está na tela vem antes
        for item in sorted(self.itens, key=lambda i: i.chave not in primeiro):
            if item.fonte == fonte:
                self.run_worker(self.buscar(item), group=item.chave, exclusive=True)

    async def buscar(self, item: fontes.Item) -> None:
        leitura = self.leituras[item.chave]
        try:
            async with self.vagas if item.fonte == YAHOO else nullcontext():
                leitura.dado = await em_linha_propria(item.buscar)
            leitura.estado = "ok"
        except Exception as erro:
            leitura.estado, leitura.erro = "falhou", erro
            self.falha_em[item.fonte] = datetime.now(fontes.BRASILIA)
        else:
            self.conferir_alertas(item.chave, leitura.dado)
            try:
                fontes.guardar(item.chave, leitura.dado)
            except OSError:
                self.notify("Não foi possível guardar os dados no disco.", severity="warning")
        self.ultima_consulta = datetime.now(fontes.BRASILIA)
        self.redesenhar()


if __name__ == "__main__":
    Terminal().run()
