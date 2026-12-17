document.addEventListener("DOMContentLoaded",()=>{
 const btn=document.getElementById("strategy-lab-btn"),out=document.getElementById("strategy-lab-result");
 if(!btn||!out)return;
 btn.addEventListener("click",async()=>{
  btn.disabled=true;out.textContent="Verificando dados históricos...";
  try{
   const res=await fetch("/api/strategy-lab/readiness/"+encodeURIComponent(btn.dataset.kind),{credentials:"same-origin",cache:"no-store"});
   if(!res.ok)throw Error("Unavailable");
   const d=await res.json();
   out.textContent="Comparação anual ainda não homologada.\nPregões B3 no banco: "+d.b3_quotes.days+" ("+(d.b3_quotes.first_date||"sem data")+" a "+(d.b3_quotes.last_date||"sem data")+").\nFundamentos CVM da categoria: "+d.cvm_fundamentals.records+" registros.\nPendências:\n"+d.missing.map(x=>"• "+x).join("\n");
   if(d.bolsai_coverage){const b=d.bolsai_coverage;out.textContent+="\n\nBolsai Pro — "+b.imported+" ativos com histórico; "+b.complete_12m+" com 13 fotografias mensais (12 meses); "+b.complete_24m+" com 25 fotografias (24 meses). Universo cadastrado: "+b.universe+". CDI até "+b.latest_cdi+". Preços ajustados em revisão, ainda não são resultados das estratégias.";}
   if(d.bolsai_history_cycle){const c=d.bolsai_history_cycle;out.textContent+="\nCarga histórica: "+c.status+" — "+c.updated+" ativos atualizados, "+c.attempted+" requisições.";}
   if(d.research_evidence){const e=d.research_evidence,s=e.snapshots;const last=s[s.length-1];out.textContent+="\n\nPesquisa CVM validada em CI (não persistida): "+s.length+"/13 fotografias mensais. Última data: "+last.cutoff+". Entidades: "+(last.entities??last.companies)+". Execução: "+e.run_id+". Não equivale ao universo negociável.";}
   if(Array.isArray(d.persisted_history)){for(const b of d.persisted_history){out.textContent+="\n\nSupabase — "+(b.kind==="cdi"?"CDI oficial (referência de renda fixa)":b.kind==="fiis"?"Histórico contábil FII":b.kind)+": "+b.actual_rows+" registros; "+b.periods+" datas; "+b.first_date+" a "+b.last_date+"."+ (b.kind==="fiis"?" VP/cotas reconciliados: "+b.validated_book_values+".":"");}}
   if(["fiis","stocks","etfs"].includes(btn.dataset.kind)){
    const experimental=await fetch("/api/strategy-lab/exploratory/"+encodeURIComponent(btn.dataset.kind),{credentials:"same-origin",cache:"no-store"});
    if(experimental.ok){
     const x=await experimental.json();
     const labels={sharpe:"Sharpe (parâmetro fixo legado)",boglehead:"Boglehead",momentum:"Momentum",renda_etf:"Renda ETF","planilha:magic_lucros":"Magic Lucros","planilha:baratas":"Baratas","planilha:solidas":"Sólidas","planilha:mix":"Mix","planilha:dividendos":"Dividendos (planilha)","teorico:crescimento":"Crescimento",estrategia_ia:"Estratégia IA (preliminar)",renda_constante:"Renda Constante",qualidade_premium:"Qualidade Premium",bazin_fii:"Bazin",desconto_patrimonial:"Desconto Patrimonial",magic_fii:"Magic Formula","planilha:graham":"Graham (planilha)","planilha:greenblatt":"Greenblatt (planilha)","planilha:magic":"Magic Formula (planilha)","teorico:graham":"Graham (teórico)","teorico:greenblatt":"Greenblatt (teórico)","teorico:bazin":"Bazin (teórico)","teorico:dividendos":"Dividendos","teorico:gordon":"Gordon","teorico:rentabilidade":"Rentabilidade","teorico:small_caps":"Small Caps","teorico:valor":"Valor"};
     const fmt=v=>v==null?"Incompleto":Number(v).toFixed(2)+"%";
     out.textContent+="\n\nCOMPARAÇÃO EXPERIMENTAL PRIVADA — 12 meses (não homologada como retorno total)\n";
     for(const r of x.results){
       out.textContent+=(labels[r.model]||r.model)+": carteira inicial "+fmt(r.fixed_pct)+" | rebalanceada "+fmt(r.dynamic_pct)+" | CDI "+fmt(r.cdi_pct)+" | universo mínimo "+r.min_eligible+"\n";
       out.textContent+=r.monthly.map(p=>p.month+": "+fmt(p.fixed_pct)+" / "+fmt(p.dynamic_pct)+" / CDI "+fmt(p.cdi_pct)).join("\n")+"\n\n";
     }
     for(const [model,reason] of Object.entries(x.blocked))out.textContent+=(labels[model]||model)+": "+reason+"\n";
     out.textContent+="Limitações: "+x.limitations.join(" ");
    }else{out.textContent+="\nComparação experimental indisponível nesta consulta.";}
   }
   if(d.etf_retrospective){const x=d.etf_retrospective;out.textContent+="\n\nCVM FIIM — "+x.records+" observações contábeis retrospectivas; "+x.periods+" competências; "+x.entities+" entidades. Data de entrega/versão não comprovadas: fora do backtest.";}
  }catch(_){out.textContent="Auditoria indisponível. Nenhum resultado histórico foi calculado.";}
  finally{btn.disabled=false;}
 });
});
