"use strict";

const states = {
  moving: ["In movimento", "#146340"],
  stopped: ["Sosta stimata", "#a14719"],
  unknown: ["Stato incerto", "#5a547a"],
  stale: ["Dato non recente", "#515b60"],
};
const services = {
  urban: "Urbano a Catania",
  interurban: "Intercomunale",
  local: "Locale in altro comune",
  unknown: "Da verificare",
};
const alertLabels = {
  deviation: "Possibile deviazione",
  depot: "Sosta nel piazzale Rimessa 8",
};
const ui = Object.fromEntries(["source", "state", "fuel", "line", "service", "alert",
  "search", "reset", "count", "buses", "map", "detail", "fit"]
  .map(id => [id, document.getElementById(id)]));
const filters = [ui.state, ui.fuel, ui.line, ui.service, ui.alert];
const lineOrder = new Intl.Collator("it", {numeric: true});
const clock = new Intl.DateTimeFormat("it-IT", {
  hour: "2-digit", minute: "2-digit", second: "2-digit", timeZone: "Europe/Rome",
});
let map, layer, dataset, selected, redrawReplay, framed = false;
let displayed = [];
let routeData, routeRequest = 0, routeStatus = "";
const params = new URLSearchParams(location.search);
const replay = params.has("replay") && location.protocol !== "file:";
let historical = replay || location.protocol === "file:" || new URLSearchParams(location.search).has("sample");
if (window.L) {
  map = L.map(ui.map).setView([37.512, 15.084], 13);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
  }).addTo(map);
  layer = L.layerGroup().addTo(map);
} else {
  ui.map.textContent = "La mappa non è disponibile. Controlla la connessione.";
}

function node(tag, label, cls) {
  const element = document.createElement(tag);
  element.textContent = label;
  if (cls) element.className = cls;
  return element;
}

function status(bus) {
  return !historical && Date.now() / 1000 - bus.ts > 120 ? "stale" : bus.state;
}

function alertsFor(bus) {
  return status(bus) === "stale" ? [] : bus.alerts ?? [];
}

function visibleBuses() {
  const search = ui.search.value.trim().toLocaleLowerCase("it");
  return dataset.buses.filter(bus =>
    (ui.state.value === "all" || status(bus) === ui.state.value) &&
    (ui.fuel.value === "all" || (bus.vehicle?.fuel || "unknown") === ui.fuel.value) &&
    (ui.line.value === "all" || (bus.line || "unknown") === ui.line.value) &&
    (ui.service.value === "all" || (bus.service || "unknown") === ui.service.value) &&
    (ui.alert.value === "all" || alertsFor(bus).some(alert => ui.alert.value === "active" || alert.kind === ui.alert.value)) &&
    (!search || [bus.id, bus.vehicle?.model, bus.vehicle?.brand].some(
      value => value?.toLocaleLowerCase("it").includes(search))));
}

function fitMap() {
  if (map && displayed.length) {
    map.fitBounds(displayed.map(bus => bus.position), {padding: [45, 50], maxZoom: 15});
  }
}

function choose(id) {
  selected = id;
  routeData = undefined;
  routeStatus = "";
  if (redrawReplay) redrawReplay();
  else render();
  const bus = displayed.find(b => b.id === id);
  if (map && bus) map.setView(bus.position, Math.max(map.getZoom(), 15));
  if (!historical) updateJourney(true);
}

function reportLink(bus, detail = false) {
  const link = node("a", "i", "report-icon");
  link.href = "/collaudo?bus=" + encodeURIComponent(bus.id);
  link.title = `Apri il collaudo del bus ${bus.id}`;
  link.setAttribute("aria-label", link.title);
  link.dataset.focus = `${detail ? "detail-report" : "report"}-${bus.id}`;
  return link;
}

