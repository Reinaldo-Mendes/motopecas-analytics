"""Dados enviados pelo visitante: planilha modelo, de-para das colunas e o banco em memória.

Fluxo:
1. `gerar_modelo()` cria a planilha modelo do Excel para baixar (opcional: dá para enviar o
   arquivo como saiu do sistema da loja);
2. `ler_arquivos()` lê o que foi enviado (.xlsx ou .csv): cada aba ou arquivo vira uma "folha";
3. `sugerir_abas()` e `sugerir_colunas()` montam o DE-PARA: qual folha tem as vendas, e qual
   coluna da folha é a `data`, o `sku` etc. A pessoa confere e corrige na tela;
4. `aplicar_de_para()` renomeia e confere o que é obrigatório;
5. `montar_banco()` carrega tudo num DuckDB em memória e roda os MESMOS SQL de `src/sql/`
   (limpeza e métricas) que os dados de demonstração.

O banco fica só na memória: nada do que a pessoa envia é gravado em disco.
"""

from __future__ import annotations

import io
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from difflib import SequenceMatcher
from pathlib import Path

import duckdb
import pandas as pd

from pipeline import PASTA_SQL, TABELAS_BRUTAS, executar_sql

DDD_PADRAO = "11"  # para telefone que vem sem DDD na planilha enviada
ABA_INSTRUCOES = "Instruções"
LIMIAR_COLUNA = 0.7  # semelhança mínima (0 a 1) para sugerir uma coluna
LIMIAR_ABA = 0.45  # idem, para sugerir qual folha é cada tabela

# Sinônimos que aparecem em exportações de ERP (sem acento e em minúsculas: ver normalizar()).
CODIGO_CLIENTE = ("cliente", "cod cliente", "codigo cliente", "id cliente", "cliente id")
CODIGO_PRODUTO = (
    "codigo", "cod", "cod produto", "codigo produto", "referencia", "ref", "codigo item",
    "cod item", "produto", "item",
)  # fmt: skip
QUANTIDADE = ("qtd", "qtde", "quant", "qtd vendida", "quantidade vendida")
PRECO_UNITARIO = (
    "valor unitario", "vlr unit", "vl unit", "valor unit", "unitario", "preco", "vlr unitario",
    "preco unit",
)  # fmt: skip
FORMA_PAGAMENTO = (
    "pagamento", "forma pagto", "forma de pagamento", "meio de pagamento", "meio pagamento",
    "condicao de pagamento",
)  # fmt: skip
NUMERO_OS = ("os", "n os", "no os", "numero os", "ordem", "ordem de servico", "numero ordem")
# Custo gravado na venda (o ERP usa para o CMV, custo da mercadoria vendida)
CUSTO_DA_VENDA = ("custo", "custo unitario", "custo medio", "cmv", "vlr custo", "valor custo")
DATA_CADASTRO = ("cadastro", "data cadastro", "dt cadastro", "data inclusao", "dt inclusao")


@dataclass(frozen=True)
class Coluna:
    """Uma coluna que o painel espera, com a explicação para quem vai preencher.

    obrigatoria=False: se a pessoa não ligar nenhuma coluna a ela, vale o `padrao`.
    """

    nome: str
    descricao: str
    exemplo: str
    obrigatoria: bool = True
    padrao: str | None = None
    sinonimos: tuple[str, ...] = ()


@dataclass(frozen=True)
class Aba:
    """Uma tabela que o painel espera (= uma aba da planilha modelo, = um CSV do pipeline)."""

    tabela: str
    titulo: str
    obrigatoria: bool
    descricao: str
    colunas: tuple[Coluna, ...]
    sinonimos: tuple[str, ...] = ()


