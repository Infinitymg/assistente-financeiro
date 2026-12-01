-- APLICADA no Supabase em 26/11/2026 (migracao "financeiro_encomendas_contas_meta").
-- Encomendas/fiado (a receber), contas fixas, meta do mes, nome e ficha tecnica dos produtos.
-- So acrescenta: nao apaga nem muda nada que ja existe.

alter table public.fin_usuarios add column if not exists meta_mensal_centavos integer
  check (meta_mensal_centavos is null or meta_mensal_centavos > 0);

alter table public.fin_produtos add column if not exists receita jsonb;
alter table public.fin_produtos add column if not exists rendimento numeric;

create table if not exists public.fin_encomendas (
  id bigint generated always as identity primary key,
  usuario_id uuid not null references public.fin_usuarios(id) on delete cascade,
  cliente text not null,
  descricao text not null,
  valor_total_centavos integer not null check (valor_total_centavos > 0),
  recebido_centavos integer not null default 0 check (recebido_centavos >= 0),
  data_entrega date,
  status text not null default 'aberta' check (status in ('aberta', 'paga', 'cancelada')),
  created_at timestamptz not null default now(),
  check (recebido_centavos <= valor_total_centavos)
);
create index if not exists fin_encomendas_usuario_status_idx on public.fin_encomendas (usuario_id, status);

alter table public.fin_movimentos add column if not exists encomenda_id bigint
  references public.fin_encomendas(id) on delete set null;

create table if not exists public.fin_contas (
  id bigint generated always as identity primary key,
  usuario_id uuid not null references public.fin_usuarios(id) on delete cascade,
  nome text not null,
  nome_chave text not null,
  valor_centavos integer check (valor_centavos is null or valor_centavos > 0),
  dia_vencimento smallint not null check (dia_vencimento between 1 and 31),
  categoria text,
  ativa boolean not null default true,
  created_at timestamptz not null default now(),
  unique (usuario_id, nome_chave)
);

create table if not exists public.fin_contas_pagamentos (
  id bigint generated always as identity primary key,
  usuario_id uuid not null references public.fin_usuarios(id) on delete cascade,
  conta_id bigint not null references public.fin_contas(id) on delete cascade,
  competencia date not null,
  valor_centavos integer not null check (valor_centavos > 0),
  movimento_id bigint references public.fin_movimentos(id) on delete set null,
  created_at timestamptz not null default now(),
  unique (conta_id, competencia)
);

alter table public.fin_encomendas enable row level security;
alter table public.fin_contas enable row level security;
alter table public.fin_contas_pagamentos enable row level security;
