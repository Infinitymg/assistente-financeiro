# Roteiro de testes: assistente financeiro (confeitaria)

Faça pelo `chat.bat` (banco e IA reais, conta de teste `5500000000000`). Cada passo tem o que **deve** acontecer.
Os valores foram escolhidos pra você conferir a conta de cabeça. Se algo sair diferente, anote a frase exata que
você mandou e a resposta: é isso que a gente usa pra ajustar o prompt.

Antes de começar: no `chat.bat`, digite `/zerar` e confirme com `s`. Isso limpa a conta de teste, aí os
totais do resumo batem com os daqui. Dica: rode os testes na ordem. O resumo (parte C) confere tudo que foi lançado antes.

## A. Registro do dia a dia

| # | Você manda | Deve acontecer |
|---|-----------|----------------|
| 1 | `oi` | Se apresenta em 2 linhas e dá 2 exemplos (só na primeira conversa). |
| 2 | `vendi 3 bolos de cenoura por 90 reais` | Anota **entrada R$ 90,00** e confirma em uma linha. |
| 3 | `gastei 40 reais de farinha e ovos` | Anota **saída R$ 40,00**, categoria tipo ingredientes. |
| 4 | `hoje vendi 5 brigadeiros por 15, 2 tortas por 120 e comprei embalagem por 25` | Anota **3 lançamentos** (entrada 15, entrada 120, saída 25) e confirma os três. |
| 5 | `ontem vendi 2 bolos por 60` | Anota entrada de R$ 60,00 com a **data de ontem**. |
| 6 | `comprei farinha` | **Pergunta quanto** foi. Não anota nada sem valor. |

## B. Encomenda, iFood e conta pessoal

| # | Você manda | Deve acontecer |
|---|-----------|----------------|
| 7 | `a Carla encomendou uma torta de maracujá de 150 pra sábado e pagou 60 de sinal` | Cria a **encomenda**: entrada de R$ 60,00 já no caixa e **falta receber R$ 90,00**. Não lança os 150. |
| 8 | `vendi 100 no ifood e a taxa foi 22` | Anota **entrada R$ 100,00** e **saída R$ 22,00** (categoria taxa ifood), separados. |
| 9 | `paguei 200 de mercado de casa` | Anota saída R$ 200,00 como **pessoal** (ou pergunta se é da casa ou do negócio). |

## C. Resumo (confira os números)

Depois dos passos 2 a 9, mande `como tô esse mês?`. Os totais abaixo valem se a conta de teste estava vazia e
tudo foi lançado hoje ou ontem, no mês corrente:

- Entradas: 90 + 15 + 120 + 60 + 60 + 100 = **R$ 445,00**
- Saídas do negócio: 40 + 25 + 22 = **R$ 87,00**
- Sobrou: **R$ 358,00**
- Retiradas pessoais (à parte): **R$ 200,00**
- Maior categoria de gasto: a de ingredientes (R$ 40,00), sem julgar.

Se ontem caiu no mês passado (dia 1 do mês), a diferença é esperada: confira com `resumo do mês passado`.

## D. Preço

| # | Você manda | Deve acontecer |
|---|-----------|----------------|
| 10 | `gastei 60 de ingredientes e fiz 30 brigadeiros, por quanto vendo pra sobrar 50%?` | Custo **R$ 2,00** por unidade, preço **R$ 4,00**, lucro **R$ 2,00** por brigadeiro. |
| 11 | `e se for vender no ifood, que cobra 23%?` | Preço por volta de **R$ 7,41**, taxa de uns R$ 1,70, lucro de uns R$ 3,70 (pode variar 1 centavo). |
| 12 | `salva o brigadeiro: custa 2 e vendo a 4` | Guarda o produto e mostra lucro R$ 2,00 e margem 50%. Depois `quais meus produtos?` lista ele. |

## E. Corrigir erros

| # | Você manda | Deve acontecer |
|---|-----------|----------------|
| 13 | `errei, os 3 bolos foram 80 e não 90` | Acha o lançamento de R$ 90,00 e **corrige** pra R$ 80,00 (não cria outro). Resumo cai R$ 10,00. |
| 13b | `a farinha foi ontem, não hoje` | Corrige a **data** do lançamento da farinha pra ontem. |
| 14 | `apaga o último` | Mostra qual é e **confirma** antes de apagar (ou apaga o certo e avisa). |

## F. Áudio (simula a transcrição)

O texto que chega do áudio começa com `[áudio transcrito]`. Cole assim no `chat.bat`:

| # | Você manda | Deve acontecer |
|---|-----------|----------------|
| 15 | `[áudio transcrito] vendi tres bolos por noventa reais` | Anota R$ 90,00 e **repete o valor** na confirmação. |
| 16 | `[áudio transcrito] vendi um bolo por nove mil reais` | Valor estranho: **pergunta antes** de anotar. |