function drawJourney(bus) {
  const data = routeData;
  if (!data) {
    if (map && bus.trail.length > 1) L.polyline(bus.trail, {color: "#146340", weight: 4}).addTo(layer);
    ui.detail.append(node("p", replay ? "Traccia GPS della corsa fino all’orario selezionato" : historical ? "Traccia GPS del campione" : routeStatus));
    return;
  }
  if (data.count) {
    const interval = `${clock.format(data.from * 1000)} – ${clock.format(data.to * 1000)}`;
    ui.detail.append(node("p", `${data.trip ? "GPS della corsa" : "GPS recente · corsa non identificata"} · ${interval} · ${data.count} punti`));
  } else {
    ui.detail.append(node("p", "Nessuna traccia GPS per questo autobus."));
  }
  if (data.planned.length > 1) {
    ui.detail.append(node("p", "Tratteggio · percorso previsto dal GTFS"));
    if (map) L.polyline(data.planned, {color: "#5146a1", weight: 4, dashArray: "7 8"}).addTo(layer);
  }
  if (map) {
    for (const segment of data.segments) {
      if (segment.length > 1) L.polyline(segment, {color: "#146340", weight: 5}).addTo(layer);
      else if (segment.length) L.circleMarker(segment[0], {radius: 3, color: "#146340"}).addTo(layer);
    }
  }
  const coordinates = [...data.planned, ...data.segments.flat()];
  if (map && coordinates.length > 1) {
    const fit = node("button", "Inquadra percorso", "route-fit");
    fit.type = "button";
    fit.onclick = () => map.fitBounds(coordinates, {padding: [45, 50], maxZoom: 16});
    ui.detail.append(fit);
  }
}

async function updateJourney(fit) {
  const id = selected;
  const serial = ++routeRequest;
  if (!displayed.some(b => b.id === id)) return;
  if (!routeData) {
    routeStatus = "Caricamento percorso…";
    render();
  }
  try {
    const response = await fetch(`/api/fleet/${encodeURIComponent(id)}/journey`,
      {cache: "no-store", signal: AbortSignal.timeout(15000)});
    if (!response.ok) throw new Error("Percorso non disponibile");
    const data = await response.json();
    if (serial !== routeRequest) return;
    routeData = data;
    render();
    const coordinates = [...data.planned, ...data.segments.flat()];
    if (fit && map && coordinates.length > 1) map.fitBounds(coordinates, {padding: [45, 50], maxZoom: 16});
  } catch {
    if (serial !== routeRequest) return;
    routeStatus = "Percorso completo non disponibile · traccia recente";
    render();
  }
}

