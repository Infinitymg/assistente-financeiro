-- Tabela de precos: produto pode ter so o preco de venda (custo fica pra depois).
alter table fin_produtos alter column custo_centavos drop not null;
