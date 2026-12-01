-- 10_metricas_graficos.sql
-- Bases dos mapas de calor e da cascata do resultado.

-- Dias em que a loja abriu = dias com qualquer movimento (balcão ou oficina).
CREATE OR REPLACE VIEW analise.dias_abertos AS
SELECT data FROM analise.itens_vendidos
UNION  -- sem ALL: cada dia aparece uma vez só
SELECT data_abertura FROM analise.ordens_concluidas;


-- OS por mês e dia da semana (1 = segunda ... 7 = domingo). Usa a MÉDIA por dia aberto, e não a
-- soma, porque um mês pode ter 5 segundas e 4 terças.
CREATE OR REPLACE VIEW analise.oficina_dia_semana AS
WITH os_por_dia AS (
    SELECT data_abertura AS data, count(*) AS qtd_os
    FROM analise.ordens_concluidas
    GROUP BY 1
)
SELECT
    date_trunc('month', d.data)::DATE AS mes,
    isodow(d.data) AS dia_semana,
    count(*) AS dias_abertos,
    coalesce(sum(o.qtd_os), 0)::INTEGER AS qtd_os,
    coalesce(sum(o.qtd_os), 0) / count(*) AS media_os
FROM analise.dias_abertos AS d
LEFT JOIN os_por_dia AS o USING (data)
GROUP BY 1, 2
ORDER BY 1, 2;


-- Sazonalidade: receita por dia aberto de cada categoria em cada mês do ano, comparada com a
-- média da própria categoria (0 = na média; 0,30 = 30% acima). Dividir pelos dias abertos evita
-- que um mês incompleto, no começo ou no fim dos dados, pareça fraco.
CREATE OR REPLACE VIEW analise.sazonalidade_categoria AS
WITH dias_mes AS (
    SELECT month(data) AS mes_ano, count(*) AS dias FROM analise.dias_abertos GROUP BY 1
),
receita AS (
    SELECT categoria, month(data) AS mes_ano, sum(receita) AS receita
    FROM analise.itens_vendidos
    GROUP BY 1, 2
),
media AS (
    SELECT categoria, sum(receita) / (SELECT count(*) FROM analise.dias_abertos) AS por_dia
    FROM analise.itens_vendidos
    GROUP BY 1
)
SELECT
    m.categoria,
    d.mes_ano,
    coalesce(r.receita, 0) / d.dias AS receita_por_dia,
    (coalesce(r.receita, 0) / d.dias) / nullif(m.por_dia, 0) - 1 AS variacao
FROM media AS m
CROSS JOIN dias_mes AS d
LEFT JOIN receita AS r ON r.categoria = m.categoria AND r.mes_ano = d.mes_ano
ORDER BY m.categoria, d.mes_ano;


-- Cascata do resultado (últimos 12 meses): do preço cheio ao que sobra antes das despesas fixas
-- (salários, aluguel e impostos não estão no ERP). As taxas são premissas (ver 08).
CREATE OR REPLACE VIEW analise.cascata_resultado AS
WITH pecas AS (
    SELECT sum(i.receita) AS receita, sum(i.custo_total) AS custo
    FROM analise.itens_vendidos AS i
    CROSS JOIN analise.referencia AS r
    WHERE i.data > r.data_referencia - 365
),
mao AS (
    SELECT sum(o.valor_mao_obra) AS valor
    FROM analise.ordens_concluidas AS o
    CROSS JOIN analise.referencia AS r
    WHERE o.data_abertura > r.data_referencia - 365
),
descontos AS (
    SELECT sum(d.valor_desconto) AS valor
    FROM analise.pedidos_desconto AS d
    CROSS JOIN analise.referencia AS r
    WHERE d.data > r.data_referencia - 365
),
taxas AS (
    SELECT sum(custo_estimado) AS valor FROM analise.recebimentos
),
valores AS (
    SELECT
        coalesce(p.receita, 0) + coalesce(m.valor, 0) AS faturamento,
        coalesce(p.custo, 0) AS custo_pecas,
        coalesce(d.valor, 0) AS descontos,
        coalesce(t.valor, 0) AS taxas
    FROM pecas AS p, mao AS m, descontos AS d, taxas AS t
)
SELECT
    faturamento + descontos AS preco_cheio,
    descontos,
    faturamento,
    custo_pecas,
    faturamento - custo_pecas AS lucro_bruto,
    taxas,
    faturamento - custo_pecas - taxas AS sobra
FROM valores;
