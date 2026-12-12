"use strict";

const byId = id => document.getElementById("report-" + id);
const clock = new Intl.DateTimeFormat("it-IT", {
  timeZone: "Europe/Rome", hour: "2-digit", minute: "2-digit", second: "2-digit",
});
let currentBus = "", analysis;

function timeLabel(seconds) {
  return seconds == null ? "" : clock.format(seconds * 1000);
}
function delta(seconds) {
  return seconds == null ? "" : (seconds > 0 ? "+" : "") + seconds + " s";
}
function row(stop) {
  return [stop.name, timeLabel(stop.plannedIn), timeLabel(stop.gpsIn), delta(stop.inDelta),
    timeLabel(stop.plannedOut), timeLabel(stop.gpsOut), delta(stop.outDelta)];
}
function renderTrip() {
  const trip = analysis.trips[Number(byId("trip").value)];
  const route = trip.route;
  byId("route").textContent = route
    ? route.near + " / " + route.total + " posizioni entro " + route.threshold + " m dal percorso GTFS. " +
      route.far + " oltre la soglia."
    : "Geometria GTFS non disponibile per questa corsa.";
  const covered = trip.stops.filter(s => s.gpsIn != null || s.gpsOut != null).length;
  byId("coverage").textContent = covered + " / " + trip.stops.length + " fermate con almeno un passaggio misurabile.";
  byId("stops").replaceChildren(...trip.stops.map(stop => {
    const tr = document.createElement("tr");
    for (const [index, value] of row(stop).entries()) {
      const td = document.createElement(index ? "td" : "th");
      if (!index) td.scope = "row";
      td.textContent = value || "—";
      tr.append(td);
    }
    return tr;
  }));
}
async function loadReport() {
  currentBus = byId("bus").value.trim().replace(/^AMTS-/i, "");
  if (!/^[a-zA-Z0-9_-]{1,80}$/.test(currentBus)) {
    byId("status").textContent = "Inserisci un ID di autobus valido.";
    return;
  }
  byId("load").disabled = true;
  byId("result").hidden = true;
  byId("status").textContent = "Analisi dei GPS in corso…";
  try {
    const response = await fetch("/api/collaudo/" + encodeURIComponent(currentBus),
      {cache:"no-store", signal:AbortSignal.timeout(20000)});
    if (!response.ok) throw new Error("GPS non disponibili");
    analysis = await response.json();
    if (!analysis.trips.length) {
      const end = analysis.scheduleEnd?.replace(/^(\d{4})(\d{2})(\d{2})$/, "$3/$2/$1");
      byId("status").textContent = analysis.fixes
        ? "Nessuna corsa confrontabile con il GTFS caricato" + (end ? " (calendario fino al " + end + ")" : "") +
          ". GPS trovati: " + analysis.fixes + "."
        : "Nessuna posizione GPS di questo bus nelle ultime 24 ore.";
      return;
    }
    byId("status").textContent = "Bus " + currentBus + " · " + analysis.trips.length +
      " corse confrontabili nel campione · " + analysis.fixes + " fix GPS letti.";
    byId("trip").replaceChildren(...analysis.trips.map((trip, i) =>
      new Option(trip.date + " · Linea " + trip.line + " · Corsa " + trip.id, String(i))));
    byId("result").hidden = false;
    renderTrip();
  } catch {
    byId("status").textContent = "Analisi non disponibile. Riprova tra poco.";
  } finally { byId("load").disabled = false; }
}

byId("form").onsubmit = event => { event.preventDefault(); loadReport(); };
byId("trip").onchange = renderTrip;
byId("export").onclick = () => {
  const trip = analysis.trips[Number(byId("trip").value)];
  const lines = [["Bus","Data servizio","Linea","Corsa","Fermata","Arrivo GTFS","Ingresso GPS",
    "Scarto arrivo (s)","Partenza GTFS","Uscita GPS","Scarto partenza (s)"]];
  for (const stop of trip.stops) {
    lines.push([currentBus,trip.date,trip.line,trip.id,stop.name,timeLabel(stop.plannedIn),
      timeLabel(stop.gpsIn),stop.inDelta,timeLabel(stop.plannedOut),timeLabel(stop.gpsOut),stop.outDelta]);
  }
  const csv = lines.map(line => line.map(value => {
    const raw = String(value ?? "");
    const safe = typeof value === "string" && /^\s*[=+@-]/.test(raw) ? "'" + raw : raw;
    return '"' + safe.replace(/"/g, '""') + '"';
  }).join(";")).join("\r\n");
  const url = URL.createObjectURL(new Blob(["\uFEFF", csv],{type:"text/csv;charset=utf-8"}));
  const link = document.createElement("a");
  link.href = url;
  link.download = "Collaudo-AMTS-" + currentBus + ".csv";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};
const selected = new URLSearchParams(location.search).get("bus");
if (selected) { byId("bus").value = selected; loadReport(); }
fetch("/api/fleet",{cache:"no-store"}).then(response => response.ok ? response.json() : null)
  .then(data => {
    if (data) byId("fleet").replaceChildren(...data.buses.map(bus => new Option(bus.line || "", bus.id)));
  }).catch(() => {});
