-- APLICADA no Supabase em 26/11/2026 (migracao "seguranca_fechar_acesso_publico").
-- Os dois agentes usam so a chave secreta (service_role) no servidor. Ninguem de fora precisa ler nada:
-- tira toda permissao dos papeis publicos (anon = chave publica, authenticated = usuario logado).
-- O RLS continua ligado como segunda trava.
revoke all on all tables in schema public from anon, authenticated;
revoke all on all sequences in schema public from anon, authenticated;
revoke execute on all functions in schema public from anon, authenticated;
revoke execute on function public.rls_auto_enable() from public;
alter default privileges for role postgres in schema public revoke all on tables from anon, authenticated;
alter default privileges for role postgres in schema public revoke all on sequences from anon, authenticated;
alter default privileges for role postgres in schema public revoke execute on functions from anon, authenticated, public;
