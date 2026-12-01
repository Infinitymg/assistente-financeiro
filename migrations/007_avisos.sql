-- Avisos automaticos (resumo da semana, encomenda de amanha, conta vencendo). Chave unica = nunca manda 2 vezes.
-- Fora da janela de 24h do WhatsApp o aviso fica pendente e vai junto da proxima resposta.
alter table fin_usuarios add column if not exists ultima_msg_em timestamptz,
  add column if not exists avisos_ativos boolean not null default true;
create table if not exists fin_avisos (id bigint generated always as identity primary key,
  usuario_id uuid not null references fin_usuarios(id) on delete cascade, chave text not null, texto text not null,
  criado timestamptz not null default now(), entregue boolean not null default false, unique (usuario_id, chave));
alter table fin_avisos enable row level security;
revoke all on fin_avisos from anon, authenticated;
