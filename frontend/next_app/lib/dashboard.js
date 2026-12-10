/**
 * Turns the four planning agents' data into rows and KPI tiles.
 * Field names follow backend/app/agents/{forecasting,inventory,pricing,routing}/schemas.py.
 * Pure functions, tested with Node. Never invents a number: a tile or row
 * only exists when the API sent the field it needs.
 */

function list(value) {
  return Array.isArray(value) ? value : [];
}

function isNumber(value) {
  return value !== null && value !== "" && Number.isFinite(Number(value));
}

/** 1234.56 -> "1,235"; (42.345, 1) -> "42.3"; a dash when not a number. */
export function formatNumber(value, decimals = 0) {
  if (!isNumber(value)) return "—";
  return Number(value).toLocaleString("en-US", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

function plural(count, word) {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
}

/** The first `limit` rows, and how many stay hidden (for a "Show all" toggle). */
export function previewRows(rows, limit) {
  const all = list(rows);
  return { shown: all.slice(0, limit), hidden: Math.max(0, all.length - limit) };
}

/** Pricing preview: every violation first, then at most `okLimit` OK rows. */
export function pricingPreview(rows, okLimit) {
  const all = list(rows);
  const problems = all.filter((row) => row.tone !== "done");
  const ok = all.filter((row) => row.tone === "done");
  const shown = [...problems, ...ok.slice(0, okLimit)];
  return { shown, hidden: all.length - shown.length };
}

/** Forecast: units summed over the horizon, largest first (all products). */
export function forecastRows(data) {
  return list(data?.products)
    .map((item) => ({
      sku: item.sku,
      name: item.name,
      units: list(item.points).reduce((sum, point) => sum + (Number(point?.predicted_units) || 0), 0),
    }))
    .sort((a, b) => b.units - a.units);
}

/** Inventory: only products flagged low on stock, biggest reorder first. */
export function inventoryRows(data) {
  return list(data?.recommendations)
    .filter((item) => item.low_stock)
    .map((item) => ({
      sku: item.sku,
      name: item.name,
      available: item.available_units,
      reorder: item.reorder_quantity,
    }))
    .sort((a, b) => b.reorder - a.reorder);
}

/** "NEEDS_REVIEW" -> "Needs review"; a dash when missing. */
function sentenceCase(value) {
  const text = String(value || "").toLowerCase().replaceAll("_", " ").trim();
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : "—";
}

const PRICING_STATUS = {
  ok: ["OK", "done"],
  below_min_margin: ["Below minimum margin", "failed"],
  excessive_discount: ["Discount too high", "failed"],
};

/** Pricing: all reviews (the backend lists violations first; pricingPreview makes sure). */
export function pricingRows(data) {
  return list(data?.reviews)
    .map((item) => {
      const [statusLabel, tone] = PRICING_STATUS[item.status] || [sentenceCase(item.status), "busy"];
      return {
        sku: item.sku,
        name: item.name,
        current: item.current_price,
        minimum: item.min_allowed_price,
        recommended: item.recommended_price,
        statusLabel,
        tone,
      };
    });
}

/** Routing: one group per vehicle, stops in visiting order. */
export function routeGroups(data) {
  return list(data?.routes).map((route) => ({
    vehicle: route.plate_number,
    driver: route.driver_name,
    totalKm: route.total_distance_km,
    totalUnits: route.total_units,
    stops: list(route.stops)
      .slice()
      .sort((a, b) => a.sequence - b.sequence)
      .map((stop) => ({
        sequence: stop.sequence,
        name: stop.business_name,
        units: stop.demand_units,
        km: stop.distance_from_previous_km,
      })),
  }));
}

/** Compact KPI tiles; a tile appears only when its section has loaded data. */
export function kpiTiles(results) {
  const tiles = [];
  const f = results?.forecasting?.data;
  if (f && isNumber(f.total_predicted_units)) {
    tiles.push({
      key: "forecasting",
      label: "Forecast units",
      value: formatNumber(f.total_predicted_units),
      note: isNumber(f.horizon_days) ? `next ${f.horizon_days} days` : "",
    });
  }
  const inv = results?.inventory?.data;
  if (inv && isNumber(inv.low_stock_count)) {
    tiles.push({
      key: "inventory",
      label: "Low on stock",
      value: formatNumber(inv.low_stock_count),
      note: isNumber(inv.total_reorder_units) ? `${formatNumber(inv.total_reorder_units)} units to reorder` : "",
    });
  }
  const p = results?.pricing?.data;
  if (p && isNumber(p.violations_count)) {
    tiles.push({
      key: "pricing",
      label: "Pricing violations",
      value: formatNumber(p.violations_count),
      note: `of ${plural(list(p.reviews).length, "product")} checked`,
    });
  }
  const r = results?.routing?.data;
  if (r && isNumber(r.total_assigned_stops)) {
    const vehicles = list(r.routes).length;
    tiles.push({
      key: "routing",
      label: "Planned stops",
      value: formatNumber(r.total_assigned_stops),
      note: `${plural(vehicles, "vehicle")}, ${formatNumber(r.total_distance_km, 1)} km`,
    });
  }
  return tiles;
}
