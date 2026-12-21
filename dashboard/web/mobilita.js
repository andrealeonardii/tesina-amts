"use strict";
const el = id => document.getElementById(id);
const fmt = (v, digits=1) => Number(v).toLocaleString("it-IT", {maximumFractionDigits:digits});
const dateLabel = iso => iso.split("-").reverse().join("/");
const clock = ts => new Date(ts*1000).toLocaleTimeString("it-IT",{hour:"2-digit",minute:"2-digit",timeZone:"Europe/Rome"});
const order = (a,b) => a.localeCompare(b,"it",{numeric:true});
const span = () => el("band").value.split("-").map(Number);
const selected = line => !el("line").value || el("line").value === line;
const sections = ["tempi","copertura","ambiente","emissioni","ottimizzazione"];
let data, map, layer, serial=0;
function node(tag,text) {
  const x = document.createElement(tag);
  if (text !== undefined) x.textContent = text;
  return x;
}
function row(id,values) {
  const tr = node("tr");
  for (const value of values) {
    const td=node("td");
    td.append(value);
    tr.append(td);
  }
  el(id).append(tr);
}
function button(text, fn) {
  const b=node("button",text);
  b.onclick=fn;
  return b;
}
function cards(id,values) {
  el(id).replaceChildren(...values.map(([label,value]) => {
    const box=node("div");
    box.append(node("small",label),node("strong",value));
    return box;
  }));
}
function total(points, [a,b]=span()) {
  let seconds=0, metres=0, intervals=0;
  for (const [line,h,dt,m,n] of points) {
    if (!selected(line) || h<a || h>=b) continue;
    seconds+=dt; metres+=m; intervals+=n;
  }
  const km=metres/1000;
  return {km, intervals, pace: km>=1 ? seconds/km : null, speed: km>=1 ? 3600*km/seconds : null};
}
function pace(value) {
  if (!value) return "—";
  const sec=Math.round(value);
  return Math.floor(sec/60)+":"+String(sec%60).padStart(2,"0");
}
function bars(id,rows) {
  const max=Math.max(1,...rows.map(r=>r[1]||0));
  el(id).replaceChildren(...rows.map(([label,val,hint])=>{
    const bar=node("div"), track=node("span"), fill=node("i");
    track.className="track";
    fill.style.width=(100*(val||0)/max)+"%";
    track.append(fill); bar.title=hint||"";
    bar.append(node("span",label),track,node("b",pace(val)));
    return bar;
  }));
}
function renderPace() {
  const v=total(data.pace);
  cards("speed",[["Tempo medio · min:s/km",pace(v.pace)],["Velocità media",v.speed ? fmt(v.speed)+" km/h":"—"],["Distanza osservata",fmt(v.km)+" km"]]);
  el("lines").replaceChildren();
  const lines=[...new Set(data.pace.map(r=>r[0]))].filter(selected);
  const items=lines.map(line=>[line,total(data.pace.filter(r=>r[0]===line))])
    .filter(([,v])=>v.intervals).sort((a,b)=>b[1].pace-a[1].pace);
  for (const [line,x] of items) {
    row("lines",[button(line,()=>{el("line").value=line;render();}),pace(x.pace),x.speed?fmt(x.speed):"—",fmt(x.km)]);
  }
  if (!items.length) row("lines",["Nessun dato","—","—","—"]);
  el("trendTitle").textContent=(el("line").value || "Tutta la rete")+" · 7 giorni in min:s/km";
  const week=[];
  for (let i=6;i>=0;i--) {
    const date=new Date(Date.parse(data.day)-i*86400000);
    const key=date.toISOString().slice(0,10), rec=data.week[key];
    const label=date.toLocaleDateString("it-IT",{weekday:"short",day:"2-digit",month:"2-digit",timeZone:"UTC"});
    week.push([label,rec?total(rec.pace).pace:null,rec?clock(rec.first)+" – "+clock(rec.last):"Senza dati"]);
  }
  bars("trend",week);
  bars("bands",[[0,5],[5,12],[12,18],[18,24]].map(([a,b])=>[a+" – "+b+" h",total(data.pace,[a,b]).pace]));
}
const colors=["#7b8690","#4d76b0","#138881","#bf620d","#8c2848"];
function renderMap() {
  const [a,b]=span(),mode=el("frequency").value;
  const paths=new Map();
  for (const [line,shape,h,start,end,plan,gps] of data.paths) {
    if (!selected(line)||h<a||h>=b) continue;
    const k=JSON.stringify([line,shape,start,end]);
    const v=paths.get(k)||{line,shape,start,end,plan:0,gps:0};
    v.plan+=plan;v.gps+=gps;paths.set(k,v);
  }
  if (!map && window.L) {
    map=L.map("network",{preferCanvas:true}).setView([37.5,15.08],12);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",{maxZoom:19,attribution:'© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'}).addTo(map);
    layer=L.featureGroup().addTo(map);
  }
  if (!map) el("network").textContent="Cartografia non disponibile. Consulta i valori in tabella.";
  map?.invalidateSize(); layer?.clearLayers();
  el("city").disabled=!map;
  el("city").onclick=()=>map.setView([37.511,15.083],14);
  el("extent").onclick=()=>map.fitBounds(layer.getBounds(),{padding:[12,12]});
  const entries=[...paths.values()];
  let scheduled=0, detected=0;
  for (const p of entries) {
    scheduled+=p.plan;detected+=p.gps;
    const value=mode==="gap" ? (p.plan-p.gps)/p.plan : p[mode]/(b-a);
    const levels=mode==="gap"?[0,.25,.5,.75]:[0,1,2,4];
    p.level=value===0 ? 0 : levels.filter(x=>value>=x).length;
  }
  el("coverageText").textContent=entries.length ? scheduled+" partenze previste · "+detected+" con riscontro GPS. Un’assenza non dimostra una cancellazione." : "Nessuna partenza GTFS nella selezione.";
  el("paths").replaceChildren();
  for (const p of entries.sort((x,y)=>y.level-x.level||order(x.line,y.line))) {
    const name=p.start+" → "+p.end, points=data.shapes[p.shape];
    let path;
    if (map && points?.length) {
      const tip=node("div");
      tip.append(node("b","Linea "+p.line),node("div",name),node("div",p.gps+" su "+p.plan+" corse con riscontro GPS"),node("div",fmt(p.plan/(b-a),2)+" previste/ora · "+fmt(p.gps/(b-a),2)+" rilevate/ora"));
      path=L.polyline(points,{color:colors[p.level],weight:2+2*p.level,opacity:.8,dashArray:p.level?null:"4 5"}).bindPopup(tip).addTo(layer);
    }
    const focus=button(p.line,()=>{map.fitBounds(path.getBounds(),{padding:[25,25]});path.bringToFront().openPopup();});
    focus.disabled=!path;
    row("paths",[focus,name,p.plan,p.gps,fmt(p.plan/(b-a),2),fmt(p.gps/(b-a),2)]);
  }
  el("extent").disabled=!layer?.getBounds().isValid();
  if (!el("extent").disabled) el("extent").onclick();
  const labels=mode==="gap"?["0%","<25%","25–<50%","50–<75%","≥75%"]:["0","<1","1–<2","2–<4","≥4"];
  el("legend").replaceChildren(node("b",mode==="gap"?"Senza GPS":"Corse/ora"),...labels.map((v,i)=>{
    const x=node("span"),key=node("i");key.style.background=colors[i];key.style.height=(2+i*2)+"px";x.append(key,v);return x;
  }));
}
// VTT-CR-00544-19, tabella 1. g/km allo scarico per CO2, CO, NOx e PM.
const factors=new Map([["Gasolio",[1117,.14,.10,.017]],["Metano (CNG)",[1068,.53,.09,.025]],["Elettrico",[0,0,0,0]]]);
const classLabel=info=>info?.euro==="EEV"?"EEV":info?.euro?"Euro "+info.euro:"Ignota";
let gridMap, overlay;
function renderGrid() {
  const [a,b]=span(), index=Number(el("species").value), unit=index?"g":"kg";
  const cells=new Map();
  let total=0;
  for (const [hour,y,x,...values] of data.grid||[]) {
    if (hour<a || hour>=b) continue;
    const key=y+","+x, value=values[index]/(index?1:1000);
    cells.set(key,(cells.get(key)||0)+value);
    total+=value;
  }
  el("gridTitle").textContent=cells.size ? fmt(total,3)+" "+unit+" · "+cells.size+" celle con emissioni" : "Nessuna percorrenza termica nella fascia";
  el("gridLegend").replaceChildren();
  if (!window.L) {el("gridMap").textContent="Cartografia non disponibile.";return;}
  if (!gridMap) {
    gridMap=L.map("gridMap",{preferCanvas:true}).setView([37.51,15.08],12);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",{maxZoom:19,attribution:'© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'}).addTo(gridMap);
    overlay=L.featureGroup().addTo(gridMap);
  }
  gridMap.invalidateSize();overlay.clearLayers();
  if (!cells.size) return;
  const max=Math.max(...cells.values()), cuts=[0,.05,.15,.35,.65].map(x=>x*max);
  const palette=["#feeb9d","#fec44f","#fb8d35","#da4023","#88132f"];
  for (const [key,value] of cells) {
    const [y,x]=key.split(",").map(Number);
    const color=palette[cuts.filter(c=>value>=c).length-1];
    L.rectangle([[y*.0045,x*.00567],[(y+1)*.0045,(x+1)*.00567]],
      {color:"#ffffff",weight:.6,fillColor:color,fillOpacity:.75})
      .bindTooltip(fmt(value,4)+" "+unit).addTo(overlay);
  }
  gridMap.fitBounds(overlay.getBounds(),{padding:[10,10],maxZoom:14});
  cuts.forEach((v,i)=>{
    const label=node("span"),swatch=node("i");
    swatch.style.background=palette[i];
    label.append(swatch,"≥ "+fmt(v,4)+" "+unit);
    el("gridLegend").append(label);
  });
}
function scenario(fleet,share) {
  const env=el("period").value==="all"?data.historyEnvironment:data.environment;
  const dynamic=el("method").value==="speed";
  const fixed=[0,0,0,0], varying=[0,0,0,0];
  let low=0, high=0, thermalKm=0, seconds=0, dwell=0;
  const groups=new Map(), candidates=[], baseline=[0,0,0,0], saved=[0,0,0,0];
  let km=0, known=0;
  for (const [bus,fuel,distance] of fleet) {
    const euro=data.catalog[bus]?.euro;
    const factor=fuel==="Metano (CNG)" && euro==="EEV"?data.eevFactors:factors.get(fuel);
    const label=factor?fuel:"Esclusi dalla stima";
    const g=groups.get(label)||[0,0];
    g[0]++;g[1]+=distance;groups.set(label,g);
    km+=distance;
    if (!factor) continue;
    known+=distance;
    if (!factor[0]) continue;
    const v=env[bus];
    thermalKm+=distance;low+=v[4];high+=v[5];seconds+=v[7];dwell+=v[8];
    const emissions=factor.map((n,i)=>{
      const fixedGrams=euro==="EEV"?v[i]:n*distance;
      fixed[i]+=fixedGrams;
      varying[i]+=v[i];
      const grams=dynamic?v[i]:fixedGrams;
      baseline[i]+=grams;
      return grams;
    });
    candidates.push({bus,fuel,euro,distance,emissions,centre:(dynamic||euro==="EEV")?v[6]:v[9]*factor[2]});
  }
  const score=(v,key)=>key==="oldest"?({EEV:2,VI:1}[v.euro]||0):key==="centre"?v.centre:key==="mix"?
    [0,2,3].reduce((n,i)=>n+v.emissions[i]/(baseline[i]||1),0):v.emissions[key];
  const choose=key=>[...candidates].sort((a,b)=>score(b,key)-score(a,key)||b.emissions[0]-a.emissions[0]||order(a.bus,b.bus))
    .slice(0,Math.round(candidates.length*share/100));
  const chosen=choose(el("strategy").value);
  for (const v of chosen) v.emissions.forEach((g,i)=>saved[i]+=g);
  el("comparison").replaceChildren();
  for (const option of el("strategy").options) {
    const list=choose(option.value);
    const sum=i=>list.reduce((n,v)=>n+v.emissions[i],0);
    row("comparison",[option.text,fmt(sum(0)/1000),fmt(sum(2)),fmt(sum(3),2),fmt(list.reduce((n,v)=>n+v.centre,0))]);
  }
  el("speedSummary").textContent=thermalKm && seconds ?
    "Termici inclusi · "+fmt(thermalKm*3600/seconds)+" km/h medi · "+fmt(100*dwell/seconds)+"% del tempo senza spostamento GPS significativo · "+fmt(100*low/thermalKm)+"% dei km sotto 10 km/h e "+fmt(100*high/thermalKm)+"% sopra 70 km/h." : "Nessun tratto termico disponibile.";
  return {fixed,varying,groups,candidates,chosen,baseline,saved,km,known};
}
const levels={confirmed:"Confermato",secondary:"Fonti secondarie",unverified:"Da verificare"};
function fleetForPeriod() {
  return el("period").value==="all" ? data.historyFleet : data.vehicles;
}
function showSources(bus,info) {
  const box=el("evidence");
  box.hidden=false;
  box.replaceChildren(node("strong","Bus "+bus+" · "+levels[info.confidence || "unverified"]));
  if (info.euro) box.append(node("p",[classLabel(info),info.euroBasis,info.euroConfidence && "Attendibilità "+info.euroConfidence,info.seriesYear && "Serie / consegna "+info.seriesYear,info.engine].filter(Boolean).join(" · ")));
  if (info.hypothesis) box.append(node("p","Ipotesi · "+info.hypothesis));
  if (info.note) box.append(node("p",info.note));
  for (const [label,url] of info.sources||[]) {
    const link=node("a",label);
    link.href=url; link.target="_blank"; link.rel="noopener noreferrer";
    box.append(link);
  }
  box.append(button("Chiudi",()=>{box.hidden=true;}));
}
function renderCatalog() {
  const fleet=fleetForPeriod();
  const counts={confirmed:0,secondary:0,unverified:0};
  const query=el("lookup").value.toUpperCase().replace(/^AMTS-/,"").trim();
  el("catalogRows").replaceChildren();
  el("evidence").hidden=true;
  for (const [bus,fuel,km,days] of fleet) {
    const info=data.catalog[bus]||{};
    const level=info.confidence||"unverified";
    counts[level]++;
    if (!bus.includes(query) || (el("level").value && el("level").value!==level)) continue;
    const badge=node("span",levels[level]);
    badge.className="confidence "+level;
    row("catalogRows",[button(bus,()=>showSources(bus,info)),info.model||info.brand||"Da verificare",
      fuel||"Da verificare",badge,info.euro?classLabel(info)+" · "+info.euroBasis:fuel==="Elettrico"?"Non applicabile":"Ignota",days||1,fmt(km)]);
  }
  if (!el("catalogRows").children.length) row("catalogRows",["Nessun risultato"]);
  el("confidenceSummary").textContent=fleet.length+" mezzi unici nel periodo · "+counts.confirmed+" confermati · "+counts.secondary+" da fonti secondarie · "+counts.unverified+" da verificare";
}
function renderEnvironment() {
  const share=Number(el("share").value);
  const all=el("period").value==="all";
  const strict=el("reliability").value==="confirmed";
  const source=fleetForPeriod();
  const thermal=source.filter(([,fuel])=>factors.get(fuel)?.[0]);
  const attributed=thermal.filter(([bus])=>data.catalog[bus]?.euro);
  const eev=thermal.filter(([bus])=>data.catalog[bus]?.euro==="EEV");
  const vi=thermal.filter(([bus])=>data.catalog[bus]?.euro==="VI");
  const distance=list=>list.reduce((sum,v)=>sum+v[2],0);
  el("euroSummary").textContent=thermal.length?
    "Prima dei filtri · "+vi.length+" Euro VI e "+eev.length+" EEV. Classe attribuita a "+attributed.length+" su "+thermal.length+" termici ("+fmt(100*attributed.length/thermal.length)+"% dei mezzi, "+fmt(100*distance(attributed)/distance(thermal))+"% dei km termici). Classe ignota per "+(thermal.length-attributed.length)+". Le fonti riguardano serie, lotti o gamme. Nessuna verifica sul singolo libretto.":"Nessun termico osservato.";
  const fleet=source.map(([bus,fuel,km])=>{
    const info=data.catalog[bus]||{};
    const excluded=(strict && info.confidence!=="confirmed") ||
      (el("euroFilter").value==="series" && fuel!=="Elettrico" && info.euro!=="VI") ||
      (el("euroFilter").value==="eev" && fuel!=="Elettrico" && info.euro!=="EEV");
    return [bus,excluded?null:fuel,km];
  });
  const {fixed,varying,groups,candidates,chosen,baseline,saved,km,known}=scenario(fleet,share);
  const period=all ? dateLabel(data.days.at(-1))+" – "+dateLabel(data.days[0])+" · "+data.days.length+" giorni con GPS" : dateLabel(data.day);
  el("day").disabled=all;
  if (all) el("status").textContent="Intero storico · "+period+" · Ogni matricola è conteggiata una sola volta. Le percorrenze includono giornate parziali.";
  else el("status").textContent=data.dayStatus;
  el("percent").textContent=share+"%";
  for (const b of el("presets").children) b.setAttribute("aria-pressed",b.value===String(share));
  el("scope").textContent=period+" · "+fleet.length+" mezzi con percorrenza · "+fmt(known)+" su "+fmt(km)+" km inclusi nelle stime. Percentuale arrotondata al mezzo più vicino.";
  cards("climate",[["Mezzi termici sostituiti",chosen.length+" su "+candidates.length],["CO₂ evitata",fmt(saved[0]/1000)+" kg"],["Riduzione CO₂",baseline[0]?fmt(100*saved[0]/baseline[0])+"%":"—"]]);
  for (const id of ["pollutants","fuels","chosen"]) el(id).replaceChildren();
  ["CO₂ (kg)","CO (g)","NOx (g)","PM (g)"].forEach((label,i)=>{
    const amount=x=>fmt(x/(i?1:1000),2);
    row("pollutants",[label,amount(fixed[i]),amount(varying[i]),amount(baseline[i]),amount(Math.max(0,baseline[i]-saved[i])),amount(saved[i]),baseline[i]?fmt(100*saved[i]/baseline[i])+"%":"—"]);
  });
  for (const [key,[count,m]] of groups) row("fuels",[key,count,fmt(m)]);
  for (const v of chosen) row("chosen",[v.bus,v.fuel,classLabel(v),fmt(v.distance),fmt(v.emissions[0]/1000)]);
  if (!chosen.length) row("chosen",["Nessun mezzo","—","—","—","—"]);
}
function render() {
  if (!data) return;
  const tab=sections.find(id=>location.hash==="#"+id)||"tempi";
  for (const id of sections) el(id).hidden=id!==tab;
  for (const a of el("tabs").children) {
    if (a.hash==="#"+tab) a.setAttribute("aria-current","page");
    else a.removeAttribute("aria-current");
  }
  el("filters").hidden=tab==="ambiente" || tab==="ottimizzazione";
  el("line").parentElement.hidden=tab==="emissioni";
  el("bandLabel").textContent=tab!=="copertura"?"Ora GPS":"Partenza GTFS";
  el("day").disabled=false;
  el("status").textContent=data.dayStatus;
  if (tab==="ottimizzazione") renderOptimization();
  if (tab==="emissioni") renderGrid();
  if (tab==="tempi") renderPace();
  if (tab==="copertura") renderMap();
  if (tab==="ambiente") {renderEnvironment();renderCatalog();}
}
async function loadDay(day) {
  const request=++serial;
  el("body").hidden=true;
  el("status").textContent="Caricamento indicatori…";
  try {
    const response=await fetch("/api/mobilita"+(day?"?day="+encodeURIComponent(day):""),{signal:AbortSignal.timeout(25000)});
    if (!response.ok) throw new Error();
    const result=await response.json();
    if (request!==serial) return;
    if (!result.days.length) {el("status").textContent="Nessuna giornata archiviata.";return;}
    data=result;
    el("factors").replaceChildren();
    for (const [fuel,values] of factors) row("factors",[fuel+(values[0]?" · Euro VI":""),...values.map(x=>fmt(x,3))]);
    row("factors",["Metano (CNG) · EEV",...data.eevFactors.map(x=>fmt(x,3))]);
    updateLocation();
    el("day").replaceChildren(...data.days.map(d=>new Option(dateLabel(d),d)));
    el("day").value=data.day;el("day").disabled=false;
    const old=el("line").value;
    const routes=[...new Set([...data.pace,...data.paths].map(r=>r[0]))].sort(order);
    el("line").replaceChildren(new Option("Tutta la rete",""),...routes.map(line=>new Option(line,line)));
    if (routes.includes(old)) el("line").value=old;
    data.dayStatus="Storico · GPS dalle "+clock(data.first)+" alle "+clock(data.last)+" · Possibili lacune interne."+
      (data.inferred?" Alcuni orari sono ricostruiti dalle versioni GTFS 188 e 190.":"")+
      (!data.paths.length?" Calendario GTFS non disponibile per questa data.":"");
    el("body").hidden=false;
    render();
  } catch (error) {
    if (request!==serial) return;
    el("status").textContent="Lettura non riuscita. Riprova o seleziona un altro giorno.";
    console.error(error.name);
  }
}

for (const n of [0,10,20,50,100]) {
  const b=button(n+"%",()=>{el("share").value=n;renderEnvironment();});
  b.value=n;el("presets").append(b);
}
for (let h=0;h<24;h++) el("band").add(new Option(String(h).padStart(2,"0")+":00 – "+String(h+1).padStart(2,"0")+":00",h+"-"+(h+1)));
el("day").onchange=()=>loadDay(el("day").value);
for (const id of ["line","band","frequency"]) el(id).onchange=render;
if (new URLSearchParams(location.search).get("period")==="all") el("period").value="all";
function updateLocation() {
  const query=new URLSearchParams({day:data.day});
  if (el("period").value==="all") query.set("period","all");
  history.replaceState(null,"","?"+query+location.hash);
}
el("period").onchange=()=>{updateLocation();render();};
el("species").onchange=renderGrid;
for (const id of ["reliability","strategy","method","euroFilter"]) el(id).onchange=renderEnvironment;
el("lookup").oninput=renderCatalog;
el("level").onchange=renderCatalog;
el("share").oninput=renderEnvironment;
window.addEventListener("hashchange",render);
loadDay(new URLSearchParams(location.search).get("day"));
