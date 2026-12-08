# Motopeças Analytics

Projeto de portfólio: diagnóstico de dados para uma loja **fictícia** de motopeças com oficina
mecânica própria, em Serra Alta (MG, cidade fictícia). Mostra a pequenas e médias empresas o que dá
para descobrir com os dados que elas já têm no ERP (Enterprise Resource Planning, o sistema de
gestão da loja).

> Todos os dados são gerados por script. Nenhum dado real de cliente entra neste repositório.

**Dashboard no ar:** [motopecas-analytics.streamlit.app](https://motopecas-analytics.streamlit.app/) (feito para abrir bem no celular).

## Como rodar

```bash
uv sync                                  # cria o ambiente e instala as dependências
uv run python src/gerar_dados.py         # (opcional) regera os CSVs "sujos" em data/raw/
uv run python src/pipeline.py            # limpa os CSVs e monta data/motopecas.duckdb
uv run streamlit run app/Home.py         # abre o dashboard em http://localhost:8501
uv run python src/bot_telegram.py --mostrar   # mostra o resumo semanal do bot
uv run ruff check .                      # lint
uv run pytest                            # testes
uv run python scripts/medir_desempenho.py --saida antes.json      # tempos, CSVs e números
uv run python scripts/medir_desempenho.py --comparar antes.json   # depois de uma mudança
```

`scripts/medir_desempenho.py` remonta o banco, cronometra o pipeline e cada página (sem
navegador; na Equipe, também a troca de período) e lista os números e achados da Visão geral.
Com `--comparar`, mostra antes → depois e marca o que mudou (tempos só a partir de 0,3 s: menos
que isso é ruído).

Os CSVs brutos ficam versionados, para você ver no GitHub como os dados chegam "sujos".
O gerador é reproduzível: semente fixa (`--seed`, padrão 42) e histórico de 5 anos terminando
em 07/12/2026 (`--data-fim`, aceita `hoje`). O tamanho do histórico e a data final ficam num lugar
só, `src/config.py` (`MESES_HISTORICO`, `DATA_FIM_PADRAO`); a data de início é calculada a partir
deles, e o painel escreve todos os textos de período a partir da data de início dos dados.

Em 5 anos, a loja fictícia muda como uma loja real: cresce (menos clientes, vendas e mecânicos
no começo), reajusta preços e custos ~5% ao ano (os valores do painel são **nominais**, em reais
de cada época), lança itens e tira outros de linha, e troca parte da equipe (atendentes e
mecânicos entram, saem e tiram férias).

## Dados brutos (`data/raw/`)

CSVs separados por `;`, decimal com vírgula, como um ERP brasileiro exporta.

| Arquivo | Conteúdo |
|---|---|
| `produtos.csv` | ~400 SKUs (Stock Keeping Unit, código de cada item do estoque) ativos e os que saíram de linha (`situacao`), custo, preço e estoque |
| `clientes.csv` | Cadastro de clientes (PF e PJ) |
| `vendas.csv` | Itens vendidos no balcão (uma linha por item; `id_cliente` vazio = consumidor final), com o atendente (`id_vendedor`) e o custo da peça na data da venda |
| `ordens_servico.csv` | OS (ordens de serviço) da oficina, com mão de obra e mecânico |
| `itens_os.csv` | Peças usadas em cada OS, com o custo na data |
| `funcionarios.csv` | Equipe (planilha de RH, recursos humanos): função, admissão e desligamento |
| `ferias.csv` | Férias de cada pessoa da equipe |

As colunas `situacao`, `id_vendedor` e `custo_unitario` e os dois arquivos da equipe são
opcionais: sem eles, o pipeline usa o custo do cadastro e trata todo item como ativo.

Sujeira proposital: telefones faltando ou em formatos variados, clientes recadastrados com outra
grafia, datas em formatos mistos, preços zerados, preços com "R$" no meio dos números e OS
canceladas que não devem entrar no faturamento.

## Pipeline (`src/pipeline.py` + `src/sql/`)

O banco DuckDB é montado em três camadas (schemas):

| Schema | O que tem |
|---|---|
| `bruto` | Os CSVs exatamente como chegaram, tudo como texto |
| `limpo` | Tipos corretos, telefones padronizados, preços zerados corrigidos, clientes unificados |
| `analise` | Views prontas para o dashboard e o bot (base e métricas) |

Os arquivos SQL rodam em ordem numérica:

- `01_limpeza.sql`: datas em 4 formatos, decimal com vírgula, "R$" no meio do número, telefones
  sem DDD, preços zerados (corrigidos pelo preço mais comum do mesmo item no mês mais próximo:
  com inflação, o preço de outro ano estaria errado).
- `02_clientes_unificados.sql`: junta cadastros duplicados por CPF/CNPJ, telefone ou nome,
  recusando nomes ambíguos. Nos dados de teste: 89% dos duplicados encontrados, nenhum falso.
- `03_base_analitica.sql`: une balcão e oficina numa visão única de faturamento (OS canceladas
  ficam de fora), com o custo da peça na data da venda, e gera o relatório de qualidade.
- `04_metricas_estoque.sql`: curva ABC, dias sem venda, cobertura e situação de cada SKU
  (sem giro, em falta, repor) e estoque por modelo de moto x motos atendidas na oficina.
- `05_metricas_vendas.sql`: faturamento e margem mensais, margem por categoria.
- `06_metricas_oficina.sql`: produção e prazo por mecânico, desempenho por serviço,
  orçamentos recusados por faixa de valor e venda casada (peça que combina com cada serviço).
- `07_metricas_clientes.sql`: **perfil descoberto pelo comportamento** (o ERP não sabe quem é
  motoboy) e status ativo / em risco / inativo. Acerta 99,9% dos perfis reais. Também prevê a
  próxima troca de óleo de cada cliente pelo ritmo dele (mediana entre as trocas).
- `08_metricas_comercial.sql`: descontos do balcão (quanto, para quem e efeito no ticket) e
  custo estimado de cada forma de pagamento. As taxas de maquininha e boleto são
  **premissas** declaradas na view `analise.premissas_pagamento`, fáceis de trocar.
- `09_exemplos_limpeza.sql`: um exemplo de cada problema corrigido (data, telefone, cadastro
  duplicado, preço zerado), com o valor bruto ao lado do limpo, para a página de dados brutos.

- `10_metricas_graficos.sql`: movimento da oficina por dia da semana, sazonalidade por categoria e
  a cascata do resultado (do preço cheio ao que sobra).
- `11_compras.sql`: compra sugerida da curva A para 30 dias de venda, ajustada pela época do ano.
  O ajuste só vale quando o efeito se repete nos dois últimos anos, pelo menor dos dois; em
  óleo e filtros, só aumenta a compra. Premissas em `analise.premissas_compra` e
  `analise.categorias_so_aumentam`.
- `12_metricas_rfm.sql`: **segmentação RFM** (Recência, Frequência e valor Monetário), com nota
  de 1 a 5 em cada letra. A recência compara o tempo sem vir com o ritmo de cada cliente;
  frequência e valor contam os últimos 24 meses (`MESES_RFM` em `src/config.py`); o
  segmento (não pode perder, esfriando, campeões...) traz a ação sugerida, em
  `analise.segmentos_rfm`.
- `13_metricas_equipe.sql`: quem trabalhou na loja (`analise.equipe`; sem a planilha de RH, é
  estimada pela primeira e pela última venda ou OS de cada pessoa), cada pedido com o atendente
  e cada OS com o mecânico, venda casada e **retrabalho** (mesmo cliente, mesma moto e mesmo
  serviço em até 30 dias, sem troca de óleo e revisão, que voltam por natureza). As contas por
  mês trabalhado ficam em `src/equipe.py`.

As métricas usam como "hoje" a última data com movimento nos dados, não o relógio do
computador, então os números não mudam conforme o dia em que o dashboard é aberto.

Testes em duas frentes:
- **contra o gabarito do gerador**: o faturamento depois da limpeza tem que bater com o dos
  dados originais, e o perfil descoberto com o perfil real;
- **cenário montado à mão** (`tests/test_metricas.py`): 5 produtos e 4 clientes com cada
  resultado calculado nos comentários.

## Dashboard (`app/`)

Pensado para o dono da loja abrir no celular: KPIs (Key Performance Indicators,
indicadores-chave) com minigráfico de tendência no topo, um filtro por página e uma frase
explicando cada gráfico. `app/Home.py` monta o menu (`st.navigation`) e as páginas ficam em
`app/paginas/`; o tema (fonte Inter, cantos arredondados, claro e escuro) está em
`.streamlit/config.toml`.

| Página | O que responde |
|---|---|
| Visão geral | Resumo do negócio em 4 frases (vendas, origem, clientes e onde agir primeiro), como foi o último mês, o que fazer esta semana e os achados em cartões, do maior impacto em R$ para o menor |
| Estoque | Dinheiro parado, itens em falta, o que comprar, mapa do estoque (treemap), curva ABC com a compra sugerida e estoque x motos atendidas |
| Vendas e margem | Faturamento e sua origem, cascata do resultado, margem, giro × margem por item, sazonalidade, descontos sem critério, custo das formas de pagamento e chuva x pneus |
| Oficina | Volume de OS, dia da semana mais cheio, orçamentos recusados, serviços e venda casada |
| Clientes | Troca de óleo prevista para a semana, perfil descoberto pela frequência, visitas × gasto, intervalo entre visitas, segmentos RFM e a lista de quem sumiu, por prioridade |
| Equipe | Abas Balcão e Oficina: quem fatura mais × quem deixa mais margem (ou mão de obra), tabela comparativa, produção e prazo por mecânico, evolução de cada pessoa contra a média e "onde pode melhorar". Tudo **por mês trabalhado** (sem férias e sem o tempo fora da loja) |
| Dados brutos | Os CSVs exatamente como saíram do ERP, o antes × depois de cada correção e o download dos arquivos |
| Seus dados | Envio dos arquivos da loja (do sistema ou da planilha modelo), de-para das colunas com sugestão automática e, ao confirmar, todo o painel com esses dados |

Tipos de gráfico: barras (horizontais, agrupadas, empilhadas e 100%), linhas, rosca (pizza),
dispersão, mapa de calor, treemap, cascata, histograma, curva ABC e minigráficos nos KPIs.

Nos gráficos em que faz sentido, um seletor deixa escolher como ver (barras ou linhas, barras ou
pizza, mapa de calor ou linhas, barras ou treemap).

Os achados vêm de `src/diagnostico.py` (o mesmo que o bot do Telegram usa).
As cores dos gráficos foram validadas para daltonismo e contraste nos temas claro e escuro, e
todo gráfico tem a mesma informação em tabela logo abaixo.

Se o banco não existir (ex.: no primeiro deploy), o dashboard roda o pipeline sozinho a partir
dos CSVs versionados.

### Seus dados (`src/planilha.py`)

A página **Seus dados** monta o painel com os dados de uma loja de verdade. Dá para enviar os
arquivos **como saíram do sistema** (um .xlsx com várias abas ou um .csv por tabela) ou
preencher a **planilha modelo** (uma aba de instruções e uma aba por tabela).

- **De-para com sugestão automática:** para cada tabela, o app sugere qual aba ou arquivo é ela,
  e para cada coluna do painel, qual coluna do arquivo corresponde. A sugestão compara os nomes
  sem acento e sem pontuação, com uma lista de sinônimos comuns em ERPs ("Qtde", "Vlr. Unit.",
  "Dt. Emissão", "Cód. Produto"...), e liga primeiro os pares mais parecidos. A pessoa confere,
  corrige nas caixas de seleção e vê as primeiras linhas antes de montar o painel.
- **Tradução dos valores de status:** as regras do painel procuram o status da OS pelo nome
  exato ("Concluída", "Cancelada", "Em andamento"). Quando o sistema escreve de outro jeito, o
  app sugere a tradução pelo pedaço da palavra ("Finalizada" e "OS Fechada" = Concluída;
  "Orçamento recusado" = Cancelada; "Aguardando peça" = Em andamento) e pede para a pessoa
  decidir o que não reconhece. O mesmo vale para a **forma de pagamento**, que define a taxa
  estimada ("Crédito 3x" = Cartão de crédito; "Espécie" = Dinheiro; "Crediário" e "Cheque" =
  Outra, sem taxa; "Cartão" sozinho fica para a pessoa decidir). As regras ficam em
  `TRADUCOES`, em `src/planilha.py`.
- **CSV de qualquer sistema:** o separador (`;`, `,` ou tab) e a codificação dos acentos são
  descobertos sozinhos.
- **Colunas opcionais** (desconto, forma de pagamento, categoria, status da OS, atendente...) recebem um
  valor padrão quando não existem no arquivo. Sem a coluna de tipo, CPF ou CNPJ define se o
  cliente é pessoa física ou empresa. Os achados que dependem de um dado ausente saem do painel.
- Os dados passam pelos **mesmos SQL** de limpeza e métricas da demonstração e vão para um
  DuckDB **em memória**, guardado na sessão daquela aba do navegador. Nada é gravado em disco, e
  as consultas dessa sessão não passam pelo cache compartilhado do Streamlit.
- Antes de montar o painel, o app confere colunas obrigatórias, abas vazias e pelo menos 2 meses
  completos de vendas. Os problemas aparecem em português, sem erro técnico.
- Telefone sem DDD recebe o 11 (na demonstração, o 35 da cidade fictícia).
- Loja sem oficina: sem as tabelas de OS, a página Oficina avisa que não há dados, e os achados,
  KPIs e gráficos que dependem das OS saem do painel.

## Bot do Telegram (`src/bot_telegram.py`)

Toda segunda-feira às 8h (horário de Brasília), o GitHub Actions monta o banco a partir dos CSVs
e envia ao Telegram um resumo da semana: faturamento e OS contra a semana anterior, clientes
com troca de óleo prevista ou atrasada (para chamar antes que troquem em outro lugar), itens
campeões em falta, clientes que começaram a sumir (com telefone, para ligar) e o estoque parado.

Para ativar no seu repositório:

1. No Telegram, fale com o **@BotFather**, envie `/newbot` e guarde o **token** que ele devolve.
2. Mande qualquer mensagem para o seu bot e abra
   `https://api.telegram.org/bot<TOKEN>/getUpdates` no navegador: o número em `"chat":{"id":...}`
   é o **chat id**.
3. No GitHub: *Settings > Secrets and variables > Actions*. Crie os secrets `TELEGRAM_TOKEN` e
   `TELEGRAM_CHAT_ID` e, se quiser, a variable `DASHBOARD_URL`.
4. Na aba *Actions*, rode "Resumo semanal no Telegram" manualmente para testar.

Sem token configurado, o script só mostra a mensagem no terminal. O token nunca aparece no
código nem nos logs (o erro do Telegram é tratado para não exibir a URL, que contém o token).

Como os dados são fictícios e terminam em 26/11/2026, o resumo é sempre o da mesma semana.
Com dados reais do ERP, ele acompanharia a semana corrente sem nenhuma mudança no código.

## Integração contínua

`.github/workflows/testes.yml` roda `ruff` e `pytest` a cada push e pull request.

## Deploy (Streamlit Community Cloud)

O app publicado está em <https://motopecas-analytics.streamlit.app/> e é atualizado
automaticamente a cada push na `main`. Para publicar uma cópia:

1. Em [share.streamlit.io](https://share.streamlit.io), entre com a conta do GitHub e clique em
   *Create app*.
2. Escolha este repositório, branch `main` e arquivo principal `app/Home.py`.
3. Em *Advanced settings*, selecione Python 3.12.

Não há segredos para configurar no dashboard. Na primeira visita, o app monta o banco a partir
dos CSVs versionados (leva alguns segundos). As dependências vêm do `requirements.txt`,
gerado a partir do `uv.lock`; o CI falha se os dois ficarem diferentes. Para atualizar:

```bash
uv export --no-dev --no-hashes --no-emit-project --format requirements-txt -o requirements.txt
```

## Próximas etapas

- Migrar as transformações SQL para dbt
- Conectar a uma exportação real de ERP (Bling, Tiny) no lugar do gerador
- Dados enviados: formatos prontos de ERPs conhecidos (Bling, Tiny)
