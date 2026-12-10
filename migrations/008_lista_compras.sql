-- Lista de compras: o que acabou e precisa comprar. Comprou = sai da lista (nao guarda historico).
create table if not exists fin_lista_compras (id bigint generated always as identity primary key,
  usuario_id uuid not null references fin_usuarios(id) on delete cascade,
  nome text not null check (char_length(nome) <= 60),
  chave text not null,
  quantidade text check (quantidade is null or char_length(quantidade) <= 30),
  criado timestamptz not null default now(),
  unique (usuario_id, chave));
alter table fin_lista_compras enable row level security;
revoke all on fin_lista_compras from anon, authenticated;
