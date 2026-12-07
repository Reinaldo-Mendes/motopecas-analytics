"""Seus dados: baixar a planilha modelo, preencher com os dados da loja e ver o painel com eles."""

import hmac

import duckdb
import pandas as pd
import streamlit as st

from componentes import cabecalho, link_pagina, secao
from dados import CHAVE_ENVIADOS, banco_enviado
from formatacao import formatar_numero
from planilha import (
    ABAS,
    TRADUCOES,
    aplicar_de_para,
    conferir_banco,
    gerar_modelo,
    ler_arquivos,
    montar_banco,
    sugerir_abas,
    sugerir_colunas,
    sugerir_traducao,
    valores_a_traduzir,
)

NENHUMA = "— nenhuma —"

cabecalho(
    "Seus dados",
    "Veja este mesmo painel com os dados da sua loja: envie os arquivos exportados do seu "
    "sistema e confira as colunas.",
)
st.info(
    "**Para onde vão os arquivos:** são enviados ao servidor que hospeda este painel "
    "(Streamlit Community Cloud, um serviço de terceiros) e processados na memória durante a "
    "sua sessão. Não são gravados em disco nem compartilhados com outros visitantes, e são "
    "descartados quando a sessão termina.\n\n"
    "**Envie sem dados pessoais:** as análises só precisam do código do cliente. Apague as "
    "colunas de nome, telefone, CPF e e-mail antes de enviar; nas listas, cada cliente aparece "
    "como “Cliente” + o código.",
    icon=":material/lock:",
)


def senha_da_pagina() -> str | None:
    """Senha em `st.secrets` (Streamlit Cloud > Settings > Secrets). Sem ela, a página é aberta."""
    try:
        return st.secrets.get("senha_seus_dados")
    except Exception:  # sem arquivo secrets.toml (rodando local): o Streamlit lança um erro
        return None


senha = senha_da_pagina()
if senha and not st.session_state.get("seus_dados_liberado"):
    st.markdown("O envio de dados é liberado para lojas que já conversaram comigo. Peça a senha.")
    digitada = st.text_input("Senha de acesso", type="password")
    if digitada:
        # compare_digest compara em tempo constante (não revela quantas letras acertou)
        if hmac.compare_digest(digitada.encode(), str(senha).encode()):
            st.session_state["seus_dados_liberado"] = True
            st.rerun()
        st.error("Senha incorreta.", icon=":material/error:")
    st.stop()


st.warning(
    "**Navegue pelo menu do painel.** Recarregar a página (F5) ou fechar a aba apaga os dados "
    "enviados, e o painel volta à demonstração. Uma aba nova também começa na demonstração. "
    "Para ver de novo, envie a planilha outra vez.",
    icon=":material/refresh:",
)


@st.cache_data
def modelo() -> bytes:
    """A planilha modelo é sempre a mesma: gera uma vez só."""
    return gerar_modelo()


# ---- 1. Preparar os dados ----
secao(
    "1. Separe os dados",
    "Dois caminhos: envie os arquivos como saíram do sistema da loja (um .xlsx com várias abas "
    "ou um .csv por tabela), ou preencha a planilha modelo.",
)
for aba in ABAS:
    st.markdown(f"- **{aba.titulo}**: {aba.descricao}")
st.download_button(
    "Baixar planilha modelo (.xlsx)",
    modelo(),
    file_name="modelo_motopecas.xlsx",
    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    icon=":material/download:",
)
st.caption(
    "Não precisa arrumar os dados antes: datas em formatos diferentes, telefones sem DDD "
    "(código de área), cadastros duplicados e preços zerados são corrigidos automaticamente. "
    "Na planilha modelo, a aba Instruções explica cada coluna."
)

# ---- 2. Enviar ----
secao("2. Envie os arquivos")
arquivos = st.file_uploader(
    "Arquivos", type=["xlsx", "csv"], accept_multiple_files=True, label_visibility="collapsed"
)
assinatura = tuple(a.file_id for a in arquivos)


