-- APLICADA no Supabase em 24/11/2026 (migracao "financeiro_fin_tabelas"). So cria tabelas novas com prefixo fin_.

create table if not exists public.fin_usuarios (
  id uuid primary key default gen_random_uuid(),
  telefone text not null unique,
  nome text,
  created_at timestamptz not null default now()
);

create table if not exists public.fin_movimentos (
  id bigint generated always as identity primary key,
  usuario_id uuid not null references public.fin_usuarios(id) on delete cascade,
  tipo text not null check (tipo in ('entrada', 'saida')),
  valor_centavos integer not null check (valor_centavos > 0),
  descricao text not null,
  categoria text,
  data date not null,
  apagado boolean not null default false,
  created_at timestamptz not null default now()
);
create index if not exists fin_movimentos_usuario_data_idx
  on public.fin_movimentos (usuario_id, data) where not apagado;

create table if not exists public.fin_produtos (
  id bigint generated always as identity primary key,
  usuario_id uuid not null references public.fin_usuarios(id) on delete cascade,
  nome text not null,
  nome_chave text not null,
  custo_centavos integer not null check (custo_centavos >= 0),
  preco_centavos integer check (preco_centavos >= 0),
  updated_at timestamptz not null default now(),
  unique (usuario_id, nome_chave)
);

create table if not exists public.fin_mensagens (
  id bigint generated always as identity primary key,
  usuario_id uuid not null references public.fin_usuarios(id) on delete cascade,
  conteudo jsonb not null,
  created_at timestamptz not null default now()
);
create index if not exists fin_mensagens_usuario_idx on public.fin_mensagens (usuario_id, id);

create table if not exists public.fin_mensagens_processadas (
  wamid text primary key,
  created_at timestamptz not null default now()
);

alter table public.fin_usuarios enable row level security;
alter table public.fin_movimentos enable row level security;
alter table public.fin_produtos enable row level security;
alter table public.fin_mensagens enable row level security;
alter table public.fin_mensagens_processadas enable row level security;
