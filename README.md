# Terminal de mercado

Ações e FIIs da B3 no terminal, com Ibovespa, IFIX, petróleo, ouro, bitcoin e o painel do Brasil: Selic, CDI, IPCA, dólar e Focus.
Na linha de comando, `NVDA GP` abre o gráfico diário da Nvidia, ou de outra ação da B3 ou dos Estados Unidos, com as médias de 50 e 200 dias.
Não precisa de cadastro nem de chave de acesso.

![Tela com ações](imagens/acoes.png)

> Só mostra dados: não recomenda compra ou venda e não envia ordens.

## Instalação

**1. Instale o [uv](https://docs.astral.sh/uv/).** Ele baixa o Python e as bibliotecas sozinho.

No macOS ou no Linux:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

No Windows, no PowerShell:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

**2. Baixe o projeto.** Precisa do [Git](https://git-scm.com/downloads).

```bash
git clone https://github.com/AliFiorentin/Terminal-Mercado.git
cd Terminal-Mercado
```

**3. Abra.** A primeira vez demora mais, porque baixa as bibliotecas.

```bash
uv run tela.py
```

A janela precisa ter pelo menos 80 x 24 caracteres. Testado no macOS.

### Abrir de qualquer pasta (opcional)

No macOS, ou no Linux com zsh, crie um atalho a partir da pasta do projeto:

```bash
mkdir -p ~/.local/bin && ln -s "$PWD/mercado" ~/.local/bin/mercado
```

Depois é só digitar `mercado`. Se o comando não for encontrado, inclua `~/.local/bin` no seu `PATH`.

### Atualizar

```bash
git pull
```

## Como usar

| Tecla | O que faz |
|---|---|
| `enter` | vai para a linha de comando |
| `↑` `↓` | trocam o ativo e o gráfico |
| `←` `→` ou Page Up/Page Down | trocam de página, quando a lista tem mais de uma |
| `tab` | alterna entre ações e FIIs |
| `/` ou `a` | pesquisa um ativo para adicionar |
| `p` | cria um alerta de preço para o ativo escolhido |
| `r` | atualiza os dados |
| `esc` | fecha o gráfico em tela cheia; na lista, sai |
| `q` | sai |

No topo ficam sempre Ibovespa, IFIX, petróleo, ouro e bitcoin; à direita, os números do Brasil.

### Abrir um gráfico pela linha de comando

Digite o código e `GP`, como `NVDA GP`, e aperte `enter`. O gráfico abre em tela cheia, com 1 ano de fechamentos diários e as médias dos últimos 50 e 200 pregões.

![Gráfico da Nvidia com as médias de 50 e 200 dias](imagens/grafico.png)

- **Da B3 ou dos Estados Unidos:** código com número no fim, como `PETR4` ou `HGLG11`, é da B3, em reais. Só com letras, como `NVDA` ou `BRK.B`, é dos Estados Unidos, em dólar.
- **O `GP` é opcional:** só o código também abre o gráfico.
- **Atalhos:** na lista, `a`, `p`, `q` e `r` minúsculos são atalhos. Para um código que começa com uma dessas letras, aperte `enter` antes ou digite em maiúsculas. Com o gráfico aberto, isso só vale para `q` e `r`.
- Com o gráfico aberto, digite outro código para trocar ou aperte `esc` para voltar à lista.
- O ativo aberto assim não entra na sua lista. Alertas e pesquisa continuam só para a B3.

O gráfico menor, embaixo da lista, mostra as mesmas médias em 6 meses. Em janela estreita, elas aparecem como `MM50` e `MM200`.

### Listas grandes: páginas

A lista cresce com a altura da janela. Quando nem todos os ativos cabem, ela se divide em páginas e o título mostra em qual você está, como em `Ações 17 de 34 · página 2 de 3`.
Use `←` e `→` para trocar de página. As setas `↑` e `↓` também passam de uma página para a outra.

![Lista dividida em páginas](imagens/paginas.png)

Ações e FIIs têm páginas separadas. Os ativos da página aberta são consultados primeiro, e os alertas valem para todas.

### Ver os FIIs

Aperte `tab` para ir das ações aos FIIs e voltar.

![Tela com FIIs](imagens/fiis.png)

### Pesquisar e adicionar um ativo

1. Aperte `/` e digite o nome ou o código, como `itaú`, `logística` ou `HGLG11`.
2. Escolha com as setas e aperte `enter`. Para desistir, `esc`.

![Pesquisa de ativos](imagens/pesquisa.png)

O ativo entra na tela na hora, no fim da lista, e fica salvo em `meus_ativos.toml`, na pasta do projeto.

![Ativo adicionado](imagens/adicionado.png)

### Alerta de preço

1. Escolha o ativo com as setas e aperte `p`.
2. Digite o preço, como `43,50`, e aperte `enter`. Se o preço estiver acima do atual, o aviso é na subida; se estiver abaixo, na queda.

![Janela do alerta de preço](imagens/alerta.png)

Quando o preço é atingido, o terminal mostra o aviso, toca um som e, no macOS e no Linux, envia uma notificação do sistema.
Na lista, `○` marca o ativo com alerta esperando e `●`, o que já atingiu.

![Aviso de preço atingido](imagens/atingido.png)

- **Vale por um pregão:** o de hoje ou, se a bolsa já fechou ou não abriu, o próximo. Depois disso, o alerta some.
- **O terminal precisa estar aberto.** Se você abrir mais tarde no mesmo pregão, ele confere a máxima e a mínima do dia e avisa se o preço passou por lá.
- **O aviso atrasa:** a cotação da B3 no Yahoo chega cerca de 15 minutos depois e é consultada a cada 2 minutos. Não use no lugar de uma ordem de stop na corretora.
- Para remover, aperte `p`, escolha o alerta com as setas e aperte `ctrl+x`.
- No macOS, se a notificação não aparecer, libere o "Editor de Script" em Ajustes do Sistema > Notificações.

### Remover, renomear ou mudar a ordem

Edite o `meus_ativos.toml` e abra o terminal de novo. A ordem das linhas é a ordem na tela.

```toml
[acoes]
PETR4 = "Petrobras"

[fiis]
HGLG11 = "Pátria Log"
```

- Use o código da B3, sem `.SA`, e um nome de até 15 letras.
- O arquivo é criado quando você adiciona o primeiro ativo. Também dá para copiar o `ativos.toml`, que é a lista de exemplo e não é uma recomendação.
- Ele fica fora do Git: a sua lista não é enviada a lugar nenhum.
- Units, ETFs e fundos de infraestrutura, como `TAEE11`, `BOVA11` e `KDIF11`, entram em `[acoes]`.

## De onde vêm os dados

| Na tela | Fonte | Código |
|---|---|---|
| Selic meta (% ao ano) | Banco Central, SGS | 432 |
| Selic efetiva (% ao ano) | Banco Central, SGS | 1178 |
| CDI (% ao ano) | Banco Central, SGS | 4389 |
| IPCA do mês (%) | Banco Central, SGS | 433 |
| IPCA em 12 meses (%) | Banco Central, SGS | 13522 |
| Dólar PTAX, venda (R$) | Banco Central, PTAX | CotacaoDolarPeriodo |
| Focus do ano que vem (mediana) | Banco Central, Expectativas | ExpectativasMercadoAnuais |
| Ibovespa, IFIX, Brent, ouro e bitcoin | Yahoo Finance | `^BVSP`, `IFIX.SA`, `BZ=F`, `GC=F`, `BTC-USD` |
| Ações, FIIs e pesquisa | Yahoo Finance | código da B3 com `.SA` |
| Ações dos Estados Unidos, pela linha de comando | Yahoo Finance | o próprio código, como `NVDA` |

- As cotações do Yahoo chegam com atraso, de cerca de 15 minutos na B3. A tela mostra a data de cada uma e, se couber, a hora de Brasília.
- A variação do dia compara o preço com o fechamento anterior informado pelo Yahoo.
- Os gráficos e as médias usam fechamentos sem ajuste por dividendos ou rendimentos. O último ponto é o preço atual.
- As cotações são consultadas a cada 2 minutos; o Banco Central, a cada 30.

## Se algo não aparecer

| Na tela | O que significa |
|---|---|
| `antigo` | a fonte não respondeu em 20 segundos; é o último dado guardado |
| `sem dado` | a fonte não respondeu e não há nada guardado, ou o código não existe no Yahoo |
| `sem dado` em uma média | o ativo ainda não tem 50 ou 200 pregões de histórico |
| `página 1 de 3` no título da lista | há mais ativos nas outras páginas; use `←` e `→` |
| "Aumente a janela" | a janela tem menos de 80 x 24 caracteres |

Listas longas demoram mais, porque o terminal faz no máximo 10 pedidos por vez ao Yahoo. Se algum ativo falhar, aperte `r` depois de um tempo.

O último dado de cada fonte e os alertas ficam na pasta de dados do usuário (no macOS, `~/Library/Application Support/Terminal-Mercado/dados`).
Duas variáveis de ambiente mudam os caminhos: `MERCADO_ATIVOS` (arquivo da lista) e `MERCADO_DADOS` (pasta dos dados guardados).

## Licença

[MIT](LICENSE): pode usar, copiar e modificar, mantendo o aviso de autoria.