def folhas_enviadas() -> tuple[dict, list[str]]:
    """Lê os arquivos uma vez só por envio: cada toque na tela roda a página de novo."""
    guardado = st.session_state.get("folhas_enviadas")
    if guardado is None or guardado[0] != assinatura:
        with st.spinner("Lendo os arquivos..."):
            guardado = (assinatura, *ler_arquivos(arquivos))
        st.session_state["folhas_enviadas"] = guardado
    return guardado[1], guardado[2]


def valor_escolhido(chave: str, sugestao: str | None) -> str | None:
    """O que está na caixa de seleção (ou a sugestão, antes de a caixa existir)."""
    escolha = st.session_state.get(chave, sugestao or NENHUMA)
    return None if escolha == NENHUMA else escolha


def caixa(rotulo: str, opcoes: list[str], chave: str, sugestao: str | None, ajuda: str) -> None:
    """Caixa de seleção com 'nenhuma' no topo, começando na sugestão."""
    opcoes = [NENHUMA, *opcoes]
    inicial = sugestao if sugestao in opcoes else NENHUMA
    st.selectbox(rotulo, opcoes, index=opcoes.index(inicial), key=chave, help=ajuda)


def conferir_de_para(folhas: dict) -> None:
    """Passo 3: mostra o de-para sugerido para a pessoa conferir, e monta o painel."""
    secao(
        "3. Confira as ligações",
        "Ligamos cada coluna do painel à coluna do seu arquivo com o nome mais parecido. "
        "Confira e corrija o que estiver errado. * = obrigatória.",
    )
    sufixo = str(abs(hash(assinatura)))  # chaves novas a cada envio: sugestões novas
    abas_sugeridas = sugerir_abas(folhas)
    abas, colunas, traducoes = {}, {}, {}
    for aba in ABAS:
        chave_aba = f"aba_{aba.tabela}_{sufixo}"
        caixa(
            f"{aba.titulo}{' *' if aba.obrigatoria else ''}",
            list(folhas),
            chave_aba,
            abas_sugeridas[aba.tabela],
            f"Qual aba ou arquivo tem: {aba.descricao[0].lower()}{aba.descricao[1:]}",
        )
        nome = valor_escolhido(chave_aba, abas_sugeridas[aba.tabela])
        abas[aba.tabela] = nome
        if nome is None:
            continue
        folha = folhas[nome]
        sugeridas = sugerir_colunas(aba, list(folha.columns))
        chaves = {c.nome: f"col_{aba.tabela}_{c.nome}_{nome}_{sufixo}" for c in aba.colunas}
        ligacao = {c: valor_escolhido(chaves[c], sugeridas[c]) for c in chaves}
        faltam = [c.nome for c in aba.colunas if c.obrigatoria and not ligacao[c.nome]]
        ligadas = sum(v is not None for v in ligacao.values())
        resumo = f"{ligadas} de {len(aba.colunas)} ligadas"
        if faltam:
            resumo += f" · falta: {', '.join(faltam)}"
        with st.expander(f"Colunas de {aba.titulo}: {resumo}", expanded=bool(faltam)):
            for col in aba.colunas:
                ajuda = col.descricao
                if not col.obrigatoria and col.padrao:
                    ajuda += f". Sem coluna ligada, vale: {col.padrao}"
                caixa(
                    f"{col.nome}{' *' if col.obrigatoria else ''}",
                    list(folha.columns),
                    chaves[col.nome],
                    sugeridas[col.nome],
                    ajuda,
                )
            ligacao = {c: valor_escolhido(chaves[c], sugeridas[c]) for c in chaves}
            previa = {c: folha[o].head(3).tolist() for c, o in ligacao.items() if o}
            if previa:
                st.caption("Primeiras linhas, já com os nomes do painel:")
                st.dataframe(pd.DataFrame(previa).fillna("").astype(str), hide_index=True)
        colunas[aba.tabela] = ligacao
        for traducao in TRADUCOES:
            origem = ligacao.get(traducao.coluna) if traducao.tabela == aba.tabela else None
            if origem:
                traducoes[traducao.chave] = conferir_traducao(traducao, folha[origem], sufixo)

    if st.button("Montar o painel com estes dados", type="primary", icon=":material/play_arrow:"):
        montar(folhas, abas, colunas, traducoes)


