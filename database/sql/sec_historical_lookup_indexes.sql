CREATE INDEX IF NOT EXISTS sec_ncen_series_filing_lookup ON scope3_market_internal.sec_ncen_history (series_id, filing_date DESC, report_date DESC, accession DESC) INCLUDE (is_etf, source_digest);
CREATE INDEX IF NOT EXISTS sec_nport_series_class_report_lookup ON scope3_market_internal.sec_nport_history (series_id,class_id,report_date,filing_date);
ANALYZE scope3_market_internal.sec_ncen_history;
ANALYZE scope3_market_internal.sec_nport_history;