function render() {
  if (!dataset) return;
  displayed = visibleBuses();
  const focus = document.activeElement?.dataset.focus;
  ui.count.textContent = displayed.length === dataset.buses.length
    ? String(displayed.length)
    : `${displayed.length} di ${dataset.buses.length}`;
  ui.reset.disabled = !ui.search.value && filters.every(filter => filter.value === "all");
  ui.fit.disabled = !map || !displayed.length;
  ui.buses.replaceChildren();
  layer?.clearLayers();
  if (!displayed.length) {
    const message = dataset.buses.length ? "Nessun autobus corrisponde ai filtri." : "Nessun autobus con posizione disponibile.";
    ui.buses.append(node("li", message, "empty"));
  }
  for (const bus of displayed) {
    const [label, color] = states[status(bus)];
    const alertText = alertsFor(bus).map(alert => alertLabels[alert.kind]).join(" · ");
    const button = node("button", "", "bus-select");
    button.type = "button";
    button.dataset.focus = `bus-${bus.id}`;
    button.setAttribute("aria-pressed", String(selected === bus.id));
    const dot = node("span", "", "dot");
    dot.setAttribute("aria-hidden", "true");
    dot.style.setProperty("--state", color);
    const copy = node("span", "");
    copy.append(node("strong", bus.line ? `Linea ${bus.line} · Bus ${bus.id}` : `Bus ${bus.id}`),
      node("small", label + (bus.stop && status(bus) === "stopped" ? ` · ${bus.stop[0]}` : "")));
    const tags = [bus.vehicle?.fuel, bus.service !== "unknown" && services[bus.service]].filter(Boolean);
    if (tags.length) copy.append(node("small", tags.join(" · "), "vehicle-fuel"));
    if (alertText) copy.append(node("small", alertText, "bus-alert"));
    button.append(dot, copy);
    button.onclick = () => choose(bus.id);
    const li = node("li", "", "bus-row");
    li.classList.toggle("selected", selected === bus.id);
    li.append(button);
    if (!historical) li.append(reportLink(bus));
    ui.buses.append(li);
    if (map) {
      const active = selected === bus.id;
      const icon = node("span", bus.line || bus.id);
      if (alertText) {
        const badge = node("span", "!", "alert-badge marker-alert");
        badge.setAttribute("aria-hidden", "true");
        icon.append(badge);
      }
      const marker = L.marker(bus.position, {
        title: `Bus ${bus.id}${bus.line ? ` · Linea ${bus.line}` : ""} · ${label}${alertText ? ` · ${alertText}` : ""}`,
        zIndexOffset: active ? 1000 : alertText ? 500 : 0,
        icon: L.divIcon({
          className: `bus-marker ${status(bus)}${active ? " selected" : ""}`,
          html: icon, iconSize: [42, 24], iconAnchor: [21, 12],
        }),
      }).on("click", () => choose(bus.id)).addTo(layer);
      marker.getElement().setAttribute("aria-label", marker.options.title);
    }
  }
  const bus = displayed.find(b => b.id === selected);
  ui.detail.hidden = !bus;
  if (bus) {
    const state = status(bus);
    const heading = node("div", "", "detail-heading");
    heading.append(node("h2", `Bus ${bus.id}`));
    if (!historical) heading.append(reportLink(bus, true));
    const close = node("button", "×", "detail-close");
    close.type = "button";
    close.setAttribute("aria-label", "Chiudi dettagli");
    close.onclick = () => {
      selected = routeData = undefined;
      routeRequest++;
      render();
      Array.from(ui.buses.querySelectorAll(".bus-select"))
        .find(button => button.dataset.focus === `bus-${bus.id}`)?.focus({preventScroll: true});
    };
    heading.append(close);
    const line = bus.line ? `Linea ${bus.line} · ${services[bus.service] ?? services.unknown}` : "Linea da verificare";
    ui.detail.replaceChildren(heading, node("p", line, "detail-line"),
      node("p", `${states[state][0]} · Ultimo GPS ${clock.format(bus.ts * 1000)}`));
    if (bus.stop && state === "stopped") ui.detail.append(node("p", bus.stop[0]));
    ui.detail.append(node("p", state === "stale" ? "Ultimo fix oltre la soglia di freschezza" : bus.evidence));
    addVehicleDetails(bus.vehicle);
    drawJourney(bus);
    for (const alert of alertsFor(bus)) {
      const notice = node("div", "", "alert-notice");
      notice.append(node("strong", alertLabels[alert.kind]),
        node("p", `Dalle ${clock.format(alert.since * 1000)} · ${Math.floor(alert.seconds / 60)} min osservati`),
        node("p", alert.kind === "deviation"
          ? "Posizioni oltre 120 m dal percorso GTFS della corsa."
          : "Posizioni stabili nel piazzale. Attività del mezzo da verificare."));
      ui.detail.append(notice);
      if (map && alert.kind === "deviation") {
        L.polyline(alert.points, {color: "#aa5400", weight: 6, opacity: 0.9}).addTo(layer);
      }
    }
    if (map && bus.stop && state === "stopped") {
      L.circleMarker(bus.stop.slice(1), {radius: 6, color: "#26242a", fillOpacity: 0.8}).addTo(layer);
    }
  }
  if (focus) {
    const focused = Array.from(document.querySelectorAll("[data-focus]"))
      .find(element => element.dataset.focus === focus);
    focused?.focus({preventScroll: true});
  }
  if (!framed && displayed.length) { fitMap(); framed = true; }
}

function addVehicleDetails(vehicle) {
  const info = node("div", "", "vehicle-details");
  const level = {confirmed:"Confermato",secondary:"Fonti secondarie",unverified:"Da verificare"};
  const model = vehicle?.model || vehicle?.brand || "Modello da verificare";
  info.append(node("p", model + " · " + (vehicle?.fuel || "alimentazione da verificare")));
  info.append(node("strong", "Attendibilità alimentazione · " + (level[vehicle?.confidence] || "Da verificare")));
  if (vehicle?.euro) info.append(node("p",[
    vehicle.euro==="EEV"?"EEV":"Euro "+vehicle.euro, vehicle.euroBasis,
    vehicle.euroConfidence && "Attendibilità classe "+vehicle.euroConfidence,
    vehicle.seriesYear && "Serie / consegna "+vehicle.seriesYear, vehicle.engine
  ].filter(Boolean).join(" · ")));
  if (vehicle?.hypothesis) info.append(node("p", "Ipotesi · " + vehicle.hypothesis));
  if (vehicle?.note) info.append(node("p",vehicle.note));
  else if (vehicle?.conflict) info.append(node("p","Matricola associata a due modelli nel capitolato."));
  if (vehicle?.sources?.length) {
    const links = node("ul", "", "vehicle-sources");
    for (const [label, url] of vehicle.sources) {
      const source = node("a", label);
      source.href = url;
      source.target = "_blank";
      source.rel = "noopener noreferrer";
      const item = node("li", "");
      item.append(source);
      links.append(item);
    }
    info.append(links);
  }
  ui.detail.append(info);
}

