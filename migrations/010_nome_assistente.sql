-- Nome que a dona deu pro assistente (a Ana chama o dela de Juquinha). Vazio = sem nome; so entra no prompt dela.
alter table fin_usuarios add column if not exists nome_assistente text;
