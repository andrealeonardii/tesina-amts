"use strict";
let planning, planLoading=false, planMode=1, swapMap, swapLayer;
const planNames=["Distribuzione attuale","Riassegnazione","Elettrificazione"];
const swapColors=["#99440c","#125cad"];

async function renderOptimization() {
  el("day").disabled=true;
  el("status").textContent="Intero storico · Simulazioni alternative a parità di percorsi osservati.";
  if (planning) {drawPair();return;}
  if (planLoading) return;
  planLoading=true;
  el("optStatus").textContent="Lettura dei profili giornalieri…";
  try {
    const response=await fetch("/api/ottimizzazione",{signal:AbortSignal.timeout(25000)});
    if (!response.ok) throw new Error();
    planning=await response.json();
    const {days,swaps,lines}=planning;
    if (!days.length) {planning=null;el("optStatus").textContent="Nessuna giornata disponibile.";return;}
    el("optBody").hidden=false;
    el("optStatus").textContent=dateLabel(days[0])+" – "+dateLabel(days.at(-1))+" · "+days.length+" giorni con GPS, anche parziali · "+swaps.length+" scambi su "+new Set(swaps.map(s=>s.day)).size+" giorni.";
    el("swapDay").replaceChildren(new Option("Tutti i giorni",""),...days.slice().reverse().map(d=>new Option(dateLabel(d),d)));
    el("mapMode").onchange=()=>{planMode=Number(el("mapMode").value);drawPair();};
    el("swapDay").onchange=()=>filterSwaps();
    el("swapSelect").onchange=drawPair;
    el("optLines").replaceChildren();
    for (const line of Object.keys(lines).sort(order)) {
      const v=lines[line], d=v.Gasolio||0, c=v["Metano (CNG)"]||0, e=v.Elettrico||0;
      row("optLines",[line,fmt(d),fmt(c),fmt(e),fmt(100*e/(d+c+e))+"%"]);
    }
    el("scenarios").replaceChildren();
    el("optTotals").replaceChildren();
    const {total,reassigned,saved,chosen}=planning;
    [[0,0,0,0],reassigned,saved].forEach((gain,i)=>{
      const left=total.map((v,k)=>v-gain[k]);
      const b=button(planNames[i],()=>{planMode=i;drawPair();});
      b.append(node("strong",fmt(left[0]/1000)+" kg CO₂"),node("small",[
        "Percorrenze osservate",swaps.length+" scambi · stessa flotta",chosen.length+" sostituzioni · bilanciata"
      ][i]));
      el("scenarios").append(b);
      row("optTotals",[planNames[i],fmt(left[0]/1000),fmt(left[2]),fmt(left[3],2),fmt(left[1]),total[0]?fmt(100*gain[0]/total[0],2)+"%":"—"]);
    });
    filterSwaps();
  } catch {
    planning=null;
    el("optBody").hidden=true;
    el("optStatus").replaceChildren(node("span","Storico non disponibile. "),button("Riprova",renderOptimization));
  } finally {planLoading=false;}
}

function filterSwaps() {
  const selector=el("swapSelect");
  selector.replaceChildren();
  el("swapRows").replaceChildren();
  planning.swaps.forEach(({day,pair,gain},i)=>{
    if (el("swapDay").value && el("swapDay").value!==day) return;
    const names=pair.map(p=>p.bus+" · "+p.line);
    selector.add(new Option(dateLabel(day)+" · "+names.join(" ↔ ")+" · "+fmt(gain[0]/1000)+" kg",i));
    const show=button(dateLabel(day),()=>{
      selector.value=String(i);planMode=1;drawPair();
      el("swapView").scrollIntoView({block:"center"});
    });
    row("swapRows",[show,...names,fmt(gain[0]/1000),fmt(gain[2]),fmt(gain[3],2)]);
  });
  selector.disabled=!selector.options.length;
  drawPair();
}

