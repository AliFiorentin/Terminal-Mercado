"""Números em formato brasileiro e gráficos feitos com caracteres."""

from datetime import date, datetime
from itertools import groupby
from operator import itemgetter

MESES = "jan fev mar abr mai jun jul ago set out nov dez".split()
BLOCOS = "▁▂▃▄▅▆▇█"


def br(valor: float, casas: int = 2) -> str:
    return f"{valor:,.{casas}f}".translate(str.maketrans(",.", ".,"))


def variacao(valor: float) -> str:
    texto = br(abs(valor))
    if texto == "0,00":
        return "= 0,00%"
    return f"▲ +{texto}%" if valor > 0 else f"▼ -{texto}%"


def quando(data: str) -> str:
    """'2026-12-29T10:44:00' vira '29/12/2026 10:44'; sem hora, só o dia."""
    momento = datetime.fromisoformat(data)
    return momento.strftime("%d/%m/%Y %H:%M" if "T" in data else "%d/%m/%Y")


def mes(data: str) -> str:
    d = date.fromisoformat(data)
    return f"{MESES[d.month - 1]}/{d.year}"


def mini(valores: list[float], largura: int) -> str:
    """Uma coluna por pregão, só com os mais recentes que couberem."""
    v = valores[-largura:]
    menor, maior = min(v), max(v)
    if menor == maior:
        return BLOCOS[3] * len(v)
    return "".join(BLOCOS[round((x - menor) / (maior - menor) * 7)] for x in v)


def linhas(series: list[list[float | None]], largura: int, altura: int) -> list[list[tuple[str, int]]]:
    """Gráfico de linhas em braille, todas na mesma escala: cada caractere tem 2 x 4 pontos.

    Cada fila volta em trechos (texto, número da série), para pintar cada série de uma cor.
    Um caractere só tem uma cor: onde as séries se encontram, aparece a que vem antes na lista.
    """
    pontos_x, pontos_y = largura * 2 - 1, altura * 4 - 1
    valores = [v for serie in series for v in serie if v is not None]
    menor, maior = min(valores), max(valores)
    faixa = (maior - menor) or 1
    bits = ((0x01, 0x02, 0x04, 0x40), (0x08, 0x10, 0x20, 0x80))
    tela = [[0] * largura for _ in range(altura)]
    dona = [[0] * largura for _ in range(altura)]
    for s, serie in enumerate(series):
        passos = max(len(serie) - 1, 1)
        pontos = [
            (round(i / passos * pontos_x), round((maior - v) / faixa * pontos_y))
            for i, v in enumerate(serie) if v is not None
        ]
        for (x0, y0), (x1, y1) in zip(pontos, pontos[1:] or pontos):
            n = max(abs(x1 - x0), abs(y1 - y0), 1)
            for k in range(n + 1):
                x, y = round(x0 + (x1 - x0) * k / n), round(y0 + (y1 - y0) * k / n)
                f, c = y // 4, x // 2
                if not tela[f][c] or dona[f][c] == s:
                    tela[f][c] |= bits[x % 2][y % 4]
                    dona[f][c] = s
    filas = []
    for pontos_da_fila, donas in zip(tela, dona):
        trechos = groupby(zip(pontos_da_fila, donas), key=itemgetter(1))
        filas.append([("".join(chr(0x2800 + p) if p else " " for p, _ in t), s) for s, t in trechos])
    return filas
