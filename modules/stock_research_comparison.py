"""Owner-only experimental stock comparison with retrospective inputs."""
from pathlib import Path
from datetime import datetime, timezone
from modules.quant_provenance import evidence_manifest,digest
from sqlalchemy import text
from modules.fii_research_comparison import summarize
from routes.engines.historical_strategy_runner import registry

SQL=Path(__file__).resolve().parents[1]/"database/sql/stock_research_comparison.sql"
MODELS=("planilha:graham","planilha:greenblatt","planilha:magic",
        "teorico:bazin","teorico:dividendos","teorico:gordon","teorico:graham",
        "teorico:greenblatt","teorico:rentabilidade","teorico:small_caps","teorico:valor",
        "planilha:magic_lucros","planilha:baratas","planilha:solidas","planilha:mix","planilha:dividendos","teorico:crescimento","estrategia_ia")
LIMITATIONS=[
    "Pesquisa experimental: universo retrospectivo e vínculos de ações ainda candidatos, não verificados por classe histórica.",
    "Fundamentos históricos do fornecedor podem refletir revisões posteriores; referência com defasagem de 45/90 dias e entrega CVM corroborada, não valida o conteúdo original.",
    "P/L, P/VP e valor de mercado recalculados com preço anterior; demais múltiplos do trimestre do fornecedor. Setor financeiro aproximado pelo layout CVM.",
    "Proventos pagos anteriormente sem ajuste, preço de sinal do mês anterior; não há retorno total homologado, custos nem impostos.",
    "Mesmos pesos decrescentes para dez selecionados. CDI bruto das observações disponíveis; calendário independente não reconciliado.",
    "CAGR recalculado de valores do mesmo trimestre cinco anos antes, não do CAGR atual do fornecedor. Queda da máxima derivada de fechamentos ajustados diários; dados retrospectivos.",
    "IA: réplica experimental dos pilares originais com campos completos, layout não financeiro CVM e pesos fixos; não é previsão nem teste fora da amostra."
]
def load(engine):
    with engine.begin() as conn:
        conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
        conn.execute(text("SET LOCAL statement_timeout = '25s'"))
        conn.execute(text("SET LOCAL jit = off"))
        conn.execute(text("SET LOCAL enable_nestloop = off"))
        rows=conn.execute(text(SQL.read_text(encoding="utf-8"))).mappings().all()
        manifest=evidence_manifest(conn)
    result=summarize(rows,MODELS,LIMITATIONS)
    result["provenance"]={"captured_at":datetime.now(timezone.utc).isoformat(),
        "upstream_manifest":manifest,"monthly_result_inputs_sha256":digest([dict(r) for r in rows]),
        "basis":"UPSTREAM_MANIFEST_AND_MONTHLY_AGGREGATES","immutable_input_archive":False}
    for name in registry("stocks"):
        if name not in MODELS:
            result["blocked"][name]="Pilares completos e classificação setorial histórica ainda não verificados."
    return result