def conferir_traducao(traducao, serie: pd.Series, sufixo: str) -> dict[str, str | None]:
    """Valores escritos de outro jeito (ex.: "Finalizada"): a pessoa confirma o que significam."""
    valores = valores_a_traduzir(traducao, serie)
    if not valores:
        return {}
    sugeridos = sugerir_traducao(traducao, [v for v, _ in valores])
    chaves = {v: f"valor_{traducao.chave}_{v}_{sufixo}" for v, _ in valores}
    escolhidos = {v: valor_escolhido(chaves[v], sugeridos[v]) for v in chaves}
    faltam = [v for v, o in escolhidos.items() if not o]
    resumo = f"{len(valores) - len(faltam)} de {len(valores)} valores traduzidos"
    if faltam:
        resumo += f" · falta: {', '.join(faltam)}"
    with st.expander(f"{traducao.titulo}: {resumo}", expanded=bool(faltam)):
        st.caption(
            f"O painel usa: {', '.join(traducao.opcoes)}. Diga o que cada valor do seu arquivo "
            "significa."
        )
        for valor, qtd in valores:
            caixa(
                f"{valor} ({formatar_numero(qtd)} linhas)",
                list(traducao.opcoes),
                chaves[valor],
                sugeridos[valor],
                f"Valor encontrado na coluna de {traducao.titulo.lower()}.",
            )
    return {v: valor_escolhido(chaves[v], sugeridos[v]) for v in chaves}


def montar(folhas: dict, abas: dict, colunas: dict, traducoes: dict) -> None:
    """Aplica o de-para, limpa, calcula e guarda o banco na sessão."""
    with st.spinner("Limpando os dados e calculando as métricas..."):
        tabelas, problemas = aplicar_de_para(folhas, abas, colunas, traducoes)
        con = None
        if not problemas:
            try:
                con = montar_banco(tabelas)
                problemas = conferir_banco(con)
            except duckdb.Error as erro:  # ex.: letras numa coluna que deveria ser número
                problemas = [
                    "Algum valor não está no formato esperado (por exemplo, letras numa coluna "
                    "de número ou de código). Confira as ligações acima. Detalhe técnico: "
                    f"`{str(erro).splitlines()[0][:200]}`"
                ]
    if problemas:
        st.error("Ainda não deu para montar o painel:", icon=":material/error:")
        st.markdown("\n".join(f"- {p}" for p in problemas))
        return
    st.session_state[CHAVE_ENVIADOS] = con
    st.session_state["arquivo_enviado"] = assinatura
    st.session_state["nome_arquivo_enviado"] = ", ".join(a.name for a in arquivos)
    st.rerun()  # roda de novo para o aviso do topo e esta página já mostrarem os dados novos


if arquivos and st.session_state.get("arquivo_enviado") != assinatura:
    folhas, problemas = folhas_enviadas()
    if problemas:
        st.error("Problema com os arquivos:", icon=":material/error:")
        st.markdown("\n".join(f"- {p}" for p in problemas))
    if folhas:
        conferir_de_para(folhas)

con = banco_enviado()
if con is not None:
    st.success(
        f"Painel montado com **{st.session_state.get('nome_arquivo_enviado', 'a sua planilha')}**.",
        icon=":material/check_circle:",
    )
    linhas = {
        aba.titulo: con.execute(f"SELECT count(*) FROM bruto.{aba.tabela}").fetchone()[0]
        for aba in ABAS
    }
    col1, col2 = st.columns(2)
    col1.metric("Linhas recebidas", formatar_numero(sum(linhas.values())), border=True)
    correcoes = con.execute("SELECT sum(quantidade) FROM analise.qualidade_dados").fetchone()[0]
    col2.metric(
        "Problemas corrigidos",
        formatar_numero(correcoes or 0),
        border=True,
        help="Detalhes em Visão geral > Qualidade dos dados recebidos do sistema.",
    )
    st.markdown("Agora é só navegar pelo menu. Por onde começar:")
    link_pagina("visao_geral", "Resumo do negócio e o que fazer esta semana")
    link_pagina("estoque", "Dinheiro parado e o que comprar")
    link_pagina("clientes", "Clientes que estão sumindo")
