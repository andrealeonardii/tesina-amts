"use strict";

const ui = Object.fromEntries(["prev", "next", "day", "live", "status", "coverage", "line", "band", "result", "timing",
  "map", "segments", "segments-summary"].map(id => [id, document.getElementById("performance-" + id)]));
const clock = new Intl.DateTimeFormat("it-IT", {
  day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Europe/Rome",
});
const lineOrder = new Intl.Collator("it", {numeric: true});
let dataset, map, layer;

function node(tag, label) {
  const element = document.createElement(tag);
  element.textContent = label;
  return element;
}

function slotLabel(hour) {
  return `${String(hour).padStart(2, "0")}:00–${String(hour + 2).padStart(2, "0")}:00`;
}

function duration(seconds) {
  const magnitude = Math.abs(seconds);
  const amount = magnitude >= 60
    ? `${Math.floor(magnitude / 60)} min ${magnitude % 60} s`
    : `${magnitude} s`;
  return (seconds > 0 ? "+" : seconds < 0 ? "−" : "") + amount;
}

function options(control, choices) {
  const current = control.value;
  control.replaceChildren(new Option("Tutte", "all"),
    ...choices.map(([value, label]) => new Option(label, value)));
  if ([...control.options].some(option => option.value === current)) control.value = current;
  control.disabled = !choices.length;
}

function filter(items) {
  return items.filter(item => (ui.line.value === "all" || item.line === ui.line.value) &&
    (ui.band.value === "all" || String(item.band) === ui.band.value));
}

function render() {
  const timing = filter(dataset.timing).sort((a, b) => lineOrder.compare(a.line, b.line) || a.band - b.band);
  const rows = timing.map(item => {
    const row = node("tr", "");
    const pct = Math.round(item.onTime * 100 / item.count);
    for (const value of [item.line, slotLabel(item.band), item.count, `${pct}%`, duration(item.median)]) {
      row.append(node("td", value));
    }
    return row;
  });
  if (!rows.length) {
    const row = node("tr", "");
    const cell = node("td", "Nessun passaggio confrontabile per questi filtri.");
    cell.colSpan = 5;
    row.append(cell);
    rows.push(row);
  }
  ui.timing.replaceChildren(...rows);

  const segments = filter(dataset.segments);
  ui["segments-summary"].textContent = segments.length
    ? `Rallentamenti rilevati in ${segments.length} combinazioni di tratto, linea e fascia.`
    : "Nessun rallentamento ricorrente rilevato per questi filtri.";
  layer?.clearLayers();
  const entries = segments.map(segment => {
    const entry = node("li", "");
    const button = node("button", `${segment.line} · ${segment.origin} → ${segment.target}`);
    button.type = "button";
    const info = node("small", `${slotLabel(segment.band)} · ${segment.slow}/${segment.count} passaggi lenti · ${segment.buses} bus · ${duration(segment.extra)} mediano nei passaggi lenti`);
    entry.append(button, info);
    if (map) {
      const stroke = L.polyline(segment.path, {color: "#994214", weight: 6, opacity: .8,
        dashArray: segment.approximate ? "6 7" : null}).addTo(layer);
      const popup = node("div", "");
      popup.append(node("strong", button.textContent), node("p", info.textContent));
      stroke.bindPopup(popup);
      button.onclick = () => {
        map.fitBounds(stroke.getBounds(), {padding: [28, 28], maxZoom: 16});
        stroke.openPopup();
      };
    } else {
      button.disabled = true;
    }
    return entry;
  });
  ui.segments.replaceChildren(...entries);
  if (map && segments.length) {
    map.fitBounds(segments.flatMap(segment => segment.path), {padding: [24, 24], maxZoom: 15});
  } else if (map) {
    map.setView([37.512, 15.084], 12);
  }
}

const romeDay = new Intl.DateTimeFormat("sv-SE", {
  timeZone: "Europe/Rome", year: "numeric", month: "2-digit", day: "2-digit",
});
let selectedDay = "";
let pending, refreshTimer;
const reports = new Map();

let availableDays = [];
let measuredToday = "";

function updateArrows() {
  const today = romeDay.format(new Date());
  const current = selectedDay || today;
  const days = measuredToday === today ? [...availableDays, today] : availableDays;
  const previous = days.findLast(day => day < current);
  const next = days.find(day => day > current);
  ui.prev.disabled = !previous;
  ui.next.disabled = !next;
  ui.prev.onclick = previous ? () => load(previous) : null;
  ui.next.onclick = next ? () => load(next) : null;
}

