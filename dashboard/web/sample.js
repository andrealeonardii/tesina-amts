// Posizioni fittizie per l’anteprima. Le matricole DEMO non corrispondono a mezzi AMTS.
window.FLEET_SAMPLE = {
  synthetic: true,
  asOf: 1796896800,
  buses: [
    {
      id: "DEMO-01", line: "A", service: "urban",
      ts: 1796896780, position: [37.5092, 15.0855], state: "moving",
      stop: null, evidence: "Spostamento simulato",
      trail: [[37.5099, 15.0855], [37.5092, 15.0855]],
      vehicle: {model: "Modello dimostrativo", fuel: "Elettrico"},
    },
    {
      id: "DEMO-02", line: "B", service: "interurban",
      ts: 1796896770, position: [37.5163, 15.091], state: "stopped",
      stop: ["Fermata dimostrativa", 37.5163, 15.091], evidence: "Sosta simulata",
      trail: [[37.5162, 15.0909], [37.5163, 15.091]],
      vehicle: {model: "Modello dimostrativo", fuel: "Metano (CNG)"},
    },
    {
      id: "DEMO-03", line: "", service: "unknown",
      ts: 1796896620, position: [37.512, 15.099], state: "stale",
      stop: null, evidence: "Ultimo GPS simulato oltre la soglia",
      trail: [[37.512, 15.099]],
    },
  ],
};
