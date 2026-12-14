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

## Reconstrução experimental de 2026-12-14 (run 49342927470)
- Fonte CVM aberta: ITR/DFP 2025–2026: 5.055 linhas de metadados com datas de entrega; DFP 2024 incluído para base TTM. FII 2025/26: 27.280 informes gerais, 27.262 correspondências exatas com complemento; 18 lacunas/conflitos preservados.
- Treze cortes no dia 13 de dezembro/2025 a dezembro/2026, evitando considerar entregas intradiárias do dia atual. Evidência: docs/evidence/cvm_history_20261214.json. Dados agregados de pesquisa, não linhas persistidas em produção.
- Ações: primeiro corte 462 companhias, 273 com lucro/patrimônio reconciliados; último 475 companhias, 280 com lucro/patrimônio reconciliados. 251 últimas demonstrações bloqueadas no último corte por ausência/conflito de corpo contábil; nem todas as entidades são negociáveis.
- FIIs: primeiro corte 1.250 entidades, 1.210 com PL/VP/cotas positivos; último 1.574 entidades, 1.516 com três campos positivos. Não comprova conciliação PL/cotas, nem listagem, liquidez ou retorno total.
- Código seleciona versão entregue até o corte, sem substituir por revisão posterior. O acervo atual pode omitir versões antigas; nenhuma versão ausente é reconstruída por aproximação.
- Status: reconstrução de fundamentos em ambiente de pesquisa testada; persistência privada de histórico, universo negociável histórico, share-count por espécie, validação contábil adicional, preços, proventos, ETFs e benchmarks continuam pendentes.
- Licenças: CVM ITR/DFP/FII ODbL; B3 portal de cotações históricas/hub restringe coleta automatizada (consultar termos específicos antes de usar arquivos). BRAPI grátis limita histórico a 3 meses. Dados B3 oferece plano pessoal para backtests, mas veda redistribuição e produto sobre sua base sem contrato empresarial. Não utilizar essas bases para disponibilização no SCOPE3 multiusuário sem autorização. Referências: https://brapi.dev/pricing ; https://dadosb3.com/termos ; https://www.b3.com.br/pt_br/dados/hub-de-dados-publicos/ .
- A análise anual ainda bloqueada. Não atribuir percentual de acerto a nenhuma estratégia com dados incompletos.

## Entrega de persistência privada
- Candidato SQL aditivo: history_research_batches/history_research_rows, RLS, sem acesso anon/authenticated/service_role, sem alterar tabelas públicas.
- Coleta real em CI: https://github.com/tonyoecruz/market-hacking/actions/runs/49376624160 : CVM 18.511 registros, 13 cortes, 17.832 conciliações PL/cotas/VP dentro de tolerância de 0,1% ou R$0,01; 11.180.163 bytes serializados. BCB SGS 12: 248 taxas de 15/12/2025 a 11/12/2026; CDI composto bruto 14,04211685% no intervalo. CDI é referência complementar, não IFIX/Ibovespa.
- Importação por batch fixo e transação atômica, reprodução não sobrescreve, limites de memória/tamanho e desligado por padrão. Dados de ações e ETFs ainda não persistidos como fotografias históricas.
- Referências: https://dados.cvm.gov.br/dataset/fii-doc-inf_mensal (ODbL); https://api.bcb.gov.br/dados/serie/bcdata.sgs.12/dados ; https://dados.cvm.gov.br/dataset/fie-doc-balancete (FIIM, patrimonial, não preço negociado).
- A comparação das estratégias ainda não tem fonte de mercado autorizada e validada. O relatório de prontidão permanece bloqueado até essa etapa.

## Persistência ações e fundos de índice
- PR 14: 29 modelos conectados ao simulador de pesquisa; sem resultados reais publicados.
- Coleta CVM: 6.060 registros de companhias, 13 cortes, 3.692 balanço/lucro VALID; documentos usados e datas de entrega conservadoras preservados. Evidência: https://github.com/tonyoecruz/market-hacking/actions/runs/49387934781 . Não comprova LPA/VPA, universo negociável ou retorno de mercado.
- CVM FIE/DOC/BALANCETE: 2.415 observações mensais, 250 entidades FIIM e 12 competências; 1 conflito excluído. Evidência: https://github.com/tonyoecruz/market-hacking/actions/runs/49388426654 . Fonte https://dados.cvm.gov.br/dataset/fie-doc-balancete. Balancete não contém versão nem data de entrega/ID de documento; catálogo de entregas possui ID e horário, mas não prova que o corpo revisado atual corresponde à versão histórica. Persistir separadamente como retrospectivo, nunca usar para seleção histórica sem validação adicional.
- Guardas de memória: ações 300 MB livres (probe ~242 MiB), FIIM 150 MB livres; não elevar plano Render. Importação aditiva e idempotente, nenhuma publicação.
- Fontes adicionais pesquisadas: https://datacedar.com/terms (pesquisa interna, vedação de replicação/redistribuição); https://mostlyright.md/datasets/brazilian-stocks-b3-prices-and-cvm-fundamentals-since-2010 (preços ajustados e eventos, direitos derivados da B3 não comprovados para o SCOPE3). BCB SGS 7 oferece índice Bovespa como candidato de referência, conferir condições de uso do dado de terceiro. Nenhuma série de mercado completa autorizada validada para as três classes.