ABAS = (
    Aba(
        "vendas",
        "Vendas",
        True,
        "Uma linha por item vendido no balcão (um pedido com 3 itens = 3 linhas).",
        (
            Coluna(
                "numero_pedido", "Número do pedido ou da nota", "10001",
                sinonimos=("pedido", "no pedido", "n pedido", "num pedido", "numero venda",
                           "venda", "nota", "numero nota", "nf", "cupom", "documento"),
            ),
            Coluna(
                "data", "Data da venda", "27/11/2026",
                sinonimos=("data venda", "data emissao", "dt emissao", "emissao", "data pedido",
                           "dt venda", "data do pedido", "dt pedido"),
            ),
            Coluna(
                "id_cliente", "Código do cliente; vazio se não identificado", "7",
                obrigatoria=False, sinonimos=CODIGO_CLIENTE,
            ),
            Coluna(
                "id_vendedor", "Código ou nome de quem atendeu; vazio se não souber", "3",
                obrigatoria=False,
                sinonimos=("vendedor", "atendente", "cod vendedor", "codigo vendedor",
                           "id vendedor", "vendedor id", "usuario", "funcionario"),
            ),
            Coluna(
                "sku", "Código do produto (o mesmo do cadastro de produtos)", "OLE-0001",
                sinonimos=CODIGO_PRODUTO,
            ),
            Coluna("quantidade", "Quantidade vendida", "2", sinonimos=QUANTIDADE),
            Coluna(
                "preco_unitario", "Preço de cada unidade, já com desconto", "36,81",
                sinonimos=PRECO_UNITARIO,
            ),
            Coluna(
                "custo_unitario", "Custo da peça na data da venda; vazio usa o do cadastro",
                "22,40", obrigatoria=False, sinonimos=CUSTO_DA_VENDA,
            ),
            Coluna(
                "desconto_pct", "Desconto dado, em fração (10% = 0,10)", "0,10",
                obrigatoria=False, padrao="0",
                sinonimos=("desconto", "desc", "perc desconto", "desconto percentual",
                           "desconto perc"),
            ),
            Coluna(
                "forma_pagamento", "Dinheiro, PIX, Cartão de débito, Cartão de crédito", "PIX",
                obrigatoria=False, padrao="Não informado", sinonimos=FORMA_PAGAMENTO,
            ),
        ),
        sinonimos=("venda", "pedidos", "itens vendidos", "itens pedido", "vendas balcao",
                   "movimento", "saidas"),
    ),
    Aba(
        "produtos",
        "Produtos",
        True,
        "O cadastro de produtos, com o estoque de hoje.",
        (
            Coluna("sku", "Código do produto", "OLE-0001", sinonimos=CODIGO_PRODUTO),
            Coluna(
                "descricao", "Nome do produto", "Óleo 20W50 mineral 1L Mobil",
                sinonimos=("descricao produto", "nome", "nome produto", "produto", "desc"),
            ),
            Coluna(
                "categoria", "Categoria (ex.: Óleo e lubrificantes, Freios, Pneus)", "Filtros",
                obrigatoria=False, padrao="Sem categoria",
                sinonimos=("grupo", "categoria produto", "familia", "departamento", "secao"),
            ),
            Coluna("marca", "Marca", "Mobil", obrigatoria=False, sinonimos=("fabricante",)),
            Coluna(
                "compatibilidade", "Moto em que serve, ou Universal", "Honda CG 160",
                obrigatoria=False, padrao="Universal",
                sinonimos=("aplicacao", "moto", "modelo", "veiculo", "compativel"),
            ),
            Coluna(
                "custo", "Quanto a loja paga por unidade", "24,19",
                sinonimos=("preco custo", "preco de custo", "valor custo", "custo unitario",
                           "vlr custo", "custo medio"),
            ),
            Coluna(
                "preco_venda", "Preço de venda de tabela", "40,90",
                sinonimos=("preco", "valor venda", "preco de venda", "vlr venda", "preco tabela",
                           "valor"),
            ),
            Coluna(
                "estoque_atual", "Quantidade em estoque hoje", "12",
                sinonimos=("estoque", "saldo", "qtd estoque", "saldo estoque",
                           "quantidade estoque", "estoque disponivel"),
            ),
            Coluna(
                "estoque_minimo", "Estoque mínimo (ponto de compra)", "5",
                obrigatoria=False, padrao="0",
                sinonimos=("minimo", "estoque min", "est minimo", "qtd minima"),
            ),
            Coluna(
                "data_cadastro", "Data do cadastro do produto", "18/07/2022",
                obrigatoria=False, sinonimos=DATA_CADASTRO,
            ),
            Coluna(
                "situacao", "Ativo, ou Inativo se saiu de linha", "Ativo",
                obrigatoria=False, padrao="Ativo",
                sinonimos=("status", "ativo", "situacao produto", "status produto"),
            ),
        ),
        sinonimos=("produto", "estoque", "cadastro produtos", "itens", "catalogo"),
    ),
    Aba(
        "clientes",
        "Clientes",
        True,
        "Cadastro de clientes (os códigos usados nas vendas e nas OS).",
        (
            Coluna(
                "id_cliente", "Código do cliente", "7",
                sinonimos=("codigo", "cod", "id", *CODIGO_CLIENTE),
            ),
            Coluna(
                "nome", "Nome (pode deixar de fora: vira 'Cliente' + o código)", "Maria da Silva",
                obrigatoria=False,
                sinonimos=("nome cliente", "razao social", "cliente", "nome razao social"),
            ),
            Coluna(
                "cpf_cnpj", "CPF ou CNPJ (formate a coluna como texto no Excel)", "",
                obrigatoria=False, sinonimos=("cpf", "cnpj", "cpf cnpj", "documento", "doc"),
            ),
            Coluna(
                "tipo_pessoa", "PF (pessoa física) ou PJ (empresa)", "PF",
                obrigatoria=False, sinonimos=("tipo", "pessoa", "tipo pessoa", "fisica juridica"),
            ),
            Coluna(
                "telefone", f"Telefone com DDD; sem DDD, recebe o {DDD_PADRAO}",
                "(11) 99123-4567",
                obrigatoria=False,
                sinonimos=("fone", "celular", "tel", "whatsapp", "telefone celular", "contato"),
            ),
            Coluna("email", "E-mail", "", obrigatoria=False, sinonimos=("e mail", "mail")),
            Coluna("cidade", "Cidade", "Pouso Alegre", obrigatoria=False,
                   sinonimos=("municipio",)),
            Coluna("uf", "Estado (sigla)", "MG", obrigatoria=False, sinonimos=("estado",)),
            Coluna(
                "data_cadastro", "Data do cadastro", "05/03/2024",
                obrigatoria=False, sinonimos=DATA_CADASTRO,
            ),
        ),
        sinonimos=("cliente", "cadastro clientes", "cadastro de clientes"),
    ),
    Aba(
        "ordens_servico",
        "Ordens de serviço",
        False,
        "Uma linha por OS (ordem de serviço) da oficina. Loja sem oficina: deixe vazia.",
        (
            Coluna("numero_os", "Número da OS", "1", sinonimos=NUMERO_OS),
            Coluna(
                "data_abertura", "Data de abertura", "27/11/2026",
                sinonimos=("abertura", "data entrada", "entrada", "dt abertura", "data",
                           "data os"),
            ),
            Coluna(
                "data_conclusao", "Data de conclusão; vazio se não terminou", "28/11/2026",
                obrigatoria=False,
                sinonimos=("conclusao", "data saida", "saida", "data entrega", "dt conclusao",
                           "fechamento", "data fechamento", "dt fechamento"),
            ),
            Coluna(
                "status", "Concluída, Cancelada ou Em andamento", "Concluída",
                obrigatoria=False, padrao="Concluída",
                sinonimos=("situacao", "status os", "situacao os"),
            ),
            Coluna(
                "id_cliente", "Código do cliente", "7",
                obrigatoria=False, sinonimos=CODIGO_CLIENTE,
            ),
            Coluna(
                "moto", "Modelo da moto", "Honda CG 160",
                obrigatoria=False, sinonimos=("veiculo", "modelo", "moto modelo"),
            ),
            Coluna("placa", "Placa", "ABC-1D23", obrigatoria=False,
                   sinonimos=("placa veiculo",)),
            Coluna(
                "servico", "Serviço (ex.: Troca de óleo, Revisão geral)", "Troca de óleo",
                obrigatoria=False, padrao="Não informado",
                sinonimos=("tipo servico", "descricao servico", "servico executado"),
            ),
            Coluna(
                "mecanico", "Mecânico responsável", "Marcos",
                obrigatoria=False, padrao="Não informado",
                sinonimos=("tecnico", "responsavel", "funcionario"),
            ),
            Coluna(
                "valor_mao_obra", "Valor da mão de obra", "30,00",
                obrigatoria=False, padrao="0",
                sinonimos=("mao de obra", "valor servico", "vlr mao obra", "mao obra",
                           "valor mao de obra", "servicos"),
            ),
            Coluna(
                "forma_pagamento", "Como o cliente pagou", "Dinheiro",
                obrigatoria=False, padrao="Não informado", sinonimos=FORMA_PAGAMENTO,
            ),
        ),
        sinonimos=("os", "ordens", "ordem de servico", "ordem servico", "oficina", "servicos"),
    ),
    Aba(
        "itens_os",
        "Itens das OS",
        False,
        "Peças usadas em cada OS (uma linha por peça). Loja sem oficina: deixe vazia.",
        (
            Coluna(
                "numero_os", "Número da OS (o mesmo das Ordens de serviço)", "1",
                sinonimos=NUMERO_OS,
            ),
            Coluna("sku", "Código do produto", "OLE-0001", sinonimos=CODIGO_PRODUTO),
            Coluna("quantidade", "Quantidade usada", "1", sinonimos=QUANTIDADE),
            Coluna(
                "preco_unitario", "Preço cobrado por unidade", "40,90",
                sinonimos=PRECO_UNITARIO,
            ),
            Coluna(
                "custo_unitario", "Custo da peça na data da OS; vazio usa o do cadastro",
                "24,19", obrigatoria=False, sinonimos=CUSTO_DA_VENDA,
            ),
        ),
        sinonimos=("itens os", "pecas os", "pecas oficina", "produtos os", "itens da os",
                   "pecas"),
    ),
)  # fmt: skip
assert tuple(sorted(a.tabela for a in ABAS)) == tuple(sorted(TABELAS_BRUTAS))
POR_TABELA = {a.tabela: a for a in ABAS}