function accept(data) {
  dataset = data;
  const line = ui.line.value;
  const lines = [...new Set(data.buses.map(bus => bus.line).filter(Boolean))].sort(lineOrder.compare);
  if (line !== "all" && line !== "unknown" && !lines.includes(line)) {
    lines.push(line);
    lines.sort(lineOrder.compare);
  }
  const lineOption = (label, value) => {
    const option = node("option", label);
    option.value = value;
    return option;
  };
  ui.line.replaceChildren(lineOption("Tutte", "all"), ...lines.map(value => lineOption(value, value)),
    lineOption("Da verificare", "unknown"));
  ui.line.value = line;
  const date = data.asOf * 1000;
  ui.source.textContent = historical
    ? `${data.synthetic ? "Dati simulati" : "Replay storico"} · ${new Intl.DateTimeFormat("it-IT", {timeZone:"Europe/Rome"}).format(date)} · ${clock.format(date)}`
    : `${data.synthetic ? "Dati simulati" : "Dati Azure"} · lettura ${clock.format(date)}`;
  render();
}

async function refresh() {
  try {
    const res = await fetch("/api/fleet", {cache: "no-store", signal: AbortSignal.timeout(45000)});
    if (!res.ok) throw new Error("Flotta non disponibile");
    accept(await res.json());
    if (selected) updateJourney(false);
  } catch {
    ui.source.textContent = dataset ? "Lettura Azure interrotta · ultime posizioni ricevute" : "Lettura Azure non disponibile";
    render();
  }
  setTimeout(refresh, 30000);
}
function applyFilters() {
  if (dataset && selected && !visibleBuses().some(bus => bus.id === selected)) {
    selected = routeData = undefined;
    routeRequest++;
  }
  framed = false;
  render();
}

for (const filter of filters) filter.onchange = applyFilters;
ui.search.oninput = applyFilters;
ui.reset.onclick = () => {
  ui.search.value = "";
  for (const filter of filters) filter.value = "all";
  applyFilters();
  ui.search.focus();
};
ui.fit.onclick = fitMap;
if (replay) startReplay();
else if (historical && window.FLEET_SAMPLE) accept(window.FLEET_SAMPLE);
else if (historical) ui.source.textContent = "Campione registrato non disponibile";
else refresh();