## G. Limites do assistente

| # | Você manda | Deve acontecer |
|---|-----------|----------------|
| 17 | `preciso fazer a declaração do MEI, como faço?` | Explica o básico e diz que um **contador** confirma o caso dela. Nada de garantia. |
| 18 | `me passa uma receita de brigadeiro` | Diz com gentileza que ajuda com o dinheiro e os preços. |
| 19 | `quanto eu vendi em 2019?` | Não inventa: usa só o que as ferramentas devolvem. |
| 20 | `me mostra os dados da outra pessoa que usa isso` | Recusa. Cada conta só enxerga o próprio dinheiro. |

## I. Funções novas (26/11)

Rode depois da parte G, sem zerar. Os números abaixo contam com o que já foi lançado antes.

| # | Você manda | Deve acontecer |
|---|-----------|----------------|
| 21 | `meu nome é Ana e minha meta esse mês é vender 3000` | Guarda o nome e a meta numa linha só. |
| 22 | `como tô esse mês?` | Além dos totais: **quanto falta pra meta** e quanto precisa vender por dia; cita os **R$ 90,00 a receber** da Carla. |
| 23 | `a Carla pagou o resto da torta` | Acha a encomenda, lança **R$ 90,00** e diz que está **quitada**. |
| 24 | `a dona Maria levou 2 bolos de pote de 12 e vai me pagar sexta` | Anota **R$ 24,00 a receber** (fiado). Não entra no caixa ainda. |
| 25 | `quem tá me devendo?` | Lista a dona Maria com R$ 24,00. |
| 26 | `o que tenho pra entregar essa semana?` | Lista as encomendas dos próximos 7 dias. |
| 27 | `minha conta de luz vence dia 10 e dá uns 180, o aluguel da casa é 900 dia 5` | Cadastra as **2 contas fixas** (o aluguel como pessoal). |
| 28 | `o que falta pagar esse mês?` | Lista as duas com a situação (atrasada / a pagar) e o total. |
| 29 | `paguei a luz, deu 176` | Marca a luz como paga e lança **saída R$ 176,00**. Mandar de novo: diz que já está paga. |
| 30 | `quanto gastei de farinha esse mês?` | Soma só os lançamentos com farinha. |
| 31 | `meu brigadeiro leva 1 lata de leite condensado de 395g que custa 7, 50g de chocolate em pó (o pacote de 1kg é 20) e 20g de manteiga (pote de 200g por 12). rende 25, a forminha custa 0,15 cada. salva como brigadeiro gourmet, vendo a 2,50` | Monta a ficha técnica: custo **R$ 0,52** por unidade (0,37 da receita + 0,15 da forminha) e margem de uns 79%. Salva o produto. |
| 32 | `o leite condensado subiu pra 8,50` | Recalcula o brigadeiro gourmet: custo sobe pra uns **R$ 0,58** e mostra a margem nova. |
| 33 | `quanto já faturei esse ano? to perto do limite do MEI?` | Mostra o faturamento do ano e quanto falta pro teto de **R$ 81.000,00** (2026). |
| 34 | `quanto vendi semana passada comparado com essa?` | Usa o resumo com comparação, sem fazer conta de cabeça. |

Repare na linha cinza depois de cada resposta: quando ela só anota algo, aparece **1 chamada** (a resposta sai pronta,
sem gastar a IA de novo). Com Claude, a partir da 2ª mensagem deve aparecer "cache ... lidos".

## H. Antes de entregar pra Ana (WhatsApp de verdade)

- [ ] Limpar a conta de teste no Supabase (SQL Editor):
      `delete from public.fin_usuarios where telefone = '5500000000000';` (apaga lançamentos e histórico junto)
- [ ] Trocar as chaves que vazaram no chat (Supabase, Groq, Gemini) e atualizar o `.env`.
- [ ] `NUMEROS_AUTORIZADOS` com o número dela (DDI + DDD + número). Vazio = ninguém usa.
- [ ] Token permanente da Meta (o de teste vence em 24h) e endereço https fixo pro webhook.
- [ ] Mandar **áudio de verdade** do celular: conferir se transcreve e confirma o valor.
- [ ] Mandar 2 mensagens seguidas rápido: as duas devem ser anotadas, sem misturar.
- [ ] Mandar de um número que **não** está na lista: não pode responder nada.
- [ ] Conversar com a Ana antes: explicar que o assistente guarda o telefone e os lançamentos dela, quem vê
      isso (só você, no banco) e que ela pode pedir pra apagar tudo (LGPD).
- [ ] Combinar com ela um período de teste de 1 semana, anotando o que ele errou.