# ---- Planilha modelo --------------------------------------------------------------------
def gerar_modelo() -> bytes:
    """Arquivo do Excel com uma aba de instruções e uma aba vazia (só o cabeçalho) por tabela."""

    def obrigatoria(aba: Aba, col: Coluna) -> str:
        if not col.obrigatoria:
            return "Não"
        return "Sim" if aba.obrigatoria else "Se tiver oficina"

    instrucoes = pd.DataFrame(
        [
            {
                "Aba": aba.titulo,
                "Coluna": col.nome,
                "Obrigatória": obrigatoria(aba, col),
                "O que é": col.descricao,
                "Exemplo": col.exemplo,
            }
            for aba in ABAS
            for col in aba.colunas
        ]
    )
    saida = io.BytesIO()
    with pd.ExcelWriter(saida, engine="openpyxl") as planilha:
        instrucoes.to_excel(planilha, sheet_name=ABA_INSTRUCOES, index=False)
        for aba in ABAS:
            pd.DataFrame(columns=[c.nome for c in aba.colunas]).to_excel(
                planilha, sheet_name=aba.titulo, index=False
            )
        for folha in planilha.book.worksheets:  # largura das colunas para caber o cabeçalho
            for coluna in folha.columns:
                maior = max(len(str(c.value or "")) for c in coluna)
                folha.column_dimensions[coluna[0].column_letter].width = min(maior + 2, 60)
    return saida.getvalue()


