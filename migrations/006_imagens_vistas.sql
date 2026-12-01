-- Nota/comprovante ja mandado antes (hash da imagem): evita anotar a mesma compra/Pix duas vezes.
create table if not exists fin_imagens_vistas (usuario_id uuid not null references fin_usuarios(id) on delete cascade,
  hash text not null, criado timestamptz not null default now(), primary key (usuario_id, hash));
alter table fin_imagens_vistas enable row level security;
revoke all on fin_imagens_vistas from anon, authenticated;