async function refreshDays() {
  try {
    const response = await fetch("/api/prestazioni/giorni", {
      cache: "no-store", signal: AbortSignal.timeout(15000),
    });
    if (!response.ok) throw new Error("Giornate non disponibili");
    availableDays = await response.json();
    updateArrows();
  } catch {
    // Conserva l'ultimo elenco valido. Il calendario resta utilizzabile.
    setTimeout(refreshDays, 30000);
    return;
  }
  setTimeout(refreshDays, 300000);
}

async function load(day = selectedDay) {
  const today = romeDay.format(new Date());
  if (day && (day > today || day < ui.day.min)) return;
  clearTimeout(refreshTimer);
  pending?.abort();
  const controller = new AbortController();
  pending = controller;
  const timeout = setTimeout(() => controller.abort(), 45000);
  if (day !== selectedDay) {
    dataset = null;
    ui.result.hidden = true;
    ui.coverage.hidden = true;
    ui.line.disabled = ui.band.disabled = true;
  }
  selectedDay = day;
  ui.day.max = today;
  ui.day.value = day || today;
  updateArrows();
  ui.live.setAttribute("aria-pressed", String(!day));
  const label = day ? day.split("-").reverse().join("/") : "ultime 24 ore";
  if (!dataset) ui.status.textContent = "Caricamento · " + label;
  let waiting = false;
  try {
    let result = reports.get(day);
    if (!result) {
      const url = "/api/prestazioni" + (day ? "?day=" + day : "");
      const response = await fetch(url, {cache: "no-store", signal: controller.signal});
      if (!response.ok) throw new Error("Storico non disponibile");
      result = await response.json();
      if (pending !== controller) return;
      if ((result.day || "") !== day) throw new Error("Giorno inatteso");
      if (result.pending) {
        waiting = true;
        ui.status.textContent = label + " · Riepilogo in attesa di elaborazione.";
        return;
      }
      if (day && day < today) {
        reports.set(day, result);
        if (reports.size > 14) reports.delete(reports.keys().next().value);
      }
    }
    dataset = result;
    if (day === today) {
      measuredToday = dataset.trips ? today : "";
      updateArrows();
    }
    const range = dataset.asOf * 1000;
    const period = day
      ? label + (day === today ? " · fino alle " + clock.format(range).slice(-5) : " · giornata intera")
      : clock.format(range - 86400000) + " – " + clock.format(range) + " · ultime 24 ore";
    ui.status.textContent = period + (dataset.stale ? " · ultimo riepilogo salvato" : "");
    const latest = dataset.latestFix ? " · Ultimo GPS con corsa " + clock.format(dataset.latestFix * 1000) : "";
    ui.coverage.textContent = dataset.trips
      ? dataset.trips + " corse confrontabili · " + dataset.buses + " autobus" + latest
      : dataset.latestFix ? "GPS presenti, nessuna corsa confrontabile con gli orari." + latest
        : "Nessuna posizione GPS con codice corsa per il periodo selezionato.";
    if (dataset.reconstructedTrips) ui.coverage.textContent +=
      " · " + dataset.reconstructedTrips + " corse con orari ricostruiti da GTFS 188 e 190 (versione 189 assente)";
    ui.coverage.hidden = false;
    ui.result.hidden = !dataset.trips;
    if (!dataset.trips) return;
    map?.invalidateSize();
    if (!map && window.L) {
      map = L.map(ui.map).setView([37.512, 15.084], 12);
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
      }).addTo(map);
      layer = L.layerGroup().addTo(map);
    } else if (!window.L) {
      ui.map.textContent = "Mappa non disponibile.";
    }
    const lines = [...new Set(dataset.timing.map(item => item.line))].sort(lineOrder.compare);
    const bands = [...new Set(dataset.timing.map(item => item.band))].sort((a, b) => a - b);
    options(ui.line, lines.map(line => [line, line]));
    options(ui.band, bands.map(hour => [hour, slotLabel(hour)]));
    render();
  } catch {
    if (pending !== controller) return;
    ui.status.textContent = label + (dataset
      ? " · Aggiornamento non disponibile, ultimo riepilogo caricato"
      : " · Storico GPS non disponibile. Riprova.");
  } finally {
    clearTimeout(timeout);
    if (pending === controller && (waiting || !day || day === today)) {
      refreshTimer = setTimeout(() => load(), 300000);
    }
  }
}

refreshDays();
ui.live.onclick = () => load("");
ui.day.onchange = () => {
  if (ui.day.validity.valid && ui.day.value) load(ui.day.value);
  else ui.day.value = selectedDay || romeDay.format(new Date());
};
ui.line.onchange = ui.band.onchange = render;
load();