# ---- Leitura ----------------------------------------------------------------------------
def como_texto(valor: object) -> str | None:
    """Célula do Excel -> texto no formato que a limpeza (01_limpeza.sql) já entende.

    Datas viram aaaa-mm-dd; números viram texto com vírgula decimal (40.9 -> '40,9'), porque a
    limpeza trata o ponto como separador de milhar, como num CSV brasileiro.
    """
    if valor is None or (isinstance(valor, float) and pd.isna(valor)) or valor is pd.NaT:
        return None
    if isinstance(valor, datetime | date):
        return valor.strftime("%Y-%m-%d")
    if isinstance(valor, bool):
        return str(valor)
    if isinstance(valor, int | float):
        if float(valor).is_integer():
            return str(int(valor))
        return repr(float(valor)).replace(".", ",")
    texto = str(valor).strip()
    return texto or None


def ler_csv(conteudo: bytes) -> pd.DataFrame:
    """CSV de qualquer ERP: descobre o separador (; , ou tab) e a codificação dos acentos."""
    try:
        texto = conteudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = conteudo.decode("latin-1")  # o padrão de muitos sistemas brasileiros antigos
    return pd.read_csv(io.StringIO(texto), sep=None, engine="python", dtype=str)


def ler_arquivos(arquivos: list) -> tuple[dict[str, pd.DataFrame], list[str]]:
    """Cada aba de um .xlsx e cada .csv vira uma folha {nome: dados}. Devolve também problemas.

    Os dados ficam crus (só com o cabeçalho sem espaços nas pontas): o de-para vem depois.
    """
    folhas: dict[str, pd.DataFrame] = {}
    problemas: list[str] = []
    for arquivo in arquivos:
        nome = getattr(arquivo, "name", "planilha.xlsx")
        conteudo = arquivo.getvalue() if hasattr(arquivo, "getvalue") else arquivo.read()
        try:
            if nome.lower().endswith(".csv"):
                lidas = {Path(nome).stem: ler_csv(conteudo)}
            else:
                lidas = pd.read_excel(
                    io.BytesIO(conteudo), sheet_name=None, dtype=object, engine="openpyxl"
                )
                lidas.pop(ABA_INSTRUCOES, None)
                if len(arquivos) > 1:  # vários arquivos: o nome do arquivo evita confusão
                    lidas = {f"{Path(nome).stem} · {aba}": f for aba, f in lidas.items()}
        except Exception:  # arquivo corrompido, protegido por senha ou de outro formato
            problemas.append(f"Não consegui abrir **{nome}**. Envie .xlsx (Excel) ou .csv.")
            continue
        for aba, folha in lidas.items():
            folha.columns = [str(c).strip() for c in folha.columns]
            folhas[aba] = folha
    if not folhas and not problemas:
        problemas.append("Os arquivos enviados não têm nenhuma aba com dados.")
    return folhas, problemas


