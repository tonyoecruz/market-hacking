# SCOPE3 — Laboratório de estratégias (Brasil)

Status: planejado; não apresentar resultados reais até homologar os dados históricos. O botão "Analisar estratégias — 12 meses" será adicionado nas páginas Ações, FIIs e ETFs. A Estratégia IA v1 participa junto com os demais modelos.

## Protocolo pré-definido
- Definir universo brasileiro negociável na data inicial, incluindo ativos posteriormente encerrados, incorporados ou deslistados.
- Foto inicial no fechamento de 12 meses atrás (ou último pregão anterior). Só usar informações efetivamente divulgadas até aquela data; preservar versões e datas de publicação. Sem preencher lacunas com fundamentos de hoje.
- Aplicar cada estratégia na mesma data e universo elegível, guardar versão de código, critérios, exclusões, fontes, Top 10 e score/posição original.
- Carteira primária com peso ordinal fixo (11-rank)/55: 1º 10/55, 2º 9/55, ... 10º 1/55. Comparação auxiliar com pesos iguais 10%. Se menos de dez elegíveis, marcar estratégia não comparável.
- Executar aquisição simulada no pregão seguinte, sem olhar para preços futuros. Manter quantidades, registrar proventos, amortizações, desdobramentos, incorporações e deslistagens. Calcular valor mensal com retorno total (proventos reinvestidos conforme política declarada, sem dupla contagem), custos e regras idênticos; acumular geometricamente, não somar médias mensais.
- Mostrar dois experimentos separados: carteira original mantida por 12 meses (valida a escolha inicial), e carteiras com recomposição mensal usando apenas dados disponíveis na respectiva data (valida estratégia dinâmica).
- Usar índice de retorno total apropriado à classe, por exemplo IFIX para FIIs, Ibovespa para ações; ETF comparado dentro da classe com referência compatível. Não misturar benchmark de renda fixa e ações. Exibir também CDI como referência opcional.
- Para permanência: recalcular Top 10 na data final, peso original mantido = 100 × soma dos pesos iniciais ainda no Top 10. É estabilidade do ranking, não prova de lucro.
- Acerto ponderado anual: 100 × soma dos pesos iniciais dos ativos cujo retorno total individual no período supera o benchmark correspondente. Acerto mensal: mesma definição por mês com pesos vigentes no início do mês. Mostrar média dos 12 acertos mensais separadamente; nunca chamar permanência de acerto financeiro.
- Exibir ranking de estratégias por acerto ponderado anual, com retorno total, excesso de retorno, drawdown máximo, volatilidade mensal anualizada, permanência Top 10, cobertura e custo estimado em colunas distintas; empates por retorno excedente, depois drawdown menor. Sem falsa precisão nem garantia de retorno.
- Não usar métricas futuras para selecionar parâmetros; backtests adicionais walk-forward fora da amostra, análise de sensibilidade e comparação com carteira de pesos iguais. Registrar viés de sobrevivência, custos, datas, dados ausentes e limitações. Se faltarem séries/benchmark/dividendos/eventos ou identidade, resultado bloqueado e motivo explícito.

## Atividades
1. Inventariar cobertura histórica B3/CVM e fontes autorizadas para ETF; verificar licenças.
2. Construir snapshots point-in-time mensais, histórico de preços ajustados/retorno total e eventos corporativos. Registrar evidência e qualidade.
3. Versionar universo e motores por data, com testes de dados futuros e sobrevivência.
4. Implementar simulador de carteira inicial e recomposição mensal, métricas e testes sintéticos.
5. Integrar botão e painel de comparação nas três páginas; controle de acesso, cache e limites de execução.
6. Validar cada série real, benchmarks e cálculos independentes; publicar apenas resultados completos. Testar 12 meses e janelas adicionais.
7. Avaliar Estratégia IA v1 contra métodos clássicos e otimizar somente com amostras separadas. Não presumir superioridade.

## Auditoria e implementação 2026-12-14
- Produção: 1.409 registros B3 de 2026-12-08; 524 vínculos de identidade nessa mesma data. 446 fundamentos de ações e 1.448 de FIIs; 16 datas de referência no total (2025-12-31 a 2026-11-01). Nenhum payload com as chaves published_at, DT_RECEB ou data_entrega; a referência contábil não comprova divulgação.
- B3 COTAHIST: preços históricos brutos, não retorno total. Fonte oficial: https://www.b3.com.br/pt_br/market-data-e-indices/servicos-de-dados/market-data/historico/mercado-a-vista/cotacoes-historicas/ . Confirmar direitos de coleta e uso antes de expansão automatizada.
- Implementado em branch: simulador offline para treze snapshots/12 intervalos consecutivos, pesos ordinais e iguais, rebalanceamento, custo proporcional, retorno composto, acerto, permanência, drawdown de fechamento mensal e volatilidade. Não calcula ajustes corporativos; requer fatores de retorno total verificados. Ainda falta construção point-in-time, identidade histórica, benchmarks, custos reais, homologação e comparação de todas as estratégias.
- Botão inicial de auditoria em três páginas: consulta de cobertura autenticada, sem publicação de séries nem rankings fictícios. Não é ainda o botão de execução do backtest completo.
