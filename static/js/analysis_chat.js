/* Modal-scoped conversation: no persistent browser history, no autoplay recording. */
window.ScopeAnalysisChat = (() => {
    let ctx=null, turns=[], revision=0, busy=false, recorder=null, stream=null, timer=null, voice=null;
    const el=id=>document.getElementById(id);
    function stopTracks(){if(stream)stream.getTracks().forEach(t=>t.stop());stream=null;clearTimeout(timer);}
    function clear(){
        revision++; ctx=null; turns=[]; busy=false; voice=null;
        if(recorder && recorder.state!=="inactive") recorder.stop();
        stopTracks(); recorder=null;
        if(el("analysis-chat-log"))el("analysis-chat-log").replaceChildren();
        if(el("analysis-chat-input"))el("analysis-chat-input").value="";
        if(el("analysis-chat-status"))el("analysis-chat-status").textContent="";
        if(el("analysis-chat-audio")){el("analysis-chat-audio").removeAttribute("src");el("analysis-chat-audio").hidden=true;}
        if(el("analysis-chat-mic"))el("analysis-chat-mic").textContent="🎙";
        if(el("analysis-chat-discard"))el("analysis-chat-discard").hidden=true;
        if(el("analysis-chat"))el("analysis-chat").hidden=true;
        setButtons();
    }
    function begin(kind,ticker,market,analysis){
        clear();
        if(!el("analysis-chat"))return;
        ctx={kind,ticker,market,initial:String(analysis||"").slice(0,6000)};
        el("analysis-chat").hidden=false;
        setButtons();
    }
    function setButtons(){
        if(!el("analysis-chat-send"))return;
        el("analysis-chat-send").disabled=busy||!ctx||!!recorder;
        el("analysis-chat-mic").disabled=busy||!ctx;
        el("analysis-chat-input").disabled=busy||!ctx;
    }
    function status(s){if(el("analysis-chat-status"))el("analysis-chat-status").textContent=s;}
    function add(role,text){
        const box=document.createElement("div");
        box.className="rounded-lg p-3 whitespace-pre-wrap break-words "+(role==="user"?"bg-dark-700 text-white":"bg-dark-900 text-gray-200");
        const label=document.createElement("p");label.className="font-semibold text-xs text-primary mb-1";
        label.textContent=role==="user"?"Você":"IA";box.append(label,document.createTextNode(text));
        if(role==="assistant"&&"speechSynthesis" in window){
            const b=document.createElement("button");b.type="button";b.className="block text-xs text-primary mt-2";b.textContent="🔊 Ouvir resposta";
            b.addEventListener("click",()=>{speechSynthesis.cancel();const u=new SpeechSynthesisUtterance(text);u.lang="pt-BR";speechSynthesis.speak(u);});box.append(b);
        }
        el("analysis-chat-log").append(box);
        while(el("analysis-chat-log").children.length>16)el("analysis-chat-log").firstElementChild.remove();
        el("analysis-chat-log").scrollTop=el("analysis-chat-log").scrollHeight;
    }
    function discard(){
        voice=null;const a=el("analysis-chat-audio");if(a){a.removeAttribute("src");a.hidden=true;}
        el("analysis-chat-discard").hidden=true;
        status("Áudio descartado.");
    }
    async function mic(){
        if(!ctx||busy)return;
        if(recorder){if(recorder.state!=="inactive")recorder.stop();return;}
        if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder){status("Microfone indisponível neste navegador. Digite a pergunta.");return;}
        discard();
        const rev=revision;
        try{
            const local=await navigator.mediaDevices.getUserMedia({audio:true});
            if(rev!==revision||!ctx){local.getTracks().forEach(t=>t.stop());return;}
            stream=local;
            const types=["audio/webm;codecs=opus","audio/ogg;codecs=opus","audio/mp4"];
            const type=types.find(t=>MediaRecorder.isTypeSupported(t));
            if(!type)throw Error("unsupported");
            const r=new MediaRecorder(stream,{mimeType:type,audioBitsPerSecond:32000});
            recorder=r;
            let chunks=[],bytes=0;
            r.ondataavailable=e=>{if(e.data.size){bytes+=e.data.size;if(bytes<=1000000)chunks.push(e.data);else if(r.state!=="inactive")r.stop();}};
            r.onstop=()=>{
                if(recorder===r){stopTracks();recorder=null;}
                if(rev!==revision||!ctx)return;
                el("analysis-chat-mic").textContent="🎙";
                if(!chunks.length||bytes>1000000){status("Áudio inválido ou muito grande.");setButtons();return;}
                const blob=new Blob(chunks,{type:r.mimeType.split(";")[0]});
                const reader=new FileReader();
                reader.onload=()=>{
                    if(rev!==revision||!ctx)return;
                    voice={audio:String(reader.result).split(",")[1],mime:blob.type};
                    const a=el("analysis-chat-audio");a.src=reader.result;a.hidden=false;
                    el("analysis-chat-discard").hidden=false;status("Áudio pronto. Ouça, descarte ou clique em Enviar.");setButtons();
                };
                reader.onerror=()=>{if(rev===revision){status("Falha ao preparar áudio.");setButtons();}};
                reader.readAsDataURL(blob);
            };
            r.onerror=()=>{if(r.state!=="inactive")r.stop();if(rev===revision)status("Falha no microfone.");};
            r.start(250);timer=setTimeout(()=>{if(r.state!=="inactive")r.stop();},30000);
            el("analysis-chat-mic").textContent="⏹";status("Gravando (até 30 segundos). Clique novamente para parar.");setButtons();
        }catch(_){stopTracks();recorder=null;status("Não foi possível usar o microfone. Verifique a permissão ou digite.");setButtons();}
    }
    async function send(){
        if(!ctx||busy||recorder)return;
        const question=el("analysis-chat-input").value.trim();
        if(!question&&!voice)return;
        const rev=revision,clip=voice;
        busy=true;setButtons();status("Consultando IA...");
        try{
            const res=await fetch("/api/analysis/chat",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","Accept":"application/json"},body:JSON.stringify({...ctx,question,history:turns.slice(-8),...(clip||{})})});
            if(rev!==revision)return;
            if(!res.ok){status(res.status===429?"Limite temporário de conversa. Tente mais tarde.":res.status===401?"Entre na sua conta para conversar.":"IA indisponível. Sua mensagem foi preservada.");return;}
            const data=await res.json();if(rev!==revision)return;
            if(data.status!=="success"||typeof data.answer!=="string")throw Error("invalid");
            const label=(clip?"[Mensagem de voz] ":"")+question;
            add("user",label);add("assistant",data.answer);
            turns.push({role:"user",text:label},{role:"assistant",text:data.answer.slice(0,3000)});turns=turns.slice(-8);
            el("analysis-chat-input").value="";discard();status("Resposta gerada. Continue sua pergunta.");
        }catch(_){if(rev===revision)status("Falha de conexão. Sua mensagem foi preservada.");}
        finally{if(rev===revision){busy=false;setButtons();}}
    }
    document.addEventListener("DOMContentLoaded",()=>{
        el("analysis-chat-send")?.addEventListener("click",send);
        el("analysis-chat-mic")?.addEventListener("click",mic);
        el("analysis-chat-discard")?.addEventListener("click",discard);
        el("analysis-chat-input")?.addEventListener("keydown",e=>{if(e.key==="Enter"&&!e.shiftKey){e.preventDefault();send();}});
        window.addEventListener("pagehide",clear);
    });
    return {begin,clear};
})();
