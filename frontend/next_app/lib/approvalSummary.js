/**
 * Turns an approval request into short readable text for the chat card.
 * Payload shapes follow backend/app/orchestration/graph.py (_propose_*_actions):
 * { execution_id, conversation_id, actions: [ { type, ... } ] }.
 * Pure functions only, so they can be tested with Node.
 */

const LABELS = {
  route_dispatch: "Route dispatch",
  price_change: "Price change",
  reorder: "Reorder",
  mixed: "Mixed changes",
};

function plural(count, word) {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
}

function actionsOf(payload) {
  return Array.isArray(payload?.actions) ? payload.actions : [];
}

export function operationLabel(type) {
  if (!type) return "Change";
  if (LABELS[type]) return LABELS[type];
  const text = String(type).replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function routeLines(actions) {
  const vehicles = new Set();
  let stops = 0;
  let distance = 0;
  for (const action of actions) {
    for (const route of Array.isArray(action?.routes) ? action.routes : []) {
      if (route?.vehicle_id) vehicles.add(String(route.vehicle_id));
      for (const stop of Array.isArray(route?.stops) ? route.stops : []) {
        stops += 1;
        const km = Number(stop?.distance_km);
        if (Number.isFinite(km)) distance += km;
      }
    }
  }
  const km = Number(distance.toFixed(1));
  return [`${plural(stops, "stop")}, ${plural(vehicles.size, "vehicle")}, ${km} km in total`];
}

/** "A", "A and B", "A, B, C and 2 more". */
function skuList(actions) {
  const skus = actions.map((action) => action?.sku).filter(Boolean);
  if (skus.length <= 1) return skus.join("");
  if (skus.length <= 3) return `${skus.slice(0, -1).join(", ")} and ${skus[skus.length - 1]}`;
  return `${skus.slice(0, 3).join(", ")} and ${skus.length - 3} more`;
}

/** "Change BAK-002 price from 2.77 to 3.26", or "Set ... price to 3.26" without an old price. */
function priceSentence(action) {
  const newPrice = action?.new_price ?? "?";
  const oldPrice = action?.old_price ?? action?.current_price;
  if (!action?.sku) return `Set an unknown product's price to ${newPrice}`;
  if (oldPrice !== undefined && oldPrice !== null && oldPrice !== "") {
    return `Change ${action.sku} price from ${oldPrice} to ${newPrice}`;
  }
  return `Set ${action.sku} price to ${newPrice}`;
}

function priceSummary(actions) {
  if (!actions.length) return { headline: "No price changes listed", lines: ["No price changes listed"] };
  const lines = actions.map((action) => {
    const reason = String(action?.reason ?? "").trim();
    return reason ? `${priceSentence(action)}. Reason: ${reason}` : priceSentence(action);
  });
  const headline = actions.length === 1
    ? priceSentence(actions[0])
    : `Set new prices for ${plural(actions.length, "product")}: ${skuList(actions)}`;
  return { headline, lines };
}

function reorderSentence(action) {
  const quantity = Number(action?.quantity);
  const units = Number.isFinite(quantity) ? plural(quantity, "unit") : "more units";
  const cost = action?.estimated_cost;
  const line = `Reorder ${units} of ${action?.sku || "an unknown product"}`;
  return cost && Number(cost) > 0 ? `${line} (estimated cost ${cost})` : line;
}

function reorderSummary(actions) {
  if (!actions.length) return { headline: "No reorders listed", lines: ["No reorders listed"] };
  const lines = actions.map(reorderSentence);
  const headline = actions.length === 1
    ? lines[0].replace(/ \(estimated cost [^)]*\)$/, "")
    : `Reorder ${plural(actions.length, "product")}: ${skuList(actions)}`;
  return { headline, lines };
}

/**
 * Returns { label, headline, lines, details }. `headline` is one short line for
 * tables; `lines` are the full sentences (with reasons); `details` is the raw
 * payload to show in a collapsed section, or null when the lines say everything.
 */
export function summarizeApproval(approval) {
  const type = approval?.operation_type || "";
  const payload = approval?.payload ?? null;
  const actions = actionsOf(payload);
  const label = operationLabel(type);
  if (type === "route_dispatch") {
    const lines = routeLines(actions);
    return { label, headline: lines[0], lines, details: payload };
  }
  if (type === "price_change") {
    return { label, ...priceSummary(actions), details: null };
  }
  if (type === "reorder") {
    return { label, ...reorderSummary(actions), details: null };
  }
  const line = `${label}: ${plural(actions.length, "action")}`;
  return { label, headline: line, lines: [line], details: payload };
}

/** What the two buttons do, in one line under the review panel. */
export function decisionHint() {
  return "Approve: the change is applied once. Reject: nothing changes, and your reason is saved with the request.";
}

// Approval statuses (backend: pending, approved, rejected, expired) and the
// pill tone for each: amber waiting, green done, red failed, grey neutral.
const STATUS_LABELS = { pending: "Waiting", approved: "Approved", rejected: "Rejected", expired: "Expired" };
const STATUS_TONES = { pending: "waiting", approved: "done", rejected: "failed" };

export function approvalStatusLabel(status) {
  if (!status) return "—";
  const key = String(status).toLowerCase();
  if (STATUS_LABELS[key]) return STATUS_LABELS[key];
  const text = key.replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function approvalStatusTone(status) {
  return STATUS_TONES[String(status || "").toLowerCase()] || "busy";
}

/** "expires in 23 hours", "expires in 45 minutes", "expired", or "" if unknown. */
export function expiresIn(expiresAt, now = new Date()) {
  if (!expiresAt) return "";
  const end = new Date(expiresAt).getTime();
  if (Number.isNaN(end)) return "";
  const left = end - now.getTime();
  if (left <= 0) return "expired";
  const minutes = Math.floor(left / 60000);
  if (minutes < 1) return "expires in less than a minute";
  if (minutes < 60) return `expires in ${plural(minutes, "minute")}`;
  return `expires in ${plural(Math.floor(minutes / 60), "hour")}`;
}
