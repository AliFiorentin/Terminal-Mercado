# Terminal de mercado

Tela única, no terminal, com ações e FIIs da B3, Ibovespa, IFIX, petróleo Brent, ouro, bitcoin e o painel do Brasil (Selic, IPCA, dólar e Focus).
Só mostra dados: não recomenda compra ou venda e não envia ordens. Não precisa de cadastro nem de chave de acesso.

## Como abrir

Precisa do [uv](https://docs.astral.sh/uv/), que baixa o Python e as bibliotecas sozinho.

    git clone https://github.com/AliFiorentin/Terminal-Mercado.git
    cd Terminal-Mercado
    uv run tela.py

No macOS e no Linux com zsh, dá para abrir de qualquer pasta com um atalho para o arquivo `mercado`:

    ln -s "$PWD/mercado" /usr/local/bin/mercado

| Tecla | O que faz |
|---|---|
| setas | trocam o ativo |
| `tab` | alterna entre ações e FIIs |
| `r` | atualiza |
| `q` | sai |

Tamanho mínimo da janela: 80 x 24.

## Escolher os ativos

A lista que vem pronta está em `ativos.toml`. São exemplos conhecidos, não uma recomendação.
Para usar a sua, copie o arquivo para `meus_ativos.toml` e edite. Ele fica fora do Git.

```toml
[acoes]
PETR4 = "Petrobras"

[fiis]
HGLG11 = "Pátria Log"
```

Use o código da B3, sem `.SA`, e um nome de até 15 letras. Pode deixar só `[acoes]` ou só `[fiis]`.
Units e ETFs, como `TAEE11` e `BOVA11`, também funcionam. Listas longas fazem mais pedidos ao Yahoo, que pode recusar alguns.

## Dados

| Na tela | Fonte | Código |
|---|---|---|
| Selic meta (% ao ano) | Banco Central, SGS | 432 |
| Selic efetiva (% ao ano) | Banco Central, SGS | 1178 |
| IPCA do mês (%) | Banco Central, SGS | 433 |
| IPCA em 12 meses (%) | Banco Central, SGS | 13522 |
| Dólar PTAX, venda (R$) | Banco Central, PTAX | CotacaoDolarPeriodo |
| Focus do ano que vem (mediana) | Banco Central, Expectativas | ExpectativasMercadoAnuais |
| Ibovespa, IFIX, Brent, ouro e bitcoin | Yahoo Finance | `^BVSP`, `IFIX.SA`, `BZ=F`, `GC=F`, `BTC-USD` |
| Ações e FIIs | Yahoo Finance | código da B3 com `.SA` |

- As cotações do Yahoo chegam com atraso (cerca de 15 minutos na B3). A tela mostra a hora de cada uma, em Brasília.
- A variação do dia compara o preço com o fechamento anterior informado pelo Yahoo.
- O gráfico grande usa fechamentos sem ajuste por dividendos ou rendimentos.
- As cotações são consultadas a cada 2 minutos; o Banco Central, a cada 30.
- Se uma fonte não responde em 20 segundos, a tela avisa e mostra o último dado guardado como "antigo". Sem dado guardado, mostra "sem dado".

O último dado de cada fonte fica na pasta de dados do usuário (no macOS, `~/Library/Application Support/Terminal-Mercado/dados`).

| Variável | Para quê |
|---|---|
| `MERCADO_ATIVOS` | usar outro arquivo de ativos |
| `MERCADO_DADOS` | guardar os dados em outra pasta |

## Testes

    uv run pytest

Não usam a internet.