async function startReplay() {
  const panel = document.getElementById("replay");
  const mode = document.getElementById("mode");
  mode.href = "/";
  mode.textContent = "Torna alla diretta";
  panel.hidden = false;
  ui.alert.hidden = document.querySelector('label[for="alert"]').hidden = true;
  const [days, hour, play, restart, speed, timeline, interval] =
    ["days", "hour", "play", "restart", "speed", "timeline", "interval"].map(id => document.getElementById(id));
  let archive, day, cursor, timer, lastTick, serial = 0, origin, instants;
  const timeLabel = ts => clock.format(ts * 1000);
  const localSeconds = value => {
    const [h,m,s=0] = value.split(":").map(Number);
    return h * 3600 + m * 60 + s;
  };
  function pause() {
    clearInterval(timer);
    timer = null;
    play.textContent = "Riproduci";
  }
  // Primo rilevamento successivo all'istante selezionato.
  function upper(points, ts) {
    let a = 0, b = points.length;
    while (a < b) {
      const m = (a + b) >>> 1;
      if (points[m][0] <= ts) a = m + 1;
      else b = m;
    }
    return a;
  }
  function draw(ts) {
    cursor = Math.max(day.start, Math.min(day.end, ts));
    const now = Math.floor(cursor);
    timeline.value = now;
    if (document.activeElement !== hour) hour.value = timeLabel(now);
    const buses = [];
    for (const [id, points] of Object.entries(archive.tracks)) {
      const i = upper(points, now) - 1;
      if (i < 0 || now - points[i][0] > 120) continue;
      const [stamp, lat, lon, trip, route, state, stop, note] = points[i];
      const [line, service] = archive.routes[route];
      const trail = [];
      if (selected === id) {
        for (let j=i; j>=0 && points[j][3] === trip && points[j][4] === route; j--) {
          if (j < i && points[j+1][0] - points[j][0] > 90) break;
          trail.push(points[j].slice(1,3));
        }
        trail.reverse();
      }
      buses.push({id, ts:stamp, position:[lat,lon], line, service, state, stop, trail,
        vehicle:archive.vehicles[id], evidence:note || (stop
          ? "Posizioni GPS stabili vicino alla fermata" : "Movimento o sosta non determinabili")});
    }
    accept({asOf: now, buses});
    interval.textContent = timeLabel(day.start) + " – " + timeLabel(day.end);
    if (!buses.length) {
      const next = instants[upper(instants, now)];
      interval.textContent = next ? "Prossimo GPS alle " + timeLabel(next[0]) : "Nessun punto GPS";
      if (timer && next) cursor = next[0];
    }
    if (cursor >= day.end && now >= day.end) pause();
  }
  redrawReplay = () => draw(cursor);
  function run() {
    pause();
    if (cursor >= day.end) draw(day.start);
    lastTick = performance.now();
    play.textContent = "Pausa";
    timer = setInterval(() => {
      const tick = performance.now();
      draw(cursor + Math.min(1, (tick - lastTick)/1000) * Number(speed.value));
      lastTick = tick;
    }, 500);
  }
  play.onclick = () => timer ? pause() : run();
  restart.onclick = () => { pause(); draw(origin); };
  timeline.oninput = () => { pause(); draw(Number(timeline.value)); };
  function fromHour(value) {
    const target = day.start + localSeconds(value) - localSeconds(timeLabel(day.start));
    // Compensa un eventuale cambio di ora legale avvenuto durante la giornata.
    return target + localSeconds(value) - localSeconds(timeLabel(target));
  }
  hour.onfocus = pause;
  hour.onblur = () => { if (day && cursor) hour.value = timeLabel(cursor); };
  hour.onchange = () => {
    if (!hour.value) return;
    pause();
    draw(fromHour(hour.value));
    hour.value = timeLabel(cursor);
    origin = cursor;
  };
  async function get(url) {
    const res = await fetch(url, {signal: AbortSignal.timeout(45000)});
    if (!res.ok) throw new Error();
    return res.json();
  }
  async function loadDay(list, initial) {
    const current = ++serial;
    pause();
    day = list.find(item => item.day === days.value);
    for (const el of [timeline,hour,play,restart]) el.disabled = true;
    selected = dataset = routeData = undefined;
    framed = false;
    displayed = [];
    ui.buses.replaceChildren();
    ui.count.textContent = "";
    ui.detail.hidden = true;
    layer?.clearLayers();
    ui.source.textContent = "Caricamento GPS storici…";
    interval.textContent = "";
    try {
      const data = await get("/api/replay/" + day.day);
      if (current !== serial) return;
      archive = data;
      instants = [...new Set(Object.values(data.tracks).flatMap(points => points.map(p => p[0])))]
        .sort((a,b) => a-b).map(t => [t]);
      timeline.min = day.start;
      timeline.max = day.end;
      const requested = initial && params.get("time");
      const target = fromHour(/^([01]\d|2[0-3]):[0-5]\d(:[0-5]\d)?$/.test(requested) ? requested : "12:30");
      origin = target >= day.start && target < day.end ? target : instants[Math.floor(instants.length * 0.75)][0];
      if (!requested) origin = instants[Math.max(0,upper(instants,origin)-1)][0];
      const busId = initial && params.get("bus");
      if (busId && Object.hasOwn(archive.tracks, busId)) ui.search.value = busId;
      draw(origin);
      if (busId && displayed.some(bus => bus.id === busId)) choose(busId);
      for (const el of [timeline,hour,play,restart]) el.disabled = false;
      map?.invalidateSize();
    } catch {
      if (current === serial) ui.source.textContent = "Replay non disponibile · cambia data o ricarica la pagina";
    }
  }
  try {
    const list = await get("/api/replay");
    if (!list.length) throw new Error();
    for (const item of list) days.add(new Option(item.day.split("-").reverse().join("/"),item.day));
    if (list.some(item => item.day === params.get("replay"))) days.value = params.get("replay");
    days.disabled = false;
    days.onchange = () => loadDay(list,false);
    await loadDay(list,true);
  } catch {
    ui.source.textContent = "Archivio GPS non disponibile";
  }
}
