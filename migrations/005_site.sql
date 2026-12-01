-- Site vitrine: campos publicos do produto, foto pendente e bucket publico 'site' (so cardapio.json e fotos).
alter table fin_produtos add column if not exists categoria text, add column if not exists descricao text,
  add column if not exists foto_path text, add column if not exists no_site boolean not null default false,
  add column if not exists ordem int;
create table if not exists fin_fotos_pendentes (usuario_id uuid primary key references fin_usuarios(id) on delete cascade,
  path text not null, criado timestamptz not null default now());
alter table fin_fotos_pendentes enable row level security;
revoke all on fin_fotos_pendentes from anon, authenticated;
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('site','site',true, 5242880, array['image/jpeg','image/png','application/json'])
on conflict (id) do update set public = true, file_size_limit = 5242880,
  allowed_mime_types = array['image/jpeg','image/png','application/json'];
