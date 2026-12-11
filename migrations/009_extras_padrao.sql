-- Gastos extras (gas, agua, energia) que ela sempre poe na ficha tecnica: guardado uma vez, entra sozinho.
alter table fin_usuarios add column if not exists extras_padrao_pct numeric;
