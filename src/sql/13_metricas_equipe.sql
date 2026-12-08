-- 13_metricas_equipe.sql
-- Bases da página Equipe: quem trabalhou na loja e, para cada venda do balcão e cada OS, quem
-- atendeu. Os indicadores usam as MESMAS views das outras páginas (pedidos_desconto,
-- itens_vendidos, ordens_concluidas, orcamentos_os, os_venda_casada), só separados por pessoa:
-- somando as pessoas, chega-se ao total da loja. As contas por período e por mês trabalhado
-- ficam em src/equipe.py (o período é escolhido na tela).

-- Quem trabalhou na loja. Vem da planilha de RH (funcionarios.csv). Sem ela (dados enviados
-- pelo visitante), a equipe é estimada pelo movimento: admissão = primeira venda ou OS;
-- desligamento = última, se faz mais de 30 dias que a pessoa não aparece.
CREATE OR REPLACE VIEW analise.equipe AS
WITH tem_cadastro AS (SELECT count(*) > 0 AS sim FROM limpo.funcionarios),
movimento AS (
    SELECT
        id_vendedor AS id_funcionario,
        -- código numérico vira "Atendente 7"; um nome digitado no ERP fica como está
        CASE WHEN regexp_matches(id_vendedor, '^\d+$') THEN 'Atendente ' || id_vendedor
             ELSE id_vendedor END AS nome,
        'Atendente' AS funcao,
        min(data) AS primeira,
        max(data) AS ultima
    FROM limpo.vendas
    WHERE id_vendedor IS NOT NULL
    GROUP BY id_vendedor
    UNION ALL
    SELECT mecanico, mecanico, 'Mecânico', min(data_abertura), max(data_abertura)
    FROM limpo.ordens_servico
    WHERE mecanico IS NOT NULL
    GROUP BY mecanico
)
SELECT id_funcionario, nome, funcao, data_admissao, data_desligamento, TRUE AS do_cadastro
FROM limpo.funcionarios
UNION ALL
SELECT
    m.id_funcionario,
    m.nome,
    m.funcao,
    m.primeira,
    CASE WHEN m.ultima < r.data_referencia - 30 THEN m.ultima END,
    FALSE
FROM movimento AS m
CROSS JOIN analise.referencia AS r
WHERE NOT (SELECT sim FROM tem_cadastro);


-- Um pedido do balcão por linha, com o atendente. Receita e desconto de pedidos_desconto (os
-- mesmos do cartão "Desconto sem critério"); custo de itens_vendidos (o mesmo da margem).
-- Pedido sem atendente ou com um código fora do cadastro aparece como "Não identificado",
-- para a soma das pessoas continuar batendo com o total.
CREATE OR REPLACE VIEW analise.vendas_atendente AS
WITH vendedor AS (  -- um pedido tem um atendente; max() só escolhe o valor (é o mesmo)
    SELECT numero_pedido, max(id_vendedor) AS id_vendedor
    FROM limpo.vendas
    GROUP BY numero_pedido
),
custo AS (
    SELECT numero_documento AS numero_pedido, sum(custo_total) AS custo, count(*) AS itens
    FROM analise.itens_vendidos
    WHERE origem = 'Balcão'
    GROUP BY 1
)
SELECT
    d.numero_pedido,
    d.data,
    coalesce(e.nome, 'Não identificado') AS atendente,
    d.receita,
    c.custo,
    c.itens,  -- produtos diferentes no pedido (2 litros do mesmo óleo = 1 item)
    d.desconto_pct,
    d.valor_desconto,
    d.id_cliente IS NOT NULL AS cliente_identificado
FROM analise.pedidos_desconto AS d
JOIN vendedor AS v USING (numero_pedido)
JOIN custo AS c USING (numero_pedido)
LEFT JOIN analise.equipe AS e ON e.id_funcionario = v.id_vendedor AND e.funcao = 'Atendente';


-- Serviços que voltam por natureza (troca periódica): repetir em 30 dias não é retrabalho.
-- O motoboy troca o óleo a cada ~30 dias; contar isso como retrabalho seria um falso alarme.
CREATE OR REPLACE VIEW analise.servicos_periodicos AS
SELECT * FROM (VALUES ('Troca de óleo'), ('Revisão geral')) AS t(servico);


-- Uma linha por OS concluída, com tudo o que a página Equipe compara entre mecânicos.
--   voltou: o mesmo cliente trouxe a mesma moto (placa) para o mesmo serviço em até 30 dias.
--           Conta para o mecânico da OS ORIGINAL. Só vale para serviços não periódicos e OS
--           com mais de 30 dias (as mais novas ainda podem voltar): fora disso, fica vazio.
--   levou_item: venda casada (de os_venda_casada); vazio se o serviço não tem peça combinada.
--   conta_prazo: entra no prazo médio (a troca de óleo fica de fora, como em oficina_prazo).
CREATE OR REPLACE VIEW analise.os_mecanico AS
SELECT
    o.numero_os,
    o.data_abertura,
    o.mecanico,
    o.servico,
    o.valor_mao_obra,
    o.valor_pecas,
    o.dias_na_oficina,
    o.servico <> 'Troca de óleo' AS conta_prazo,
    c.levou_item,
    CASE
        WHEN o.servico IN (SELECT servico FROM analise.servicos_periodicos) THEN NULL
        WHEN o.data_abertura > r.data_referencia - 30 THEN NULL
        ELSE EXISTS (
            SELECT 1
            FROM analise.ordens_concluidas AS volta
            WHERE volta.placa = o.placa
              AND volta.id_cliente IS NOT DISTINCT FROM o.id_cliente
              AND volta.servico = o.servico
              AND volta.data_abertura > o.data_abertura
              AND volta.data_abertura <= o.data_abertura + 30
        )
    END AS voltou
FROM analise.ordens_concluidas AS o
CROSS JOIN analise.referencia AS r
LEFT JOIN analise.os_venda_casada AS c USING (numero_os);
