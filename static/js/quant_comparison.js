document.addEventListener("DOMContentLoaded",()=>{
 const btn=document.getElementById("strategy-lab-btn"),out=document.getElementById("strategy-lab-result");
 if(!btn||!out)return;
 const host=document.createElement("div");out.before(host);
 const el=(tag,text,cls)=>{const e=document.createElement(tag);if(text!=null)e.textContent=text;if(cls)e.className=cls;return e;};
 const fmt=(v,s="%")=>v==null||!Number.isFinite(Number(v))?"—":Number(v).toLocaleString("pt-BR",{maximumFractionDigits:2,minimumFractionDigits:2})+s;
 const fmtBrl=v=>v==null||!Number.isFinite(Number(v))?"—":"R$ "+Number(v).toLocaleString("pt-BR",{maximumFractionDigits:2,minimumFractionDigits:2});
 const labels={ia_dynamic_defensive:"SCOPE3 IA Dynamic Defensive","planilha:magic":"Magic Formula (planilha; Greenblatt consolidado)","teorico:greenblatt":"Greenblatt (teórico; não financeiro)",estrategia_ia:"Estratégia IA (walk-forward)",estrategia_ia_legado:"Estratégia IA original",boglehead:"Boglehead",sharpe:"Sharpe",momentum:"Momentum",renda_etf:"Renda ETF",bazin_fii:"Bazin FII",magic_fii:"Magic Formula FII",desconto_patrimonial:"Desconto Patrimonial",qualidade_premium:"Qualidade Premium",renda_constante:"Renda Constante",IBOV:"Ibovespa (IBOV)",CDI:"CDI",XFIX11:"XFIX11 (proxy IFIX)","XFIX11 (proxy IFIX)":"XFIX11 (proxy IFIX)"};
 const name=k=>labels[k]||k.replaceAll("_"," ").replace(":"," — ");
 const controls=el("div",null,"flex flex-wrap items-center gap-2 my-3");
 const select=(options)=>{const s=el("select",null,"bg-gray-900 text-white border border-gray-600 rounded p-2");for(const [v,l] of options){const o=el("option",l);o.value=v;s.append(o);}return s;};
 const period=select([[3,"3 meses"],[12,"12 meses"],[36,"36 meses"],[60,"60 meses"]]);period.value="12";
 const spread=select([[5,"0,05% por ponta"],[10,"0,10% por ponta"],[15,"0,15% por ponta"]]);spread.value="10";
 const executionMode=select([["d1","D+1 — fechamento seguinte"],["proxy","Pesquisa anterior — fechamento mensal"]]);executionMode.value="d1";
 const basis=select([["net","Após custos, sem IR"],["gross","Bruto"],["tax","Após custos e IR (estimativa)"]]);
 const exemption=select([["false","Sem isenção de ações"],["true","Com isenção de ações (vendas até R$ 20 mil/mês)"]]);exemption.disabled=btn.dataset.kind!=="stocks";
 const capital=el("input",null,"bg-gray-900 text-white border border-gray-600 rounded p-2");capital.type="number";capital.min="0.01";capital.step="0.01";capital.value="100000";capital.setAttribute("aria-label","Capital inicial em reais");
 const canHold=btn.dataset.kind==="fiis"||btn.dataset.kind==="etfs";
 const rebalanceMode=select([["buy_and_hold","Buy & Hold (sem giro mensal)"],["monthly","Rebalanceamento mensal"]]);rebalanceMode.value=canHold?"buy_and_hold":"monthly";rebalanceMode.disabled=!canHold;
 const weighting=select([["linear","Pesos lineares (original)"],["equal","Pesos iguais (10% por ativo)"]]);
 const sectorCap=select([[0,"Sem trava setorial"],[1,"Máx. 1 ativo/setor"],[2,"Máx. 2 ativos/setor"],[3,"Máx. 3 ativos/setor"]]);sectorCap.disabled=btn.dataset.kind!=="stocks";
 const run=el("button","Comparar e Otimizar Estratégias","bg-emerald-900 text-emerald-300 font-bold rounded px-4 py-3");
 run.type="button";
 controls.append(run,el("span","Janela:"),period,el("span","Execução:"),executionMode,el("span","Carteira:"),rebalanceMode,el("span","Slippage:"),spread,basis,el("span","Capital inicial (R$):"),capital,exemption,weighting,sectorCap);host.append(controls);
 const body=el("div");host.append(body);
 // Keep the previous comparison accessible as historical research, not the new engine.
 btn.textContent="Consultar pesquisa histórica anterior";
 let generation=0,data=null,chosen=null;
 const colors=["#34d399","#60a5fa","#fbbf24","#c084fc","#fb7185","#22d3ee","#f97316","#a3e635","#f472b6","#a5b4fc"];
 const svg=(tag,attrs)=>{const e=document.createElementNS("http://www.w3.org/2000/svg",tag);for(const [k,v] of Object.entries(attrs))e.setAttribute(k,String(v));return e;};
 function table(headers,rows){
  const wrap=el("div",null,"overflow-x-auto my-3"),t=el("table",null,"w-full text-sm text-left"),head=el("thead"),tr=el("tr",null,"border-b border-gray-700 text-gray-400");
  for(const h of headers)tr.append(el("th",h,"p-2 whitespace-nowrap"));head.append(tr);t.append(head);
  const b=el("tbody");for(const vals of rows){const r=el("tr",null,"border-b border-gray-800");for(const v of vals){const td=el("td",null,"p-2 whitespace-nowrap");if(v instanceof Node)td.append(v);else td.textContent=v??"—";r.append(td);}b.append(r);}t.append(b);wrap.append(t);return wrap;
 }
 function render(){
  body.replaceChildren();if(!data)return;
  if(data.status==="INSUFFICIENT_DATA"){body.append(el("p","Janela indisponível nesta categoria: "+data.available_months+" meses de rankings reconstruíveis. "+(data.reason||""),"text-yellow-300"));return;}
  const gross=basis.value==="gross",taxed=basis.value==="tax",cdi=data.benchmarks.find(r=>r.model==="CDI"),ibov=data.benchmarks.find(r=>r.model==="IBOV");
  const benchModels=new Set((data.benchmarks||[]).map(r=>r.model)),isBench=r=>benchModels.has(r.model);
  const cdiLabel=taxed?"CDI líquido de IR":"CDI bruto",displayName=k=>k==="CDI"?cdiLabel:name(k);
  const metric=r=>r.model==="CDI"?(taxed?r.after_tax?.metrics:r.metrics):isBench(r)?r.metrics:taxed?r.tax_metrics:gross?r.gross:r.metrics;
  const selectedReturn=r=>taxed&&!isBench(r)?r.tax?.return_pct:metric(r)?.return_pct;
  const initialBrl=Number(data.fees?.initial_brl)||100000;
  const finalBrl=r=>{if(taxed&&!isBench(r)&&r.tax?.final_brl!=null)return r.tax.final_brl;const ret=selectedReturn(r);return ret==null?null:initialBrl*(1+Number(ret)/100);};
  const holdMode=data.rebalance_mode==="buy_and_hold";
  const benchmarkCdi=metric(cdi||{})?.return_pct,benchmarkIbov=ibov?.metrics?.return_pct;
  const coverage=(r,key=basis.value)=>r.coverage?.[key]??null;
  const isFull=(r,key=basis.value)=>coverage(r,key)?.months===data.months;
  const coverageLabel=(r,key=basis.value)=>{const c=coverage(r,key);return c?c.months+"/"+data.months+" meses: "+(c.segments?c.segments.length+" segmentos ("+c.from+" a "+c.to+")":c.from+" a "+c.to):"0/"+data.months+" meses — sem cobertura";};
  const fullCell=(r,key,value,suffix="%")=>isFull(r,key)?fmt(value,suffix):coverage(r,key)?"N/A — cobertura parcial":"N/A — sem cobertura";
  const legendName=r=>isBench(r)?displayName(r.model):displayName(r.model)+" ("+coverageLabel(r)+")";
  const points=r=>r.model==="CDI"?(taxed?r.after_tax?.points:r.points):isBench(r)?r.points:taxed?r.tax_points:gross?r.gross_points:r.points;
  const rows=[...data.rows].sort((a,b)=>(metric(b)?.sharpe??-Infinity)-(metric(a)?.sharpe??-Infinity)||a.model.localeCompare(b.model));
  body.append(el("h3","Comparativo quantitativo | "+data.window[0]+" — "+data.window.at(-1)+(holdMode?" · Buy & Hold (sem giro mensal)":""),"text-lg font-semibold text-white"));
  if(holdMode)body.append(el("p",data.kind==="etfs"?"Modo Buy & Hold (ETFs): compra única no 1º pregão útil D+1, zero vendas de rebalanceamento (sem corretagem, slippage ou IR de 15% por giro mensal), proventos distribuídos reinvestidos no custo fiscal (basis) e valor final líquido marcado a mercado no encerramento.":"Modo Buy & Hold (FIIs): compra única no 1º pregão útil D+1, zero vendas de rebalanceamento (sem corretagem, slippage ou IR de 20% por giro mensal), rendimentos mensais isentos reinvestidos no custo fiscal (basis) e amortizações abatidas do basis. Valor final líquido marcado a mercado no encerramento.","text-sm text-emerald-300 my-2"));
  body.append(el("p",(data.execution_mode==="d1"?"Execução simulada em D+1; calendário e preços ainda não certificados independentemente. ":"Pesquisa experimental no fechamento mensal. ")+"Nenhuma homologação de retorno total independente. IA treina com seis meses anteriores; lacunas ficam em branco. Em ETFs, as janelas de 12 e 36 meses usam o universo B3 com liquidez ativa, catálogo estático de taxas e proventos registrados.","text-sm text-yellow-300 my-2"));
  body.append(el("p",taxed?(cdi?.after_tax?cdiLabel+" — "+cdi.after_tax.days+" dias corridos; IR no resgate: "+fmt(cdi.after_tax.rate_pct)+". IBOV sem IR.":"CDI líquido indisponível: datas exatas ou fatores incompletos."):"CDI bruto — IBOV sem IR.","text-sm text-gray-300"));
  if(data.risk?.sector_cap)body.append(el("p","Trava: "+data.risk.sector_cap+" ativos/setor; classificação atual, não histórica. Setores desconhecidos excluídos.","text-yellow-300 text-sm"));
  body.append(el("p","Cada segmento parcial começa em 0% com capital independente; lacunas não têm retornos nem ligação entre segmentos. Compare somente com as referências da mesma subjanela.","text-sm text-yellow-300 my-2"));
  const graph=el("div",null,"border border-gray-700 rounded p-3 overflow-x-auto");
  body.append(graph);
  const all=[...rows,...data.benchmarks],series=all.map((r,i)=>({r,c:r.model==="CDI"?"#f3f4f6":r.model==="IBOV"?"#94a3b8":isBench(r)?"#38bdf8":r.model==="estrategia_ia"?"#00e676":colors[i%colors.length],points:points(r)}));
  const hasSeries=s=>isBench(s.r)?s.points?.some(p=>p.pct!=null):!!coverage(s.r);
  const shown=new Set(series.filter(hasSeries).map(s=>s.r.model));
  const legend=el("div",null,"flex flex-wrap gap-3 text-xs mb-2");graph.append(legend);
  const plot=el("div");graph.append(plot);
  const detail=el("div",null,"border border-gray-700 rounded p-4 mt-4");
  function draw(){
   plot.replaceChildren();const list=series.filter(s=>shown.has(s.r.model));const vals=list.flatMap(s=>(s.points||[]).map(p=>p.pct).filter(v=>v!=null&&Number.isFinite(Number(v))).map(Number));
   if(!vals.length){plot.append(el("p","Nenhuma série disponível."));return;}
   const low=Math.min(0,...vals),high=Math.max(0,...vals),margin=Math.max(1,(high-low)*.08),lo=low-margin,hi=high+margin,w=900,h=350,l=68,r=875,t=16,b=300;
   const xx=i=>l+(r-l)*i/(data.window.length-1),yy=v=>b-(b-t)*(v-lo)/(hi-lo);
   const g=svg("svg",{viewBox:"0 0 "+w+" "+h,width:"100%",role:"img","aria-label":"Retornos acumulados em percentual"});g.style.minWidth="560px";
   for(let i=0;i<=5;i++){const v=lo+(hi-lo)*i/5,y=yy(v);g.append(svg("line",{x1:l,x2:r,y1:y,y2:y,stroke:"#374151"}));const lab=svg("text",{x:l-5,y:y+4,fill:"#9ca3af","font-size":11,"text-anchor":"end"});lab.textContent=v.toFixed(1)+"%";g.append(lab);}
   data.window.forEach((m,i)=>{if(i%Math.ceil(data.window.length/13)&&i!==data.window.length-1)return;const a=svg("text",{x:xx(i),y:b+20,fill:"#9ca3af","font-size":10,"text-anchor":"middle"});a.textContent=m;g.append(a);});
   for(const s of list){let d="",started=false;for(let i=0;i<data.window.length;i++){const v=s.points?.[i]?.pct;if(s.points?.[i]?.segment_start)started=false;if(v==null||!Number.isFinite(Number(v))){started=false;continue;}d+=(started?" L":" M")+xx(i)+" "+yy(Number(v));started=true;}const p=svg("path",{d,fill:"none",stroke:s.c,"stroke-width":isBench(s.r)||s.r.model==="estrategia_ia"||chosen===s.r.model?3:1.6,"stroke-dasharray":isBench(s.r)?"6 4":""});p.style.cursor="pointer";p.addEventListener("click",()=>inspect(s.r));g.append(p);for(let i=0;i<data.window.length;i++){const v=s.points?.[i]?.pct;if(v==null)continue;const dot=svg("circle",{cx:xx(i),cy:yy(v),r:2,fill:s.c});const title=svg("title",{});title.textContent=legendName(s.r)+" | "+data.window[i]+" | "+fmt(v);dot.append(title);dot.addEventListener("click",()=>inspect(s.r));g.append(dot);}}
   plot.append(g);
  }
  for(const s of series){const label=el("label",null,"flex items-center gap-1"),ck=el("input");ck.type="checkbox";ck.checked=shown.has(s.r.model);ck.disabled=!hasSeries(s);ck.addEventListener("change",()=>{if(ck.checked)shown.add(s.r.model);else shown.delete(s.r.model);draw();});const txt=el("span",legendName(s.r));txt.style.color=s.c;label.append(ck,txt);legend.append(label);}
  const rankrows=rows.map(r=>{const m=metric(r),b=el("button",name(r.model),"text-emerald-300 underline");b.type="button";b.addEventListener("click",()=>inspect(r));const full=isFull(r),status=el("span",coverageLabel(r)+(full&&m?" · "+(m.excess_cdi_pp>0?"Bateu CDI":"Não bateu CDI"):""),full&&m?(m.excess_cdi_pp>0?"text-green-300":"text-gray-400"):"text-yellow-300");return[b,fullCell(r,"gross",r.gross?.return_pct),fullCell(r,"net",r.metrics?.return_pct),fullCell(r,"tax",r.tax?.return_pct),isFull(r,basis.value)?fmtBrl(finalBrl(r)):"N/A",fullCell(r,basis.value,m?.cagr_pct),fullCell(r,basis.value,m?.sharpe,""),fullCell(r,basis.value,m?.pct_cdi),fullCell(r,basis.value,benchmarkCdi),fullCell(r,basis.value,benchmarkIbov),fullCell(r,basis.value,selectedReturn(r)!=null&&benchmarkIbov!=null?selectedReturn(r)-benchmarkIbov:null,""),status];});
  body.append(el("h4","Classificação — somente janela integral","font-semibold mt-4"));
  body.append(table(["Estratégia","Bruto","Após custos, sem IR","Após custos e IR (estim.)","Valor final líq. (R$)","CAGR","Sharpe","% do CDI",cdiLabel,"IBOV","Dif. IBOV (p.p.)","Cobertura / status"],rankrows));
  const pieces=c=>c?(c.segments||[c]):[];
  const segmentLabel=c=>c.months+"/"+data.months+" meses: "+c.from+" a "+c.to;
  const partialRows=rows.filter(r=>coverage(r)&&!isFull(r));
  if(partialRows.length){
   body.append(el("h4","Cobertura parcial — comparação na mesma subjanela","font-semibold mt-4"));
   body.append(el("p","Cenário: "+basis.selectedOptions[0].textContent+". Cada linha tem sua própria data-base; não participa da classificação integral.","text-sm text-yellow-300"));
   body.append(table(["Estratégia","Cobertura","Retorno parcial","CDI bruto","CDI líquido de IR","Prazo / IR CDI","IBOV","Dif. IBOV (p.p.)"],partialRows.flatMap(r=>pieces(coverage(r)).map(c=>[name(r.model),segmentLabel(c),fmt(c.return_pct),fmt(c.cdi_pct),fmt(c.cdi_after_tax_pct),c.cdi_days!=null?c.cdi_days+" dias / "+fmt(c.cdi_ir_rate_pct):"N/A",fmt(c.ibov_pct),fmt(c.ibov_pct!=null?c.return_pct-c.ibov_pct:null,"")]))));
  }
  body.append(table(["Referência (janela integral)","Retorno","Valor final (R$)","CAGR"],data.benchmarks.map(r=>[displayName(r.model),fmt(metric(r)?.return_pct),fmtBrl(finalBrl(r)),fmt(metric(r)?.cagr_pct)])));
  body.append(detail);
  function inspect(r){
   chosen=r.model;detail.replaceChildren();detail.append(el("h4","Raio-X | "+displayName(r.model),"text-lg font-bold text-white"));
   if(isBench(r)){detail.append(el("p","Referência: "+fmt(metric(r)?.return_pct)));return;}
   for(const [k,label] of [["lookahead","Look-ahead"],["survivorship","Survivorship"],["execution","Execução D+1"],["total_return","Retorno total"]])detail.append(el("p",label+": "+(k==="lookahead"?"ATENÇÃO — a Bolsai não versiona os indicadores conforme a publicação original da CVM (ITR/DFP); revisões posteriores podem contaminar o histórico. As datas de entrega e defasagens não eliminam esse viés.":data.audit[k]),"text-yellow-300 text-sm mt-2"));
   const m=metric(r),n=r.metrics;
   if(data.execution_dates?.length)detail.append(table(["Sinal","Execução / avaliação D+1","Ativos com preço exato"],data.execution_dates.map(a=>[a.signal_date,a.execution_date,String(a.covered_prices)])));
   if(r.coverage_reason)detail.append(el("p",r.coverage_reason,"text-yellow-300 mt-2"));
   detail.append(table(["Cenário de retorno","Cobertura","Retorno acumulado na cobertura","CDI bruto na cobertura","CDI líquido na cobertura","IBOV na cobertura"],[["Bruto","gross"],["Após custos operacionais, sem IR","net"],["Após custos operacionais e IR (estimativa)","tax"]].flatMap(([label,key])=>{const cs=pieces(coverage(r,key));return cs.length?cs.map(c=>[label,segmentLabel(c),fmt(c.return_pct),fmt(c.cdi_pct),fmt(c.cdi_after_tax_pct),fmt(c.ibov_pct)]):[[label,coverageLabel(r,key),"N/A","N/A","N/A","N/A"]];})));
   detail.append(table(["Métrica (janela integral)","Bruto","Líquido antes de IR"],[["Retorno acumulado",fmt(r.gross?.return_pct),fmt(n?.return_pct)],["CAGR",fmt(r.gross?.cagr_pct),fmt(n?.cagr_pct)],["% CDI",fmt(r.gross?.pct_cdi),fmt(n?.pct_cdi)],["Alpha Jensen anualizado",fmt(r.gross?.alpha_ibov_annual_pct),fmt(n?.alpha_ibov_annual_pct)],["Excesso sobre IBOV (p.p.)",fmt(r.gross?.excess_ibov_pp,""),fmt(n?.excess_ibov_pp,"")],["Drawdown mensal",fmt(r.gross?.drawdown_pct),fmt(n?.drawdown_pct)],["Volatilidade anualizada",fmt(r.gross?.volatility_pct),fmt(n?.volatility_pct)],["Sharpe",fmt(r.gross?.sharpe,""),fmt(n?.sharpe,"")],["Turnover anual",fmt(r.gross?.turnover_annual_pct),fmt(n?.turnover_annual_pct)]]));
   if(r.tax?.final_brl!=null){
    const summaryRows=[["Capital inicial",fmtBrl(initialBrl)],["Valor final líquido (marcação a mercado)",fmtBrl(r.tax.final_brl)],["Custo fiscal acumulado (basis final)",fmtBrl(r.tax.final_basis_brl)],["Vendas de rebalanceamento",String(r.tax.rebalance_sales_count??0)+" ("+fmtBrl(r.tax.total_sales_brl??0)+")"],["IR apurado no período",fmtBrl(r.tax.ir_brl)]];
    if(r.tax.exempt_income_brl!=null)summaryRows.splice(3,0,[data.kind==="etfs"?"Proventos distribuídos reinvestidos no basis":"Rendimentos isentos reinvestidos no basis",fmtBrl(r.tax.exempt_income_brl)],["Amortizações abatidas do basis",fmtBrl(r.tax.amortization_brl??0)]);
    detail.append(el("h5","Apuração patrimonial e fiscal"+(holdMode?" (Buy & Hold sem giro mensal)":""),"font-semibold mt-4"),table(["Item","Valor"],summaryRows));
   }
   detail.append(el("p","B3: "+fmt(data.fees.b3_per_side_pct)+" por ponta (premissa estimada); slippage: "+fmt(data.fees.slippage_per_side_pct)+" por ponta. IR estimado com preços ajustados como proxy, sem certificação fiscal, sem liquidação final.","text-sm text-gray-400"));
   detail.append(el("h5","Sensibilidade de frequência e troca","font-semibold mt-4"));
   if(r.matrix?.length)detail.append(table(["Frequência","Troca","Bruto","Após custos, sem IR","Após custos e IR (estim.)","Sharpe líquido","Giro anual"],r.matrix.map(a=>[({1:"Mensal",3:"Trimestral",12:"Anual"})[a.frequency],a.policy==="reset"?"Zerar e recomprar":"Reter Top 10",fmt(a.gross?.return_pct),fmt(a.net?.return_pct),fmt(a.tax?.return_pct),fmt(a.net?.sharpe,""),fmt(a.net?.turnover_annual_pct)])));
   else detail.append(el("p","IA: frequência e troca são selecionadas no treinamento; consulte as decisões abaixo.","text-gray-400"));
   detail.append(el("h5","Consistência em janelas móveis","font-semibold mt-4"),table(["Janela","Amostras válidas","Bateu CDI"],Object.entries(r.rolling||{}).map(([k,v])=>[k+" meses",String(v.windows),fmt(v.beat_pct)])));
   if(r.entry_sensitivity?.length)detail.append(el("h5","Sensibilidade de entrada — reinício de carteira por 3 meses","font-semibold mt-4"),table(["Entrada","Retorno","CDI"],r.entry_sensitivity.map(v=>[v.entry,fmt(v.return_pct),v.beat_cdi==null?"—":v.beat_cdi?"Superou":"Não superou"])));
   if(r.defensive_decisions?.length)detail.append(el("h5","Dynamic Defensive — decisões trimestrais congeladas","font-semibold mt-4"),table(["Sinal","Execução D+1","Regime","Alocação","Cobertura","ETF"],r.defensive_decisions.map(v=>[v.signal_date,v.execution_date,v.regime,v.target?Object.entries(v.target).map(([t,w])=>t+" "+fmt(w*100)).join(" · "):v.reason,v.covered!=null?v.covered+"/"+v.universe:"—",v.etf_signal||"—"])));
   if(r.frozen_parameters)detail.append(el("p","Versão "+r.frozen_parameters.version+" — regras congeladas; avaliação temporal retrospectiva, sem holdout independente.","text-yellow-300 text-sm"));
   if(r.choices?.length)detail.append(el("h5","Decisões walk-forward — somente treino anterior","font-semibold mt-4"),table(["Entrada","Treino","Modelos / frequência / troca"],r.choices.filter(Boolean).map(v=>[(v.signal_date||v.entry)+(v.execution_date?" → "+v.execution_date:""),v.training_start+" a "+v.training_end,v.models.map(s=>name(s.model)+" / "+s.frequency+"m / "+s.policy).join(" + ")])));
   detail.append(el("h5","Resumo crítico","font-semibold mt-4"));for(const s of r.critique||[])detail.append(el("p",s,"text-sm text-gray-300 mt-1"));draw();
  }
  draw();inspect(rows.find(r=>r.model===chosen)||rows.find(r=>r.model==="estrategia_ia")||rows[0]);
  const lim=el("details",null,"mt-3");lim.append(el("summary","Metodologia e limites","cursor-pointer text-gray-400"));for(const s of data.limitations)lim.append(el("p",s,"text-sm text-gray-400"));body.append(lim);
 }
 async function fetchResults(){
  if(!capital.checkValidity()||!Number.isFinite(Number(capital.value))||Number(capital.value)<=0){capital.reportValidity();return;}
  const id=++generation;run.disabled=true;body.textContent="Executando backtest comparativo…";
  try{const res=await fetch("/api/strategy-lab/quant/"+encodeURIComponent(btn.dataset.kind)+"?months="+period.value+"&spread_bps="+spread.value+"&execution_mode="+executionMode.value+"&rebalance_mode="+encodeURIComponent(rebalanceMode.disabled?"monthly":rebalanceMode.value)+"&stock_exemption="+encodeURIComponent(exemption.disabled?"false":exemption.value)+"&initial_brl="+encodeURIComponent(capital.value)+"&weighting="+weighting.value+"&sector_cap="+(sectorCap.disabled?"0":sectorCap.value),{credentials:"same-origin",cache:"no-store"});if(!res.ok)throw Error(String(res.status));const x=await res.json();if(id!==generation)return;data=x;render();}
  catch(e){if(id===generation)body.textContent="Não foi possível executar o motor quantitativo ("+e.message+"). A pesquisa anterior permanece acessível.";}
  finally{if(id===generation)run.disabled=false;}
 }
 run.addEventListener("click",fetchResults);period.addEventListener("change",()=>{if(data)fetchResults();});spread.addEventListener("change",()=>{if(data)fetchResults();});basis.addEventListener("change",render);weighting.addEventListener("change",()=>{if(data)fetchResults();});sectorCap.addEventListener("change",()=>{if(data)fetchResults();});exemption.addEventListener("change",()=>{if(data)fetchResults();});capital.addEventListener("change",()=>{if(data)fetchResults();});executionMode.addEventListener("change",()=>{if(data)fetchResults();});rebalanceMode.addEventListener("change",()=>{if(data)fetchResults();});
});
