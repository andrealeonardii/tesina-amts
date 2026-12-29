"use strict";
const el = id => document.getElementById(id);
const fmt = (v, digits=1) => Number(v).toLocaleString("it-IT", {maximumFractionDigits:digits});
const dateLabel = iso => iso.split("-").reverse().join("/");
const clock = ts => new Date(ts*1000).toLocaleTimeString("it-IT",{hour:"2-digit",minute:"2-digit",timeZone:"Europe/Rome"});
const order = (a,b) => a.localeCompare(b,"it",{numeric:true});
const span = () => el("band").value.split("-").map(Number);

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
let archive,live,service,activeHour=-1,paceRequest=0,mapRequest=0;
const timeText=n=>n==null?"Dati insufficienti":Math.floor(Math.round(n)/60)+" min "+String(Math.round(n)%60).padStart(2,"0")+" s";
const hourName=h=>String(h).padStart(2,"0")+":00";
const currentTab=()=>sections.find(id=>location.hash==="#"+id)||"tempi";
function options(id,values,first) {
  const box=el(id),old=box.value;
  box.replaceChildren(...(first?[new Option(first,"")]:[]),...values.map(([k,v])=>new Option(v,k)));
  if ([...box.options].some(o=>o.value===old)) box.value=old;
}
async function getMetrics(url) {
  const response=await fetch(url,{signal:AbortSignal.timeout(45000)});
  if (!response.ok) throw new Error();
  return response.json();
}
async function loadPace() {
  const id=++paceRequest,mode=el("pacePeriod").value;
  el("status").textContent="Lettura dei tempi di viaggio…";
  try {
    archive??=await getMetrics("/api/tempi");
    if (mode==="today") live=await getMetrics("/api/tempi?today=1");
    if (id!==paceRequest||currentTab()!=="tempi") return;
    const days=Object.keys(archive.days).sort().reverse();
    options("paceDate",days.map(d=>[d,dateLabel(d)]));
    el("paceDateBox").hidden=!["day","week"].includes(mode);
    el("paceDateLabel").textContent=mode==="week"?"Settimana fino al":"Giorno";
    const end=el("paceDate").value;
    const records=mode==="today"?live:archive.days;
    const dates=Object.keys(records).sort().filter(d=>mode==="today"||mode==="all"||d===end||
      (mode==="week"&&d<=end&&Date.parse(end)-Date.parse(d)<7*86400000));
    const rows=dates.flatMap(d=>records[d].rows);
    const last=Math.max(0,...dates.map(d=>records[d].last));
    const range=dates.length?dateLabel(dates[0])+(dates.length>1?" – "+dateLabel(dates.at(-1)):""):"Nessuna data";
    el("status").textContent=range+" · "+dates.length+(dates.length===1?" giorno disponibile":" giorni disponibili")+(mode==="week"?" su 7":"")+
      (last?" · Ultimo GPS valido "+new Date(last*1000).toLocaleString("it-IT",{timeZone:"Europe/Rome",dateStyle:"short",timeStyle:"short"}):" · Dati insufficienti")+
      (mode==="today"?" · Aggiornamento ogni 5 minuti":" · Sono incluse anche giornate parziali.");
    options("paceLine",[...new Set(rows.map(r=>r[0]))].sort(order).map(l=>[l,l]),"Tutta la rete");
    drawHours(rows);
  } catch {
    if (currentTab()==="tempi"&&id===paceRequest) {
      drawHours([]);
      el("status").replaceChildren(node("span","Tempi non disponibili. "),button("Riprova",loadPace));
    }
  }
}
function drawHours(rows) {
  const line=el("paceLine").value;
  const stats=(hour,filter=line)=>{
    let sec=0,m=0,n=0;
    for (const [l,h,t,d,count] of rows) if (h===hour&&(!filter||filter===l)) {sec+=t;m+=d;n+=count;}
    const km=m/1000;
    return {km,sec,n,pace:km&&sec?sec/km:null,small:n<3||km<5};
  };
  const hours=Array.from({length:24},(_,h)=>stats(h)),day=stats(-1);
  const max=Math.max(60,...hours.map(v=>v.pace||0));
  const usable=hours.map((v,h)=>({...v,h})).filter(v=>v.pace&&!v.small).sort((a,b)=>b.pace-a.pace);
  const scope=line?"Linea "+line:"Tutta la rete";
  el("paceIntro").textContent=scope+" · "+(day.pace?"In media "+timeText(day.pace)+" per km"+(day.small?" (campione ridotto)":"")+". ":"Dati insufficienti. ")+
    (usable.length>1?"L’ora più lenta inizia alle "+hourName(usable[0].h)+" con "+timeText(usable[0].pace)+" per km. ":"")+"Più alta è la barra, più tempo serve. 4′18″ significa 4 minuti e 18 secondi. Seleziona un’ora per i dettagli.";
  const graph=el("hourChart");
  graph.replaceChildren();
  hours.forEach((v,h)=>{
    const b=button("",()=>{activeHour=h;detail();});
    b.className="hourBar"+(v.small?" few":"");
    b.disabled=!v.pace;
    b.title=hourName(h)+" – "+hourName(h+1)+" · "+timeText(v.pace)+(v.pace&&v.small?" · campione ridotto":"");
    b.setAttribute("aria-label",b.title);
    const fill=node("i"),slot=node("span");
    fill.style.height=(100*v.pace/max)+"%";
    slot.append(fill);
    b.append(node("small",v.pace?Math.floor(Math.round(v.pace)/60)+"′"+String(Math.round(v.pace)%60).padStart(2,"0")+"″":"–"),slot,node("b",String(h).padStart(2,"0")));
    graph.append(b);
  });
  function detail(){
    const v=activeHour<0?day:hours[activeHour];
    const label=activeHour<0?"Tutte le ore":hourName(activeHour)+" – "+hourName(activeHour+1);
    [...graph.children].forEach((b,h)=>b.setAttribute("aria-pressed",String(h===activeHour)));
    el("wholeDay").hidden=activeHour<0;
    el("hourRead").textContent=label+" · "+timeText(v.pace)+(v.pace?" per km · "+fmt(v.km)+" km osservati · "+fmt(v.n,0)+" corse"+(v.small?" · Campione ridotto":""):"");
    const walk=3600/Number(el("walk").value),bus=v.pace+Number(el("waitMin").value)*60;
    const delta=Math.round(walk)-Math.round(bus);
    el("walkResult").textContent=v.pace?"A piedi "+timeText(walk)+" · Bus con attesa "+timeText(bus)+". "+
      (delta?(delta>0?"In bus":"A piedi")+" risparmi "+timeText(Math.abs(delta))+".":"Stesso tempo."):"Dati insufficienti per il confronto.";
    el("lineHeading").textContent="Tempi per linea · "+label;
    el("lines").replaceChildren();
    const list=[...new Set(rows.map(r=>r[0]))].filter(l=>!line||l===line).map(l=>[l,stats(activeHour,l)]).filter(([,x])=>x.sec).sort((a,b)=>b[1].pace-a[1].pace);
    for (const [l,x] of list) row("lines",[button(l,()=>{el("paceLine").value=l;loadPace();el("tempi").scrollIntoView();}),
      timeText(x.pace)+(x.pace&&x.small?" · Pochi dati":""),x.pace?fmt(3600/x.pace)+" km/h":"—",fmt(x.n,0),fmt(x.km)+" km",fmt(x.sec/60)+" min"]);
    if (!list.length) row("lines",["Dati insufficienti"]);
  }
  el("wholeDay").onclick=()=>{activeHour=-1;detail();};
  el("walk").onchange=el("waitMin").onchange=detail;
  detail();
}
for (let n=0;n<=30;n++) el("waitMin").add(new Option(n+" min",n));
for (const id of ["paceLine","paceDate","pacePeriod"]) el(id).onchange=()=>{activeHour=-1;loadPace();};
setInterval(()=>{if (currentTab()==="tempi"&&el("pacePeriod").value==="today"&&!document.hidden) loadPace();},300000);
const widths=[1,3,5,7,9], inks=["#526574","#2677a6","#00846e","#b55b0b","#93285a"];
async function loadService(){
  const id=++mapRequest,day=el("serviceDay").value;
  el("status").textContent="Lettura del calendario GTFS…";
  try {
    if (!service||service.day!==day) {
      const result=await getMetrics("/api/copertura"+(day?"?day="+day:""));
      if (id!==mapRequest||currentTab()!=="copertura") return;
      service=result;
    }
    options("serviceDay",service.days.map(d=>[d,dateLabel(d)]));
    el("serviceDay").value=service.day;
    options("routeLine",[...new Set(service.paths.map(p=>p.line))].sort(order).map(l=>[l,l]),"Tutta la rete");
    el("status").textContent="GTFS · Calendario dal "+dateLabel(service.days[0])+" al "+dateLabel(service.days.at(-1))+" · "+
      (service.conflict?"Calendari discordanti. Conteggi sospesi.":service.versions.length>1?"Programmi coincidenti nelle versioni "+service.versions.join(" e ")+". Conteggiata solo la "+service.versions.at(-1)+".":"Versione "+service.versions[0]);
    renderMap();
  } catch {
    if (id===mapRequest&&currentTab()==="copertura") {
      layer?.clearLayers();el("paths").replaceChildren();el("coverageText").textContent="";
      el("status").replaceChildren(node("span","Calendario non disponibile. "),button("Riprova",loadService));
    }
  }
}
let gpsSerial=0;
async function checkService(){
  const stamp=++gpsSerial;
  el("gpsRows").replaceChildren();
  if(!service||!el("gpsCheck").open) return;
  el("gpsNote").textContent="Lettura riscontri GPS…";
  try{
    const rows=await getMetrics("/api/copertura/gps?day="+service.day);
    if(stamp!==gpsSerial) return;
    const line=el("routeLine").value;
    const list=Object.keys(rows).filter(l=>!line||l===line).sort(order);
    el("gpsNote").textContent=list.length?"Tutte le varianti della linea · Almeno due intervalli GPS validi e 300 m osservati per corsa.":"Nessun confronto GPS archiviato per questa selezione.";
    for(const l of list){
      const [n,k]=rows[l];
      row("gpsRows",[l,n,k,fmt((n-k)*100/n)+"%"]);
    }
  }catch{if(stamp===gpsSerial)el("gpsNote").textContent="Riscontri GPS non disponibili.";}
}
el("gpsCheck").ontoggle=checkService;
function renderMap(){
  if (!service) return;
  checkService();
  const {paths,shapes,stops}=service, totals=new Map(),served=new Map();
  for (const p of paths) {
    totals.set(p.line,(totals.get(p.line)||0)+p.count);
    for(const code of p.stops){
      if(!served.has(code)) served.set(code,new Set());
      served.get(code).add(p.line);
    }
  }
  const route=el("routeLine").value;
  const list=paths.filter(p=>!route||p.line===route).sort((a,b)=>order(a.line,b.line)||b.count-a.count);
  const title=p=>p.line+" · "+p.start+" → "+p.end;
  options("variant",list.map(p=>[p.line+"-"+p.shape,title(p)+" ("+p.count+")"]),"Tutte le varianti");
  const variant=el("variant").value;
  const entries=list.filter(p=>!variant||variant===p.line+"-"+p.shape);
  const active=new Set(entries.flatMap(p=>p.stops));
  el("coverageText").textContent=new Set(entries.map(p=>p.line)).size+" linee · "+entries.length+" tracciati · "+fmt(entries.reduce((n,p)=>n+p.count,0),0)+" corse programmate · "+fmt(active.size,0)+" fermate distinte";
  if(!map&&window.L){
    map=L.map("network",{preferCanvas:true,zoomAnimation:false}).setView([37.5,15.08],12);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",{maxZoom:19,attribution:'© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'}).addTo(map);
    layer=L.featureGroup().addTo(map);
  }
  if(!map) el("network").textContent="Cartografia non disponibile. Consulta i valori in tabella.";
  map?.invalidateSize();layer?.clearLayers();el("paths").replaceChildren();
  const drawn=[];
  // Raggruppa segmenti coincidenti anche se percorsi in direzioni opposte.
  const shared=new Map();
  function edge(a,b) {
    const u=a.join(","),v=b.join(",");
    return u<v?u+"|"+v:v+"|"+u;
  }
  for(const p of entries) {
    const pts=shapes[p.shape]||[];
    for(let i=1;i<pts.length;i++){
      const k=edge(pts[i-1],pts[i]);
      if(!shared.has(k)) shared.set(k,new Set());
      shared.get(k).add(p.line);
    }
  }
  function separate(){
    if(!map || map.getZoom()<14) {
      for(const x of drawn) x.path.setLatLngs(shapes[x.p.shape]);
      return;
    }
    for(const {p,path} of drawn){
      const pts=shapes[p.shape];
      path.setLatLngs(pts.map((pt,i)=>{
        const next=pts[i+1]||pts[i-1],lines=shared.get(edge(pt,next));
        if(!lines||lines.size<2) return pt;
        const names=[...lines].sort(order),idx=names.indexOf(p.line);
        const here=map.project(pt),other=map.project(next);
        const dx=other.x-here.x,dy=other.y-here.y;
        const shift=(idx-(names.length-1)/2)*7*(pt.join(",")<next.join(",")?1:-1)/(Math.hypot(dx,dy)||1);
        return map.unproject(L.point(here.x-dy*shift,here.y+dx*shift));
      }));
    }
  }
  if(map){
    if(map.amtsSeparate) map.off("zoomend",map.amtsSeparate);
    map.amtsSeparate=separate;
    map.on("zoomend",separate);
  }
  function focus(p,path,at){
    drawn.forEach(x=>x.path.setStyle({opacity:x.path===path?1:.34}));
    path.bringToFront();
    const box=node("div");
    box.append(node("strong",title(p)),node("p",totals.get(p.line)+" corse sulla linea · "+p.count+" su questa variante"));
    if(at){
      const xy=map.latLngToLayerPoint(at);
      const others=[...new Set(drawn.filter(x=>x.p.line!==p.line&&x.path.closestLayerPoint(xy)?.distance<=7).map(x=>x.p.line))].sort(order);
      if(others.length) box.append(node("div","Altre linee vicine · "+others.join(", ")));
    } else map.fitBounds(path.getBounds(),{padding:[24,24]});
    L.popup().setLatLng(at||path.getCenter()).setContent(box).openOn(map);
  }
  for(const p of entries){
    const count=totals.get(p.line),i=[20,50,100,200].filter(n=>count>n).length;
    let path;
    if(map&&shapes[p.shape]?.length){
      path=L.polyline(shapes[p.shape],{color:inks[i],weight:widths[i],opacity:.82}).addTo(layer);
      drawn.push({p,path});
      path.on("click",event=>focus(p,path,event.latlng));
    }
    const b=button(p.line,()=>{focus(p,path);el("network").scrollIntoView({block:"center"});});
    b.disabled=!path;
    row("paths",[b,p.start+" → "+p.end,count,p.count,p.stops.length]);
  }
  if(map&&el("showStops").checked) for(const code of active){
    if(!stops[code]) continue;
    const [name,lat,lon]=stops[code],lines=[...served.get(code)].sort(order);
    L.circleMarker([lat,lon],{radius:4,color:"#183831",weight:1.5,fillColor:"white",fillOpacity:1})
      .bindPopup(node("div",name+" · "+code+" · "+lines.length+" linee · "+lines.join(", "))).addTo(layer);
  }
  el("city").disabled=!map;el("city").onclick=()=>map.setView([37.511,15.083],14,{animate:false});
  el("extent").disabled=!layer?.getBounds().isValid();
  el("extent").onclick=()=>{map.closePopup();drawn.forEach(x=>x.path.setStyle({opacity:.82}));map.fitBounds(layer.getBounds(),{padding:[14,14],animate:false});};
  if(!el("extent").disabled) el("extent").onclick();
  separate();
  el("legend").replaceChildren(node("b","Corse al giorno per linea"),...["1–20","21–50","51–100","101–200","201+"].map((v,i)=>{
    const x=node("span"),key=node("i");key.style.background=inks[i];key.style.height=widths[i]+"px";x.append(key,v+" · "+widths[i]+" px");return x;
  }));
}
el("serviceDay").onchange=loadService;
el("routeLine").onchange=()=>{el("variant").value="";renderMap();};
el("showStops").onchange=el("variant").onchange=renderMap;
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
  const tab=currentTab();
  const special=tab==="tempi"||tab==="copertura";
  el("day").parentElement.hidden=special;
  if (!special&&!data) {loadDay(new URLSearchParams(location.search).get("day"));return;}
  el("body").hidden=false;
  for (const id of sections) el(id).hidden=id!==tab;
  for (const a of el("tabs").children) {
    if (a.hash==="#"+tab) a.setAttribute("aria-current","page");
    else a.removeAttribute("aria-current");
  }
  el("filters").hidden=tab!=="emissioni";
  if (tab==="tempi") return loadPace();
  if (tab==="copertura") return loadService();
  el("line").parentElement.hidden=tab==="emissioni";
  el("bandLabel").textContent=tab!=="copertura"?"Ora GPS":"Partenza GTFS";
  el("day").disabled=false;
  el("status").textContent=data.dayStatus;
  if (tab==="ottimizzazione") renderOptimization();
  if (tab==="emissioni") renderGrid();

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
el("band").onchange=render;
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
render();
