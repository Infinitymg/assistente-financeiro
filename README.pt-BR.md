# Assistente financeiro no WhatsApp

Pra quem tem um pequeno negócio e não tem tempo de mexer em planilha. A pessoa manda **texto ou áudio**
e o assistente anota, resume e ajuda a precificar.

- "vendi 3 bolos por 90" → anota uma entrada
- "gastei 40 de farinha" → anota uma saída
- "como tô esse mês?" → entradas, saídas, quanto sobrou e onde mais gastou
- "o bolo custa 12 pra fazer, vendo a quanto pra sobrar 40%?" → calcula o preço
- Gasto da casa vai como "pessoal" e aparece separado, pra não bagunçar a conta do negócio.
- Toda conta é feita em código (`assistente/ferramentas.py`); a IA só repassa os números.
- **Encomendas e fiado:** "a Carla encomendou uma torta de 150 pra sábado e pagou 60" → sinal entra no caixa, o resto
  fica a receber. "quem tá me devendo?", "o que tenho pra entregar amanhã?", "a Carla pagou o resto".
- **Contas fixas:** luz, aluguel, DAS do MEI com dia de vencimento. "o que falta pagar esse mês?", "paguei a luz".
- **Meta do mês:** quanto falta e quanto precisa vender por dia. Resumo compara com o mesmo período do mês passado.
- **Ficha técnica:** custo real por unidade a partir de cada ingrediente. Quando um ingrediente sobe ("o leite condensado
  subiu pra 8,50"), recalcula o custo e a margem de todos os produtos que usam ele.
- **Busca:** "quanto gastei de leite condensado?", "quanto vendi no iFood?".
- **MEI:** acompanha o faturamento do ano contra o teto (R$ 81 mil em 2026, R$ 110 mil em 2027) e avisa quando passa de 80%.
- **Resposta pronta:** quando ela só anota algo, a confirmação é montada no código, sem chamar a IA de novo
  (metade do custo e nada de resposta quebrada). `RESPOSTA_RAPIDA=0` desliga.

## Pra rodar
1. Supabase: migrações `001_financeiro.sql` (24/11) e `002_encomendas_contas_meta.sql` (26/11) JÁ APLICADAS.
2. `.env`: usa o da pasta de cima. Acrescentar `NUMEROS_AUTORIZADOS=5534999990000` (quem pode usar).
   **Vazio = ninguém**, de propósito (protege a cota gratuita da IA).
3. Testar sem WhatsApp: duplo clique em `chat.bat` (conta de teste própria). Ele confere o `.env` e o Supabase
   antes de começar. Dentro dele: `/zerar` limpa a conta de teste, `/ajuda` mostra os comandos.
4. WhatsApp: `iniciar_servidor.bat` (porta 8001) + endereço https público + Meta, igual ao agendamento (ver `../STATUS.md`).
5. Testes offline: `python -m pytest` dentro desta pasta. Testes com a IA de verdade: siga o `ROTEIRO_TESTES.md`.

## Qual IA ele usa
- **Principal: Claude Haiku 5.5** (API da Anthropic). Precisa de `ANTHROPIC_API_KEY` no `.env` e crédito em console.anthropic.com
  (a assinatura Claude Pro NÃO inclui API). Defina um limite mensal de gasto no console.
- **Reserva: Groq.** Se o Claude falhar (sem crédito, fora do ar), ele usa o Groq sozinho e avisa no terminal.
- O `chat.bat` mostra, depois de cada resposta, o modelo usado, os tokens e o custo aproximado.
- Trocar: `PROVEDOR_IA=groq` no `.env` força só o Groq. `ANTHROPIC_MODEL` troca o modelo do Claude.
- Primeira vez: duplo clique em `instalar.bat` (instala a biblioteca `anthropic`).
- Áudio continua usando o Whisper do Groq (a Anthropic não transcreve áudio): `GROQ_API_KEY` é necessária.

## Limites do plano gratuito (Groq)
- Groq: limite por minuto/dia. Áudio usa o Whisper do Groq (também gratuito, com limite).
- Supabase gratuito pausa depois de ~7 dias sem uso.
- Áudio pode errar número: o assistente sempre confirma o valor que anotou.

## Quanto custa (Claude Haiku 5.5)
`python estimar_custo.py` faz a conta com o tamanho real do prompt. Resumo (26/11/2026, dólar ~R$ 5,30 com IOF):
- 20 mensagens por dia: uns **R$ 3 a 5 por mês**. 40 por dia: uns R$ 7 a 10.
- Crédito mínimo no console: US$ 5 (uns R$ 27), que dura uns 8 meses nesse ritmo. Conta nova pode ganhar US$ 5
  grátis ao verificar o telefone.
- Cache: as instruções e as ferramentas (~5 mil tokens) vão pro cache do Claude e saem a 10% do preço quando as
  mensagens vêm em sequência.
- Groq grátis continua de reserva. Nele vão só as ferramentas que combinam com a mensagem (o plano grátis aceita
  ~8 mil tokens por minuto). `GROQ_TODAS_FERRAMENTAS=1` manda todas.
