# Comparar e Otimizar Estratégias — motor quantitativo v1

## Scope
Read-only private comparison by asset category, with no fixed capital amount or trades.
All 29 registered models remain identifiable, including legacy IA. An additional dynamic IA combines the ten highest aggregate position weights of two distinct base models chosen using six strictly previous realized monthly returns. Candidate configuration includes monthly, quarterly, annual and reset/retain. The primary base model configuration is predeclared monthly retain, not selected retrospectively. The dynamic IA trains on prior months only; incomplete periods are excluded from full-window ranking. Model configurations are deterministic. Historical research is not a prediction or certified investment result.

## Data and execution gates
Existing SQL research rankings support thirteen month-end dates (twelve return intervals), with current universe and retrospective data limitations. ETF rankings exist only for Sharpe; no synthetic substitutes for missing historical NAV, fees, distributions. Longer windows are rejected until full ranking history exists. Return factors use vendor-adjusted monthly prices and the matched raw IBOV index level. B3 daily history is insufficient for D+1 execution. Corporate actions and historical identity are not independently certified. Lookahead, survivorship, execution and total return audit badges remain Attention. No production publication flag.

## Trading and metrics
Normalized portfolio NAV 1, top-ten rank weights 10/55 to 1/55. Full reset sells existing positions and buys target portfolio after fees; retain keeps actual common position values and allocates net sale proceeds to entrants. No assumed terminal liquidation. Turnover is half the sum of buys and sells divided by pre-trade NAV, annualized including initial purchase. B3 estimated constant 0.03% per side; slippage selectable 0.05/0.10/0.15% per side. Rates are scenario assumptions, not historical tariffs validated for an individual ADTV tier.
Sources: https://www.b3.com.br/pt_br/produtos-e-servicos/tarifas/listados-a-vista-e-derivativos/renda-variavel/tarifas-de-acoes-e-fundos-de-investimento/a-vista/
and https://clientes.b3.com.br/w/nte-nova-tarifacao-de-equities.
Return after transaction costs is pre-tax. No fabricated tax calculation on adjusted price NAV. Brazilian stock exemption depends on monthly BRL sales, not a percentage; ETFs/FIIs do not share the stock exemption. Tax lots, realized gains/losses, distributions and actual BRL sales are required. Reference: https://www.gov.br/receitafederal/pt-br/assuntos/meu-imposto-de-renda/pagamento/renda-variavel/bolsa-de-valores-1/isencoes.
CAGR is compounded annual equivalent; risk statistics use monthly observations. Sharpe = annualized mean monthly excess / standard deviation of monthly excess. Jensen alpha = annualized intercept on matched excess returns vs IBOV. % CDI = accumulated strategy return / accumulated positive CDI return. Rolling win rates use complete observed windows only. Entry sensitivity restarts the portfolio for three months at each available date. Regime comparisons are associations, not causal estimates.

## Remaining gates
Daily execution prices, historical universe including delisted assets, point-in-time audited accounting data, complete corporate actions and fiscal lots, longer model rank coverage. Genuine independent validation and prospective frozen evaluation required. No strategy promotion on retrospective data. No new paid source or job.
