"""Alertas de preço. Cada um vale por um pregão e é conferido a cada cotação nova."""

import re
import shutil
import subprocess
import sys
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

import fontes
from desenho import br

FECHAMENTO = 18  # hora de Brasília; a partir dela, o alerta vale para o pregão seguinte
ESPERANDO, ATINGIDO, VENCIDO = "esperando", "atingido", "vencido"


@dataclass
class Alerta:
    codigo: str  # código no Yahoo
    preco: float
    sobe: bool  # avisa na subida até o preço ou na queda até ele
    criado: str
    ja_tocado: str = ""  # pregão que já tinha passado por esse preço antes do alerta
    atingido: str = ""  # hora da cotação que disparou o aviso

    @property
    def texto(self) -> str:
        return f"{'subir' if self.sobe else 'cair'} até R$ {br(self.preco)}"


def agora() -> datetime:
    return datetime.now(fontes.BRASILIA)


def ler_preco(texto: str) -> float | None:
    """Aceita 43, 43,50, 43.50, 1.234,50 e R$ 43,50."""
    texto = texto.replace("R$", "").strip()
    if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d{0,2})?", texto):
        texto = texto.replace(".", "")
    elif not re.fullmatch(r"\d+([.,]\d{0,2})?", texto):
        return None
    return float(texto.replace(",", ".")) or None


def _passou(alerta: Alerta, valor: float) -> bool:
    valor = round(valor, 2)
    return valor >= alerta.preco if alerta.sobe else valor <= alerta.preco


def _extremo(alerta: Alerta, cotacao: dict) -> float:
    """Máxima ou mínima do dia: mostra o preço atingido entre uma consulta e outra."""
    valor = cotacao.get("maxima" if alerta.sobe else "minima")
    return cotacao["valor"] if valor is None else valor


def criar(codigo: str, preco: float, cotacao: dict) -> Alerta:
    alerta = Alerta(codigo, preco, preco > cotacao["valor"], agora().isoformat())
    if _passou(alerta, _extremo(alerta, cotacao)):
        alerta.ja_tocado = cotacao["data"][:10]
    return alerta


def pregao(alerta: Alerta, cotacao: dict) -> str | None:
    """Dia em que o alerta vale: o primeiro com negócios desde a criação, ou nada se ainda não houve."""
    criado = datetime.fromisoformat(alerta.criado)
    primeiro = criado.date() + timedelta(days=criado.hour >= FECHAMENTO)
    dias = sorted({*cotacao["dias"], cotacao["data"][:10]})
    return next((d for d in dias if d >= primeiro.isoformat()), None)


def conferir(alerta: Alerta, cotacao: dict) -> str:
    dia, ultimo = pregao(alerta, cotacao), cotacao["data"][:10]
    if dia is None or dia > ultimo:
        return ESPERANDO
    if dia < ultimo:
        return VENCIDO
    if alerta.atingido or _passou(alerta, cotacao["valor"]):
        return ATINGIDO
    if dia != alerta.ja_tocado and _passou(alerta, _extremo(alerta, cotacao)):
        return ATINGIDO
    return ESPERANDO


def carregar() -> list[Alerta]:
    try:
        return [Alerta(**a) for a in (fontes.ler_guardado("alertas") or {})["alertas"]]
    except (KeyError, TypeError):
        return []


def salvar(alertas: list[Alerta]) -> None:
    fontes.guardar("alertas", {"data": agora().isoformat(), "alertas": [asdict(a) for a in alertas]})


def avisar_sistema(titulo: str, texto: str) -> None:
    """Notificação do macOS ou do Linux, para quem está em outra janela."""
    if sys.platform == "darwin":
        comando = ["osascript", "-e", "on run argv", "-e",
                   'display notification (item 1 of argv) with title (item 2 of argv) sound name "Glass"',
                   "-e", "end run", texto, titulo]
    elif shutil.which("notify-send"):
        comando = ["notify-send", titulo, texto]
    else:
        return

    def enviar() -> None:
        try:
            subprocess.run(comando, capture_output=True, stdin=subprocess.DEVNULL, timeout=10)
        except (OSError, subprocess.SubprocessError):
            pass  # o aviso na tela e o som do terminal continuam valendo

    threading.Thread(target=enviar, daemon=True).start()
