const ranges = {
  600: "10 minutes",
  1800: "30 minutes",
  3600: "1 hour"
};

let selectedRangeSeconds = 3600;
let latestHistory = [];

document.querySelectorAll("[data-range]").forEach((button) => {
  button.addEventListener("click", () => {
    selectedRangeSeconds = Number(button.dataset.range);
    document.querySelectorAll("[data-range]").forEach((item) => {
      item.setAttribute("aria-pressed", String(item === button));
    });
    updateCharts(latestHistory);
  });
});

async function refresh() {
  const [weatherResponse, sailingResponse, statusResponse, historyResponse] = await Promise.all([
    fetch("/api/weather"),
    fetch("/api/sailing"),
    fetch("/api/status"),
    fetch("/api/history")
  ]);

  const weather = await weatherResponse.json();
  const sailing = await sailingResponse.json();
  const status = await statusResponse.json();
  latestHistory = await historyResponse.json();

  document.body.dataset.level = sailing.level ?? "unknown";
  document.getElementById("sailing-status").textContent = sailing.status ?? "Waiting for data";
  document.getElementById("sailing-reasons").textContent = (sailing.reasons ?? []).join(" ");
  document.getElementById("wind").textContent = format(weather.wind_mph, " mph");
  document.getElementById("direction").textContent = weather.wind_dir_raw ?? "--";
  document.getElementById("direction-label").textContent = weather.wind_direction ?? "--";
  document.getElementById("temp").textContent = format(weather.temp_f, " F");
  document.getElementById("humidity").textContent = format(weather.humidity, "%");
  document.getElementById("rain").textContent = format(weather.rain_in, " in");
  document.getElementById("rain-rate").textContent = format(weather.rain_rate_in_hr, " in/hr");
  document.getElementById("source").textContent = "Source: " + (status.source ?? "--");
  document.getElementById("updated").textContent = "Updated: " + formatAge(status.age_seconds);
  document.getElementById("missing").textContent = formatMissing(status.missing);
  updateCharts(latestHistory);
}

async function refreshPlanning() {
  try {
    const planningResponse = await fetch("/api/planning");
    const planning = await planningResponse.json();
    updatePlanning(planning);
  } catch (error) {
    document.getElementById("planning-error").textContent =
      "Planning data is unavailable right now. Uploaded station readings are still separate.";
  }
}

function updateCharts(history) {
  const now = Date.now() / 1000;
  const visibleHistory = history.filter((reading) => {
    return reading.updated_at && now - reading.updated_at <= selectedRangeSeconds;
  });
  const chartHistory = visibleHistory.length > 0 ? visibleHistory : history;

  document.getElementById("history-caption").textContent =
    "Showing " + ranges[selectedRangeSeconds] + " of uploaded readings.";

  drawChart("temp-chart", chartHistory, "temp_f", "#b3261e");
  drawChart("wind-chart", chartHistory, "wind_mph", "#0f5f7a");
  drawChart("rain-chart", chartHistory, "rain_in", "#11704c");
}

function drawChart(canvasId, readings, field, color) {
  const canvas = document.getElementById(canvasId);
  const ctx = canvas.getContext("2d");
  const width = canvas.width;
  const height = canvas.height;
  const pad = 30;

  ctx.clearRect(0, 0, width, height);
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, width, height);

  const points = readings
    .map((reading) => reading[field])
    .filter((value) => value !== null && value !== undefined && Number.isFinite(value));

  ctx.strokeStyle = "#dce5e8";
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(pad, pad);
  ctx.lineTo(pad, height - pad);
  ctx.lineTo(width - pad, height - pad);
  ctx.stroke();

  if (points.length < 2) {
    ctx.fillStyle = "#5a7078";
    ctx.font = "14px system-ui, sans-serif";
    ctx.fillText("Waiting for uploaded history...", pad + 10, height / 2);
    return;
  }

  const min = Math.min(...points);
  const max = Math.max(...points);
  const range = max - min || 1;

  ctx.fillStyle = "#5a7078";
  ctx.font = "12px system-ui, sans-serif";
  ctx.fillText(max.toFixed(1), 4, pad + 4);
  ctx.fillText(min.toFixed(1), 4, height - pad + 4);

  ctx.strokeStyle = color;
  ctx.lineWidth = 2.5;
  ctx.beginPath();

  points.forEach((value, index) => {
    const x = pad + (index / (points.length - 1)) * (width - pad * 2);
    const y = height - pad - ((value - min) / range) * (height - pad * 2);

    if (index === 0) {
      ctx.moveTo(x, y);
    } else {
      ctx.lineTo(x, y);
    }
  });

  ctx.stroke();
}

function updatePlanning(planning) {
  document.getElementById("planning-note").textContent =
    planning.note ?? "This section is separate from uploaded Arduino sensor readings.";
  document.getElementById("planning-location").textContent = planning.location ?? "--";
  document.getElementById("tide-location").textContent = planning.tide_location ?? "--";

  document.getElementById("forecast-high").textContent = formatWhole(
    planning.forecast?.daily_high_f,
    " F"
  );
  document.getElementById("forecast-rain").textContent = formatWhole(
    planning.forecast?.rain_chance_percent,
    "%"
  );
  document.getElementById("forecast-source").textContent =
    planning.forecast?.source ?? "--";

  document.getElementById("sunrise").textContent = planning.sun?.sunrise ?? "--";
  document.getElementById("sunset").textContent = planning.sun?.sunset ?? "--";
  document.getElementById("civil-twilight").textContent =
    planning.sun?.civil_twilight_end ?? "--";
  document.getElementById("planning-updated").textContent =
    "Planning data updated: " + formatTimestamp(planning.updated_at);
  document.getElementById("planning-error").textContent = planning.error ? planning.error : "";

  const tideList = document.getElementById("tide-list");
  const tides = planning.tides ?? [];

  if (tides.length === 0) {
    tideList.innerHTML = "<li><span>Status</span><strong>No tide data yet</strong></li>";
    return;
  }

  tideList.innerHTML = tides.map((tide) => {
    const height = tide.height_ft === null || tide.height_ft === undefined
      ? "-- ft"
      : Number(tide.height_ft).toFixed(2) + " ft";
    return "<li><span>" + tide.time + "</span><strong>" + tide.type + " " + height + "</strong></li>";
  }).join("");
}

function format(value, suffix) {
  return value === null || value === undefined ? "--" + suffix : value.toFixed(2) + suffix;
}

function formatWhole(value, suffix) {
  return value === null || value === undefined ? "--" + suffix : Number(value).toFixed(0) + suffix;
}

function formatAge(value) {
  if (value === null || value === undefined) {
    return "--";
  }
  if (value > 90) {
    return Math.round(value / 60) + " minutes ago";
  }
  return value.toFixed(1) + " seconds ago";
}

function formatMissing(missing) {
  if (!missing || missing.length === 0) {
    return "All planned uploaded fields are present.";
  }
  return "Waiting on: " + missing.join(", ") + ".";
}

function formatTimestamp(value) {
  if (!value) {
    return "--";
  }

  return new Date(value * 1000).toLocaleTimeString([], {
    hour: "numeric",
    minute: "2-digit"
  });
}

refresh();
refreshPlanning();
setInterval(refresh, 5000);
setInterval(refreshPlanning, 10 * 60 * 1000);
