"""Seus dados: baixar a planilha modelo, preencher com os dados da loja e ver o painel com eles."""

import streamlit as st

from componentes import cabecalho, link_pagina, secao
from dados import CHAVE_ENVIADOS, banco_enviado
from formatacao import formatar_numero
from planilha import ABAS, conferir_banco, gerar_modelo, ler_planilha, montar_banco

cabecalho(
    "Seus dados",
    "Veja este mesmo painel com os dados da sua loja: baixe a planilha modelo, cole os dados "
    "exportados do seu sistema e envie.",
)
st.info(
    "Os dados enviados ficam só na memória desta aba do navegador: não são gravados em disco "
    "nem compartilhados com outros visitantes.",
    icon=":material/lock:",
)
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


# ---- 1. Baixar ----
secao("1. Baixe a planilha modelo")
st.download_button(
    "Baixar planilha modelo (.xlsx)",
    modelo(),
    file_name="modelo_motopecas.xlsx",
    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    icon=":material/download:",
    type="primary",
)

# ---- 2. Preencher ----
secao(
    "2. Preencha as abas",
    "A aba Instruções explica cada coluna, com um exemplo. Não precisa arrumar os dados antes: "
    "datas em formatos diferentes, telefones sem DDD (código de área), cadastros duplicados e "
    "preços zerados são corrigidos automaticamente.",
)
for aba in ABAS:
    st.markdown(f"- **{aba.titulo}**: {aba.descricao}")
st.caption(
    "Dicas: mantenha os nomes das abas e a primeira linha (cabeçalho) como estão; colunas a mais "
    "são ignoradas. Formate CPF e CNPJ como texto, senão o Excel apaga os zeros do começo."
)

# ---- 3. Enviar ----
secao("3. Envie a planilha preenchida")
arquivo = st.file_uploader("Planilha preenchida", type=["xlsx"], label_visibility="collapsed")

if arquivo is not None and st.session_state.get("arquivo_enviado") != arquivo.file_id:
    with st.spinner("Lendo e limpando os dados..."):
        tabelas, problemas = ler_planilha(arquivo)
        con = None
        if not problemas:
            con = montar_banco(tabelas)
            problemas = conferir_banco(con)
    if problemas:
        st.error("Não deu para montar o painel com esta planilha:", icon=":material/error:")
        st.markdown("\n".join(f"- {p}" for p in problemas))
    else:
        st.session_state[CHAVE_ENVIADOS] = con
        st.session_state["arquivo_enviado"] = arquivo.file_id
        st.session_state["nome_arquivo_enviado"] = arquivo.name
        st.rerun()  # roda de novo para o aviso do topo e esta página já mostrarem os dados novos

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