function drawPair() {
  const {chosen,swaps,shapes}=planning;
  el("mapMode").value=String(planMode);
  [...el("scenarios").children].forEach((b,i)=>{
    b.setAttribute("aria-pressed",String(i===planMode));
    el("optTotals").children[i].classList.toggle("active",i===planMode);
  });
  el("scenarioNote").textContent=[
    "I mezzi mantengono le linee osservate. La tabella per linea riporta i km per alimentazione.",
    "Si scambiano i servizi giornalieri di termici ed elettrici già in flotta. Il risparmio include il termico sul percorso più breve.",
    "Sostituzione del 20% dei termici, arrotondato al mezzo più vicino, a parità di linee. Priorità bilanciata per CO₂, NOx e PM. Matricole in ordine di priorità · "+chosen.join(", ")+"."
  ][planMode];
  const selector=el("swapSelect"), s=swaps[selector.value];
  el("swapView").hidden=!s;
  el("swapEmpty").hidden=!!s;
  [...el("swapRows").children].forEach((r,i)=>r.classList.toggle("active",i===selector.selectedIndex));
  if (!s) return;
  if (el("ottimizzazione").hidden) return;
  const {day,pair,gain,limit}=s;
  el("swapTitle").textContent=dateLabel(day)+" · "+planNames[planMode];
  el("pairInfo").replaceChildren();
  if (window.L && !swapMap) {
    swapMap=L.map("swapMap",{preferCanvas:true}).setView([37.51,15.08],12);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",{maxZoom:19,attribution:'© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'}).addTo(swapMap);
    swapLayer=L.featureGroup().addTo(swapMap);
  }
  if (!swapMap) el("swapMap").textContent="Cartografia non disponibile. Consulta i dettagli delle linee.";
  swapMap?.invalidateSize();swapLayer?.clearLayers();
  pair.forEach((p,i)=>{
    const assigned=planMode===1?pair[1-i].bus:p.bus;
    const replaced=planMode===2 && chosen.includes(assigned);
    const label="Linea "+p.line+" · "+(replaced?"Elettrico al posto del "+assigned:
      (planMode===1?p.bus+" → ":"")+assigned+" · "+(data.catalog[assigned]?.fuel||""));
    const box=node("div");box.style.borderColor=swapColors[i];
    box.append(node("strong",label),
      node("p",fmt(p.km)+" km nel giorno · "+fmt(p.share*100)+"% sulla linea · "+fmt(p.speed)+" km/h"),
      node("p",clock(p.start)+" – "+clock(p.end)+" · GPS valido "+fmt(p.coverage*100)+"% · "+p.stops+" soste rilevate"));
    if (planMode===1) box.append(node("p",assigned+" già osservato su questa linea per "+fmt(p.prior)+" km."));
    if (p.fallback) box.append(node("p",p.shapes.length?"Tracciato indicativo da altre corse della linea.":"Tracciato GTFS assente."));
    el("pairInfo").append(box);
    if (swapLayer) for (const key of p.shapes) {
      if (!shapes[key]?.length) continue;
      L.polyline(shapes[key],{color:swapColors[i],weight:i?4:6,opacity:.85,dashArray:i?"9 6":null})
        .bindTooltip(node("span",label)).addTo(swapLayer);
    }
  });
  if (swapLayer?.getBounds().isValid()) swapMap.fitBounds(swapLayer.getBounds(),{padding:[20,20],maxZoom:15});
  el("swapGain").textContent=planMode===1?
    "Risparmio netto del giorno · "+fmt(gain[0]/1000)+" kg CO₂ e "+fmt(gain[2])+" g NOx.":
    planMode===0?"Assegnazione osservata prima dello scambio.":chosen.includes(pair[0].bus)?"Il termico della coppia è fra i mezzi da sostituire.":"Questa coppia resta invariata nella strategia bilanciata.";
  el("swapCaveat").textContent="Massimo giornaliero osservato del "+pair[1].bus+" · "+fmt(limit)+" km. Autonomia effettiva e ricariche da verificare.";
}
