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
  }catch(_){out.textContent="Auditoria indisponível. Nenhum resultado histórico foi calculado.";}
  finally{btn.disabled=false;}
 });
});
