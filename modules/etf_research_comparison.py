"""Exploratory domestic equity ETF comparison; no verified total return."""
from pathlib import Path
from sqlalchemy import text
from modules.fii_research_comparison import summarize
SQL=Path(__file__).resolve().parents[1]/"database/sql/etf_research_comparison.sql"
LIMITATIONS=[
    "Universo retrospectivo de doze ETFs de ações brasileiras classificados pela B3; não inclui EUA, cripto, renda fixa ou outras classes.",
    "Sharpe usa retorno de doze meses anteriores e volatilidade de doze retornos mensais anualizada; parâmetro fixo de 13,75% do motor legado, não taxa histórica.",
    "CDI de comparação usa observações oficiais disponíveis. Série ajustada da Bolsai ainda não homologada como retorno total; sem custos ou impostos.",
    "Apenas carteira com dez ativos e treze datas completas é exibida. Classificação histórica e universo sobrevivente ainda não reconciliados."
]
def load(engine):
    with engine.begin() as c:
        c.execute(text("SET LOCAL statement_timeout = '25s'"))
        c.execute(text("SET LOCAL jit = off"))
        c.execute(text("SET LOCAL enable_nestloop = off"))
        rows=c.execute(text(SQL.read_text(encoding="utf-8"))).mappings().all()
    result=summarize(rows,("sharpe",),LIMITATIONS)
    result["blocked"].update(boglehead="Taxas e patrimônio histórico com disponibilidade comprovada ausentes.",
        momentum="Patrimônio histórico com disponibilidade comprovada ausente.",
        renda_etf="Nenhum pagamento registrado nos ETFs brasileiros cobertos; universo de distribuição insuficiente.",
        estrategia_ia="Taxas, patrimônio, alavancagem e classificação histórica não verificados.")
    return result