# ---- Sugestão do de-para ----------------------------------------------------------------
def normalizar(texto: object) -> str:
    """'Vlr. Unitário (R$)' -> 'vlr unitario r'. Sem acento, minúsculas, só letras e números."""
    sem_acento = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", sem_acento.lower()).strip()


def semelhanca(a: str, b: str) -> float:
    """De 0 a 1: o maior entre a parecença das letras e a proporção de palavras em comum."""
    a, b = normalizar(a), normalizar(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    palavras_a, palavras_b = set(a.split()), set(b.split())
    comuns = len(palavras_a & palavras_b) / len(palavras_a | palavras_b)
    return max(SequenceMatcher(None, a, b).ratio(), comuns)


def nota_coluna(origem: str, coluna: Coluna) -> float:
    """Quanto o nome de uma coluna do arquivo lembra uma coluna do painel (ou um sinônimo)."""
    nomes = (coluna.nome.replace("_", " "), *coluna.sinonimos)
    return max(semelhanca(origem, n) for n in nomes)


def emparelhar(notas: list[tuple[float, str, str]], limiar: float) -> dict[str, str]:
    """Liga cada destino a uma origem, das notas mais altas para as mais baixas, sem repetir.

    É o "guloso": a coluna 'Data' vai para `data` (nota 1,0) antes de alguém disputar com nota
    menor. Simples e previsível, e a pessoa corrige na tela o que não ficar certo.
    """
    ligados: dict[str, str] = {}
    usadas: set[str] = set()
    for nota, destino, origem in sorted(notas, reverse=True):
        if nota >= limiar and destino not in ligados and origem not in usadas:
            ligados[destino] = origem
            usadas.add(origem)
    return ligados


def sugerir_colunas(aba: Aba, colunas_origem: list[str]) -> dict[str, str | None]:
    """Para cada coluna do painel, a coluna do arquivo mais parecida (ou None)."""
    notas = [
        (nota_coluna(origem, col), col.nome, origem)
        for col in aba.colunas
        for origem in colunas_origem
    ]
    ligados = emparelhar(notas, LIMIAR_COLUNA)
    return {col.nome: ligados.get(col.nome) for col in aba.colunas}


def nota_aba(nome_folha: str, folha: pd.DataFrame, aba: Aba) -> float:
    """Quanto uma folha parece ser a tabela: 40% pelo nome, 60% pelas colunas obrigatórias."""
    nomes = (aba.titulo, aba.tabela.replace("_", " "), *aba.sinonimos)
    pelo_nome = max(semelhanca(nome_folha, n) for n in nomes)
    sugestao = sugerir_colunas(aba, list(folha.columns))
    obrigatorias = [c.nome for c in aba.colunas if c.obrigatoria]
    pelas_colunas = sum(sugestao[c] is not None for c in obrigatorias) / len(obrigatorias)
    return 0.4 * pelo_nome + 0.6 * pelas_colunas


def sugerir_abas(folhas: dict[str, pd.DataFrame]) -> dict[str, str | None]:
    """Para cada tabela do painel, a folha enviada mais parecida (ou None)."""
    notas = [
        (nota_aba(nome, folha, aba), aba.tabela, nome)
        for aba in ABAS
        for nome, folha in folhas.items()
    ]
    ligadas = emparelhar(notas, LIMIAR_ABA)
    return {aba.tabela: ligadas.get(aba.tabela) for aba in ABAS}


def sugerir_de_para(
    folhas: dict[str, pd.DataFrame],
) -> tuple[dict[str, str | None], dict[str, dict[str, str | None]]]:
    """Sugestão completa: qual folha é cada tabela e, dentro dela, qual coluna é cada uma."""
    abas = sugerir_abas(folhas)
    colunas = {
        tabela: sugerir_colunas(POR_TABELA[tabela], list(folhas[nome].columns)) if nome else {}
        for tabela, nome in abas.items()
    }
    return abas, colunas


# ---- Tradução de valores -----------------------------------------------------------------
@dataclass(frozen=True)
class Traducao:
    """Valores de uma coluna que as regras do painel procuram pelo nome exato.

    Ex.: o faturamento da oficina só conta OS com status "Concluída". Se o sistema da loja
    escreve "Finalizada", cada valor do arquivo precisa ser traduzido para um destes `opcoes`.
    `raizes`: pedaços de palavra (expressões regulares) que indicam cada opção, testados em
    ordem: "orçamento cancelado" bate em "cancel" antes de bater em "orcament".
    """

    tabela: str
    coluna: str
    titulo: str
    opcoes: tuple[str, ...]
    raizes: tuple[tuple[str, str], ...]

    @property
    def chave(self) -> str:
        return f"{self.tabela}.{self.coluna}"


# Os nomes de analise.premissas_pagamento (08_metricas_comercial.sql), que definem a taxa de
# cada forma. "Outra" = sem taxa conhecida (cheque, crediário, vale...).
FORMAS_PAGAMENTO = (
    "Dinheiro",
    "PIX",
    "Cartão de débito",
    "Cartão de crédito",
    "Boleto 28 dias",
    "Outra",
)
RAIZES_PAGAMENTO = (
    (r"crediario|cheque|vale|convenio|fiado|permuta|carteira", "Outra"),  # antes de "credito"
    (r"debit", "Cartão de débito"),
    (r"credit|parcelad|\bcc\b", "Cartão de crédito"),
    (r"\bpix\b|transfer|\bted\b|deposito", "PIX"),
    (r"boleto", "Boleto 28 dias"),
    (r"dinheiro|especie|a vista|avista|cash", "Dinheiro"),
)

TRADUCOES = (
    Traducao(
        "ordens_servico",
        "status",
        "Status das OS",
        ("Concluída", "Cancelada", "Em andamento"),
        (
            (r"cancel|recus|desist|nao aprov|reprov|perdid", "Cancelada"),
            (r"conclu|finaliz|fechad|encerr|entreg|fatur|pag[oa]|pront|termin|realiz", "Concluída"),
            (
                r"abert|andamento|execu|aguard|orcament|pendent|espera|aprovad|iniciad",
                "Em andamento",
            ),
        ),
    ),
    *(
        Traducao(
            tabela,
            "forma_pagamento",
            titulo,
            FORMAS_PAGAMENTO,
            RAIZES_PAGAMENTO,
        )
        for tabela, titulo in (
            ("vendas", "Formas de pagamento das vendas"),
            ("ordens_servico", "Formas de pagamento das OS"),
        )
    ),
)
POR_COLUNA = {tr.chave: tr for tr in TRADUCOES}


def sugerir_traducao(traducao: Traducao, valores: list[str]) -> dict[str, str | None]:
    """Para cada valor do arquivo, a opção do painel que ele parece ser (ou None)."""
    por_nome = {normalizar(o): o for o in traducao.opcoes}
    sugestao: dict[str, str | None] = {}
    for valor in valores:
        texto = normalizar(valor)
        sugestao[valor] = por_nome.get(texto) or next(
            (opcao for raiz, opcao in traducao.raizes if re.search(raiz, texto)), None
        )
    return sugestao


def valores_a_traduzir(traducao: Traducao, serie: pd.Series) -> list[tuple[str, int]]:
    """Valores da coluna que não estão escritos como o painel espera, com a quantidade de cada."""
    textos = serie.map(como_texto).dropna()
    contagem = textos[~textos.isin(traducao.opcoes)].value_counts()
    return list(zip(contagem.index, contagem.astype(int), strict=True))


# ---- Aplicação do de-para ---------------------------------------------------------------
def tipo_pelo_documento(documento: object) -> str:
    """CNPJ tem 14 dígitos (empresa, PJ); o resto, inclusive vazio, vira pessoa física (PF)."""
    if not isinstance(documento, str):  # None ou NaN (o "vazio" do pandas)
        return "PF"
    return "PJ" if len(re.sub(r"\D", "", documento)) == 14 else "PF"


def aplicar_de_para(
    folhas: dict[str, pd.DataFrame],
    abas: dict[str, str | None],
    colunas: dict[str, dict[str, str | None]],
    traducoes: dict[str, dict[str, str | None]] | None = None,
) -> tuple[dict[str, pd.DataFrame], list[str]]:
    """Monta as tabelas com os nomes do painel (tudo como texto) e confere o obrigatório.

    Coluna opcional sem ligação recebe o valor padrão dela. Tabela opcional sem folha (loja sem
    oficina) fica vazia. `traducoes` ({"ordens_servico.status": {"Finalizada": "Concluída"}})
    traduz os valores; sem ela, vale a sugestão automática.
    """
    tabelas: dict[str, pd.DataFrame] = {}
    problemas: list[str] = []
    escolhidas = [nome for nome in abas.values() if nome]
    for nome in sorted({n for n in escolhidas if escolhidas.count(n) > 1}):
        usos = [POR_TABELA[t].titulo for t, n in abas.items() if n == nome]
        problemas.append(f"**{nome}** foi escolhida para {' e '.join(usos)}: escolha uma só.")
    if problemas:
        return {}, problemas
    for aba in ABAS:
        nomes = [c.nome for c in aba.colunas]
        nome_folha = abas.get(aba.tabela)
        if not nome_folha:
            if aba.obrigatoria:
                problemas.append(f"Escolha qual aba ou arquivo tem **{aba.titulo}**.")
            tabelas[aba.tabela] = pd.DataFrame(columns=nomes)
            continue
        folha = folhas[nome_folha]
        ligacao = {  # só vale coluna que existe na folha escolhida
            destino: origem
            for destino, origem in colunas.get(aba.tabela, {}).items()
            if origem in folha.columns
        }
        faltando = [c.nome for c in aba.colunas if c.obrigatoria and not ligacao.get(c.nome)]
        if faltando:
            problemas.append(
                f"Em **{aba.titulo}**, ligue as colunas obrigatórias: {', '.join(faltando)}."
            )
            continue
        dados = pd.DataFrame(index=folha.index)
        for col in aba.colunas:
            origem = ligacao.get(col.nome)
            dados[col.nome] = folha[origem].map(como_texto) if origem else None
        dados = dados.dropna(how="all")  # linhas em branco no fim da planilha
        for col in aba.colunas:
            if col.padrao is not None:
                dados[col.nome] = dados[col.nome].fillna(col.padrao)
        if aba.tabela == "clientes" and not ligacao.get("tipo_pessoa"):
            dados["tipo_pessoa"] = dados.cpf_cnpj.map(tipo_pelo_documento)
        if aba.tabela == "clientes":  # enviado sem nome (LGPD): as listas mostram "Cliente 7"
            dados["nome"] = dados.nome.fillna("Cliente " + dados.id_cliente.fillna("?"))
        for traducao in TRADUCOES:
            if traducao.tabela != aba.tabela or not ligacao.get(traducao.coluna):
                continue
            serie = dados[traducao.coluna]
            escolhida = (traducoes or {}).get(traducao.chave)
            if escolhida is None:
                valores = [v for v, _ in valores_a_traduzir(traducao, serie)]
                escolhida = sugerir_traducao(traducao, valores)
            padrao = next(c.padrao for c in aba.colunas if c.nome == traducao.coluna)
            aceitos = {*traducao.opcoes, padrao}  # o padrão (ex.: "Não informado") já vale
            sem_traducao = sorted(
                {v for v in serie.dropna() if v not in aceitos and not escolhida.get(v)}
            )
            if sem_traducao:
                lista = ", ".join(f"'{v}'" for v in sem_traducao)
                problemas.append(f"Em **{traducao.titulo}**, diga o que significa: {lista}.")
            dados[traducao.coluna] = serie.map(lambda v, m=escolhida: m.get(v) or v)
        if aba.obrigatoria and dados.empty:
            escolha = "" if nome_folha == aba.titulo else f", escolhida para {aba.titulo},"
            problemas.append(f"A aba **{nome_folha}**{escolha} está vazia.")
        tabelas[aba.tabela] = dados.astype(object)
    ordens, itens = tabelas.get("ordens_servico"), tabelas.get("itens_os")
    if ordens is not None and itens is not None and ordens.empty and not itens.empty:
        problemas.append(
            "Há **Itens das OS**, mas nenhuma **Ordem de serviço**. Envie as duas, ou nenhuma "
            "se a loja não tem oficina."
        )
    return tabelas, problemas


def ler_planilha(arquivo) -> tuple[dict[str, pd.DataFrame], list[str]]:
    """Atalho: lê um arquivo e aplica o de-para sugerido, sem a conferência na tela."""
    folhas, problemas = ler_arquivos([arquivo])
    if problemas:
        return {}, problemas
    abas, colunas = sugerir_de_para(folhas)
    return aplicar_de_para(folhas, abas, colunas)


# ---- Banco ------------------------------------------------------------------------------
def montar_banco(tabelas: dict[str, pd.DataFrame]) -> duckdb.DuckDBPyConnection:
    """Banco DuckDB em memória com as tabelas brutas e todas as views de `src/sql/`."""
    con = duckdb.connect(":memory:")
    con.execute("CREATE SCHEMA bruto")
    con.execute("CREATE TABLE bruto.parametros AS SELECT ? AS ddd_padrao", [DDD_PADRAO])
    for nome, tabela in tabelas.items():
        con.register("entrada", tabela.astype(object))
        colunas = ", ".join(f'CAST("{c}" AS VARCHAR) AS "{c}"' for c in tabela.columns)
        con.execute(f"CREATE TABLE bruto.{nome} AS SELECT {colunas} FROM entrada")
        con.unregister("entrada")
    executar_sql(con, PASTA_SQL)
    return con


def conferir_banco(con: duckdb.DuckDBPyConnection) -> list[str]:
    """Problemas que só aparecem depois da limpeza (ex.: datas que não deu para entender)."""
    problemas = []
    meses = con.execute(
        "SELECT count(*) FROM analise.faturamento_mensal WHERE mes_completo"
    ).fetchone()[0]
    if meses < 2:
        problemas.append(
            "O painel compara o último mês com o anterior: envie vendas de pelo menos 2 meses "
            "completos (do dia 1 ao último dia)."
        )
    sem_data = con.execute("SELECT count(*) FROM limpo.vendas WHERE data IS NULL").fetchone()[0]
    if sem_data:
        problemas.append(
            f"{sem_data} linhas de **Vendas** têm uma data que não deu para entender. Use o "
            "formato dd/mm/aaaa."
        )
    return problemas
