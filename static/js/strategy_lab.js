document.addEventListener("DOMContentLoaded",()=>{
 const btn=document.getElementById("strategy-lab-btn"),out=document.getElementById("strategy-lab-result");
 if(!btn||!out)return;
 const labels={sharpe:"Sharpe",boglehead:"Boglehead",momentum:"Momentum",renda_etf:"Renda ETF","planilha:magic_lucros":"Magic Lucros","planilha:baratas":"Baratas","planilha:solidas":"Sólidas","planilha:mix":"Mix","planilha:dividendos":"Dividendos (planilha)","teorico:crescimento":"Crescimento",estrategia_ia:"Estratégia IA",renda_constante:"Renda Constante",qualidade_premium:"Qualidade Premium",bazin_fii:"Bazin",desconto_patrimonial:"Desconto Patrimonial",magic_fii:"Magic Formula","planilha:graham":"Graham (planilha)","planilha:greenblatt":"Greenblatt (planilha)","planilha:magic":"Magic Formula (planilha)","teorico:graham":"Graham (teórico)","teorico:greenblatt":"Greenblatt (teórico)","teorico:bazin":"Bazin (teórico)","teorico:dividendos":"Dividendos","teorico:gordon":"Gordon","teorico:rentabilidade":"Rentabilidade","teorico:small_caps":"Small Caps","teorico:valor":"Valor"};
 const name=k=>labels[k]||k;
 const fmt=v=>v==null||!Number.isFinite(Number(v))?"—":Number(v).toLocaleString("pt-BR",{minimumFractionDigits:2,maximumFractionDigits:2,signDisplay:"exceptZero"})+"%";
 const el=(tag,txt,cls)=>{const e=document.createElement(tag);if(txt!=null)e.textContent=txt;if(cls)e.className=cls;return e;};
 const svg=(tag,attrs)=>{const e=document.createElementNS("http://www.w3.org/2000/svg",tag);for(const [k,v] of Object.entries(attrs))e.setAttribute(k,String(v));return e;};
 const finite=v=>v!=null&&Number.isFinite(Number(v));
 const colors=["#34d399","#60a5fa","#fbbf24","#c084fc","#fb7185","#22d3ee"];
 function render(x){
  out.replaceChildren();
  const results=Array.isArray(x.results)?x.results:[];
  const blocked=Object.entries(x.blocked||{});
  out.append(el("h3","Desempenho das estratégias | "+x.period_start+" a "+x.period_end,"text-lg font-semibold text-white"));
  out.append(el("p",results.filter(r=>finite(r.fixed_pct)||finite(r.dynamic_pct)).length+" de "+(results.length+blocked.length)+" modelos com retorno completo • 12 meses • pesquisa experimental, não homologada como retorno total","text-sm text-yellow-300 mt-2"));
  if(x.computed_at)out.append(el("p","Calculado em "+new Date(x.computed_at).toLocaleString("pt-BR"),"text-xs text-gray-400 mt-1"));
  const bar=el("div",null,"flex flex-wrap gap-2 items-center my-4");
  const mode=el("select",null,"bg-gray-900 text-white rounded border border-gray-600 px-3 py-2");
  for(const [value,label] of [["fixed_pct","Carteira inicial"],["dynamic_pct","Rebalanceamento mensal"]]){const o=el("option",label);o.value=value;mode.append(o);}
  bar.append(el("span","Comparar: "),mode);
  out.append(bar);
  const chart=el("div",null,"border border-gray-700 rounded-lg p-3 my-3 overflow-x-auto");
  const tablewrap=el("div",null,"overflow-x-auto my-4");
  const selected=new Set(results.filter(r=>finite(r.fixed_pct)).sort((a,b)=>b.fixed_pct-a.fixed_pct).slice(0,3).map(r=>r.model));
  out.append(chart,tablewrap);
  function draw(){
   const key=mode.value;
   const chosen=results.filter(r=>selected.has(r.model));
   chart.replaceChildren();
   chart.append(el("p","Evolução acumulada (%) — selecione até seis modelos na tabela","font-semibold text-white mb-2"));
   const dates=(results[0]?.monthly||[]).map(p=>p.month);
   const series=chosen.map((r,i)=>({label:name(r.model),color:colors[i],points:dates.map(d=>r.monthly.find(p=>p.month===d)?.[key]??null)}));
   if(results.length)series.push({label:"CDI bruto",color:"#f3f4f6",dash:"6 5",points:dates.map(d=>results[0].monthly.find(p=>p.month===d)?.cdi_pct??null)});
   const values=series.flatMap(s=>s.points.filter(finite).map(Number));
   if(!dates.length||!values.length){chart.append(el("p","Sem série completa disponível."));return;}
   const low=Math.min(0,...values),high=Math.max(0,...values),span=Math.max(high-low,1),ymin=low-span*.08,ymax=high+span*.08;
   const w=760,h=290,left=65,top=16,bottom=235,right=735;
   const xx=i=>left+(right-left)*i/Math.max(dates.length-1,1);
   const yy=v=>bottom-(bottom-top)*(Number(v)-ymin)/(ymax-ymin);
   const plot=svg("svg",{viewBox:"0 0 "+w+" "+h,width:"100%",role:"img","aria-label":"Evolução percentual mensal dos modelos selecionados e CDI"});
   plot.style.minWidth="480px";
   for(let i=0;i<=4;i++){const v=ymin+(ymax-ymin)*i/4,y=yy(v);plot.append(svg("line",{x1:left,x2:right,y1:y,y2:y,stroke:"#374151","stroke-width":1}));const t=svg("text",{x:left-8,y:y+4,fill:"#9ca3af","font-size":11,"text-anchor":"end"});t.textContent=v.toFixed(1)+"%";plot.append(t);}
   dates.forEach((d,i)=>{const t=svg("text",{x:xx(i),y:bottom+22,fill:"#9ca3af","font-size":10,"text-anchor":"middle"});t.textContent=d.slice(5)+"/"+d.slice(2,4);plot.append(t);});
   for(const s of series){let path="",started=false;s.points.forEach((v,i)=>{if(!finite(v)){started=false;return;}path+=(started?" L":" M")+xx(i)+" "+yy(v);started=true;});plot.append(svg("path",{d:path,fill:"none",stroke:s.color,"stroke-width":2.5,"stroke-dasharray":s.dash||""}));s.points.forEach((v,i)=>{if(!finite(v))return;const dot=svg("circle",{cx:xx(i),cy:yy(v),r:2.6,fill:s.color});const title=svg("title",{});title.textContent=s.label+" | "+dates[i]+" | "+fmt(v);dot.append(title);plot.append(dot);});}
   chart.append(plot);
   const legend=el("div",null,"flex flex-wrap gap-4 text-xs");
   series.forEach(s=>{const item=el("span",s.label);item.style.color=s.color;legend.append(item);});chart.append(legend);
  }
  function table(){
   const key=mode.value;
   tablewrap.replaceChildren();
   const t=el("table",null,"w-full text-sm text-left");
   const head=el("thead"),hr=el("tr",null,"text-gray-400 border-b border-gray-700");
   for(const label of ["Gráfico","Modelo","Carteira inicial","Rebalanceada","CDI","Dif. CDI (p.p.)","Universo mínimo"])hr.append(el("th",label,"p-2 whitespace-nowrap"));
   head.append(hr);t.append(head);
   const body=el("tbody");
   const sorted=[...results].sort((a,b)=>(finite(b[key])?Number(b[key]):-Infinity)-(finite(a[key])?Number(a[key]):-Infinity));
   for(const r of sorted){
    const tr=el("tr",null,"border-b border-gray-800");
    const td=el("td",null,"p-2"),ck=el("input");ck.type="checkbox";ck.checked=selected.has(r.model);ck.setAttribute("aria-label","Exibir "+name(r.model));
    ck.addEventListener("change",()=>{if(ck.checked&&selected.size>=6){ck.checked=false;return;}if(ck.checked)selected.add(r.model);else selected.delete(r.model);draw();});
    td.append(ck);tr.append(td,el("td",name(r.model),"p-2 font-medium whitespace-nowrap"));
    for(const v of [r.fixed_pct,r.dynamic_pct,r.cdi_pct,finite(r[key])&&finite(r.cdi_pct)?Number(r[key])-Number(r.cdi_pct):null])tr.append(el("td",fmt(v),"p-2 whitespace-nowrap "+(finite(v)?Number(v)>=0?"text-green-300":"text-red-300":"text-gray-500")));
    tr.append(el("td",String(r.min_eligible??"—"),"p-2"));body.append(tr);
   }
   t.append(body);tablewrap.append(t);
  }
  mode.addEventListener("change",()=>{table();draw();});table();draw();
  if(blocked.length){const b=el("details",null,"mt-4");b.append(el("summary",blocked.length+" modelos sem dados suficientes","cursor-pointer text-yellow-300"));for(const [k,v] of blocked)b.append(el("p",name(k)+": "+v,"mt-1"));out.append(b);}
  if(x.ai_research){
   const research=x.ai_research, section=el("section",null,"border border-gray-700 rounded-lg p-4 my-4");
   section.append(el("h4","Estratégia IA — revisão e teste de novos modelos","text-lg font-semibold text-white"));
   section.append(el("p","Meta: superar o CDI. Nenhuma versão nova homologada; não há garantia de desempenho.","text-yellow-300 text-sm mt-2"));
   const rt=el("table",null,"w-full text-sm text-left mt-3"),rh=el("thead"),rr=el("tr",null,"border-b border-gray-700 text-gray-400");
   for(const h of ["Modelo candidato","Retorno","CDI","Excesso (p.p.)","Drawdown mensal","Status"])rr.append(el("th",h,"p-2"));
   rh.append(rr);rt.append(rh);const rb=el("tbody");
   for(const v of research.variants||[]){const row=el("tr",null,"border-b border-gray-800");const status=v.status==="INSUFFICIENT_DATA"?"Dados insuficientes":v.status==="BELOW_OR_EQUAL_CDI"?"Meta não superada":"Apenas pesquisa";
    for(const val of [v.label,fmt(v.return_pct),fmt(v.cdi_pct),fmt(v.excess_pp),fmt(v.drawdown_pct),status])row.append(el("td",val,"p-2"));rb.append(row);}
   rt.append(rb);const scroll=el("div",null,"overflow-x-auto");scroll.append(rt);section.append(scroll);
   const diag=research.price_diagnostic;if(diag&&Number(diag.same_with_cash)>0)section.append(el("p",diag.same_with_cash+" ativos apresentam preço ajustado idêntico ao bruto em todo o período e pagamentos registrados. Possível ausência de proventos no retorno; reconciliação pendente.","text-yellow-300 text-sm mt-3"));
   section.append(el("p","Universo mínimo por mês: "+research.minimum_covered+". Testes retrospectivos sobre período já examinado; sem validação independente.","text-gray-400 text-xs mt-2"));
   if(research.fii_income_sensitivity){const s=research.fii_income_sensitivity;section.append(el("h5","FIIs: teste de sensibilidade com rendimentos","font-semibold text-white mt-4"));const st=el("table",null,"w-full text-sm text-left");const h=el("tr",null,"text-gray-400");for(const t of ["Modelo","Carteira inicial","Rebalanceada"])h.append(el("th",t,"p-2"));const sh=el("thead");sh.append(h);st.append(sh);const sb=el("tbody");for(const r of s.results||[]){const tr=el("tr",null,"border-b border-gray-800");for(const v of [name(r.model),fmt(r.fixed_pct),fmt(r.dynamic_pct)])tr.append(el("td",v,"p-2"));sb.append(tr);}st.append(sb);section.append(st,el("p",s.limitations,"text-xs text-yellow-300 mt-2"));}
   if(research.earlier_period){const e=research.earlier_period;section.append(el("h5","Teste temporal adicional — "+e.period,"font-semibold text-white mt-4"));section.append(el("p","Força relativa: "+fmt(e.relative_pct)+" | Filtro defensivo: "+fmt(e.defensive_pct)+" | CDI: "+fmt(e.cdi_pct),"text-sm mt-2"));section.append(el("p",e.limitations,"text-xs text-gray-400 mt-1"));}
   const annual=research.earlier_annual_windows||[];
   if(annual.length){
    section.append(el("h5","Validação temporal exploratória — janelas anuais distintas","font-semibold text-white mt-4"));
    const at=el("table",null,"w-full text-sm text-left"),ah=el("thead"),ar=el("tr",null,"text-gray-400");
    for(const h of ["Período","Força relativa","Filtro defensivo","CDI"])ar.append(el("th",h,"p-2"));ah.append(ar);at.append(ah);
    const ab=el("tbody");for(const e of annual){const tr=el("tr",null,"border-b border-gray-800");for(const v of [e.period,fmt(e.relative_pct),fmt(e.defensive_pct),fmt(e.cdi_pct)])tr.append(el("td",v,"p-2"));ab.append(tr);}
    const v=research.variants||[],current=el("tr",null,"border-b border-gray-800");
    for(const a of [research.period,fmt(v[0]?.return_pct),fmt(v[1]?.return_pct),fmt(v.find(t=>t.cdi_pct!=null)?.cdi_pct)])current.append(el("td",a,"p-2"));
    ab.append(current);at.append(ab);const aw=el("div",null,"overflow-x-auto");aw.append(at);section.append(aw,el("p","Três janelas de 12 meses sem sobreposição dos retornos. Mesmas regras congeladas; universo retrospectivo e proventos não homologados. Não constitui validação independente.","text-xs text-yellow-300 mt-2"));
   }
   if(research.v3){const v3=research.v3;section.append(el("h5","IA V3 — rebalanceamento trimestral (36 meses)","font-semibold text-white mt-4"));
    const t=el("table",null,"w-full text-sm text-left"),head=el("thead"),hr=el("tr",null,"text-gray-400");
    for(const h of ["Candidato","Retorno acumulado","CDI","Excesso (p.p.)","Drawdown mensal","Meses completos"])hr.append(el("th",h,"p-2"));head.append(hr);t.append(head);
    const body=el("tbody");for(const v of v3.quarterly||[]){const tr=el("tr",null,"border-b border-gray-800");for(const a of [v.label,fmt(v.return_pct),fmt(v.cdi_pct),fmt(v.excess_pp),fmt(v.drawdown_pct),String(v.complete_months)+"/36"])tr.append(el("td",a,"p-2"));body.append(tr);
    for(const a of v.annual||[]){const ar=el("tr",null,"text-gray-400 text-xs border-b border-gray-800");for(const value of [a.period,fmt(a.return_pct),fmt(a.cdi_pct),fmt(a.excess_pp),fmt(a.drawdown_pct),String(a.complete_months)+"/12"])ar.append(el("td",value,"p-2"));body.append(ar);}}
    t.append(body);const wrap=el("div",null,"overflow-x-auto");wrap.append(t);section.append(wrap);
    if(v3.hybrid)section.append(el("p","Teste híbrido de fundamentos e tendência: "+v3.hybrid.full.complete_months+"/12 meses completos; mínimo de "+v3.hybrid.min_covered+" ativos cobertos. Retorno: "+fmt(v3.hybrid.full.return_pct),"text-sm mt-3"));
    section.append(el("p","Nenhum candidato promovido: pesquisa retrospectiva, sem homologação independente.","text-yellow-300 text-xs mt-2"));
    for(const l of v3.limitations||[])section.append(el("p",l,"text-xs text-gray-400 mt-1"));
   }
   if(research.v4){
    const v4=research.v4,heading=v4.version==="V4-ETF-INTERNATIONAL"?"IA V4 — ETFs de ações internacionais em BRL":"IA V4 — FIIs com rendimentos registrados";
    section.append(el("h5",heading+" (36 meses)","font-semibold text-white mt-4"));
    const t=el("table",null,"w-full text-sm text-left"),head=el("thead"),hr=el("tr",null,"text-gray-400");
    for(const h of ["Candidato / período","Retorno","CDI bruto","Excesso (p.p.)","Drawdown mensal","Meses completos"])hr.append(el("th",h,"p-2"));head.append(hr);t.append(head);
    const body=el("tbody");
    for(const v of v4.variants||[]){
     const tr=el("tr",null,"border-b border-gray-800");for(const a of [v.label,fmt(v.return_pct),fmt(v.cdi_pct),fmt(v.excess_pp),fmt(v.drawdown_pct),String(v.complete_months)+"/36"])tr.append(el("td",a,"p-2"));body.append(tr);
     for(const a of v.annual||[]){const ar=el("tr",null,"text-xs text-gray-400 border-b border-gray-800");for(const value of [a.period,fmt(a.return_pct),fmt(a.cdi_pct),fmt(a.excess_pp),fmt(a.drawdown_pct),String(a.complete_months)+"/12"])ar.append(el("td",value,"p-2"));body.append(ar);}
    }
    t.append(body);const wrap=el("div",null,"overflow-x-auto");wrap.append(t);section.append(wrap);
    section.append(el("p","Pesquisa retrospectiva; sem promoção de modelo. Não equivale a uma recomendação de compra.","text-xs text-yellow-300 mt-2"));
    for(const l of v4.limitations||[])section.append(el("p",l,"text-xs text-gray-400 mt-1"));
   }
   if(research.v5){const v=research.v5;section.append(el("h5","IA V5 — estabilidade dos rendimentos (36 meses)","font-semibold text-white mt-4"));
    for(const r of v.variants||[])section.append(el("p",r.label+": "+fmt(r.return_pct)+" | CDI bruto: "+fmt(v.cdi_pct),"text-sm mt-2"));
    section.append(el("p",v.limitations,"text-xs text-yellow-300 mt-1"));}
   const caveats=el("details",null,"mt-3");caveats.append(el("summary","Metodologia e limitações dos candidatos","cursor-pointer text-gray-400"));
   for(const l of research.limitations||[])caveats.append(el("p",l,"text-xs text-gray-400 mt-1"));section.append(caveats);out.append(section);
  }
  if(x.premium_partial){const p=x.premium_partial,b=el("section",null,"border border-gray-700 rounded-lg p-4 my-4");
   b.append(el("h4","Qualidade Premium — variante com reserva CDI","font-semibold text-white"),el("p","Carteira inicial: "+fmt(p.fixed_pct)+" | Rebalanceada: "+fmt(p.dynamic_pct)+" | CDI: "+fmt(p.cdi_pct),"mt-2"),el("p","Posições iniciais: "+p.initial_selected+"; seleções mensais: "+p.min_selected+" a "+p.max_selected+".","text-xs text-gray-400 mt-1"),el("p",p.limitations,"text-xs text-yellow-300 mt-1"));out.append(b);}
  if(x.financial_audit){const a=x.financial_audit,b=el("details",null,"border border-gray-700 rounded-lg p-4 my-4");b.append(el("summary","Auditoria financeira — homologação independente pendente","cursor-pointer text-yellow-300"));
   for(const s of ["Séries com 12 meses completos: "+a.complete_year,"Cotações comparáveis e coincidentes: "+a.quotes_matching+"/"+a.quotes_compared,"Séries idênticas com proventos registrados: "+a.identical_with_cash,"Eventos societários verificados na base: "+a.verified_events,"CDI anual: "+fmt(a.cdi_pct)+" ("+a.cdi_observations+" observações)"])b.append(el("p",s,"text-sm mt-2"));
   for(const l of a.limitations||[])b.append(el("p",l,"text-xs text-gray-400 mt-1"));out.append(b);}
  const detail=el("details",null,"mt-4");detail.append(el("summary","Metodologia, limitações e auditoria","cursor-pointer text-gray-400"));
  for(const l of x.limitations||[])detail.append(el("p","• "+l,"mt-1 text-xs text-gray-400"));
  const auditBtn=el("button","Consultar auditoria de cobertura","mt-2 px-3 py-1 rounded bg-gray-800 text-gray-300");auditBtn.type="button";
  const audit=el("pre",null,"whitespace-pre-wrap text-xs text-gray-400 mt-2");detail.append(auditBtn,audit);out.append(detail);
  auditBtn.addEventListener("click",async()=>{auditBtn.disabled=true;audit.textContent="Consultando…";try{const r=await fetch("/api/strategy-lab/readiness/"+encodeURIComponent(btn.dataset.kind),{credentials:"same-origin",cache:"no-store"});if(!r.ok)throw Error();const d=await r.json();const b=d.bolsai_coverage;audit.textContent=(b?"Histórico Bolsai: "+b.imported+" ativos; "+b.complete_12m+" com 12 meses.\n":"")+(d.missing||[]).join("\n");}catch(_){audit.textContent="Auditoria indisponível; os resultados persistidos continuam visíveis.";}finally{auditBtn.disabled=false;}});
 }
 btn.addEventListener("click",async()=>{
  btn.disabled=true;out.textContent="Carregando comparação histórica…";
  try{
   const res=await fetch("/api/strategy-lab/results/"+encodeURIComponent(btn.dataset.kind),{credentials:"same-origin",cache:"no-store"});
   if(!res.ok){out.textContent=res.status===403?"Comparação disponível apenas na conta proprietária.":res.status===404?"Ainda não existe uma simulação persistida para esta categoria.":"Não foi possível carregar a comparação. Tente novamente.";return;}
   const data=await res.json();if(data.status!=="EXPLORATORY_ONLY")throw Error();render(data);
  }catch(_){out.textContent="Falha ao carregar a comparação histórica. Tente novamente.";}
  finally{btn.disabled=false;}
 });
});