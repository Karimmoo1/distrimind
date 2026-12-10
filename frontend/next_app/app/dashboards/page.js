"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import MoreToggle from "@/components/MoreToggle";
import { api, ApiError, isSessionExpired } from "@/lib/api";
import {
  forecastRows,
  formatNumber,
  inventoryRows,
  kpiTiles,
  previewRows,
  pricingPreview,
  pricingRows,
  routeGroups,
} from "@/lib/dashboard";
import { formatDate } from "@/lib/format";
import { canOpen } from "@/lib/roles";
import { expireSession, readToken, readUser } from "@/lib/session";

// slug, title, what the section shows, the question sent to the agent.
const SECTIONS = [
  ["forecasting", "Demand forecast", "Expected units per product over the forecast period.", "What demand should we expect over the next 30 days?"],
  ["inventory", "Stock alerts", "Products below their reorder point, with the proposed reorder.", "Which products need replenishment?"],
  ["pricing", "Pricing check", "Prices checked against the minimum margin and the maximum discount.", "Review prices for margin and discount risks."],
  ["routing", "Delivery routes", "Today's stops per vehicle, in visiting order.", "Optimize today's delivery routes."],
];

function RefreshIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
      <path d="M13.5 8a5.5 5.5 0 1 1-1.6-3.9" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
      <path d="M13.6 2.2v3.3h-3.3" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function Skeleton() {
  return (
    <div className="skeleton" aria-hidden="true">
      <span /><span /><span />
    </div>
  );
}

// Long tables show this many rows until "Show all" is pressed.
const PREVIEW = 8;
// Pricing check: every violation, plus at most this many OK rows.
const PRICING_OK_PREVIEW = 5;

/** A bar relative to the largest value in the table (bronze accent). */
function Bar({ value, max }) {
  const width = max > 0 ? Math.max(2, (Number(value) / max) * 100) : 0;
  return <div className="bar"><span style={{ width: `${width}%` }} /></div>;
}

function ForecastTable({ data }) {
  const [expanded, setExpanded] = useState(false);
  const rows = forecastRows(data);
  if (rows.length === 0) return <p className="notice">No products to forecast.</p>;
  const max = Math.max(...rows.map((r) => r.units));
  const preview = previewRows(rows, PREVIEW);
  return (
    <div className="table-wrap">
      <table>
        <thead><tr><th>Product</th><th className="num">Units</th><th className="bar-col"><span className="sr-only">Share</span></th></tr></thead>
        <tbody>
          {(expanded ? rows : preview.shown).map((row) => (
            <tr key={row.sku}>
              <td>{row.name} <span className="cell-code">{row.sku}</span></td>
              <td className="num">{formatNumber(row.units)}</td>
              <td className="bar-col"><Bar value={row.units} max={max} /></td>
            </tr>
          ))}
        </tbody>
      </table>
      <MoreToggle hidden={preview.hidden} total={rows.length} expanded={expanded} onToggle={() => setExpanded(!expanded)} />
    </div>
  );
}

function InventoryTable({ data }) {
  const [expanded, setExpanded] = useState(false);
  const rows = inventoryRows(data);
  if (rows.length === 0) return <p className="notice">No low-stock products.</p>;
  const max = Math.max(...rows.map((r) => Number(r.reorder) || 0));
  const preview = previewRows(rows, PREVIEW);
  return (
    <div className="table-wrap">
      <table>
        <thead><tr><th>Product</th><th className="num">In stock</th><th className="num">Reorder</th><th className="bar-col"><span className="sr-only">Share</span></th></tr></thead>
        <tbody>
          {(expanded ? rows : preview.shown).map((row) => (
            <tr key={row.sku}>
              <td>{row.name} <span className="cell-code">{row.sku}</span></td>
              <td className="num">{formatNumber(row.available)}</td>
              <td className="num">{formatNumber(row.reorder)}</td>
              <td className="bar-col"><Bar value={row.reorder} max={max} /></td>
            </tr>
          ))}
        </tbody>
      </table>
      <MoreToggle hidden={preview.hidden} total={rows.length} expanded={expanded} onToggle={() => setExpanded(!expanded)} />
    </div>
  );
}

function PricingTable({ data }) {
  const [expanded, setExpanded] = useState(false);
  const rows = pricingRows(data);
  if (rows.length === 0) return <p className="notice">No products to check.</p>;
  const preview = pricingPreview(rows, PRICING_OK_PREVIEW);
  // Open: still violations first, then every OK row.
  const all = pricingPreview(rows, rows.length).shown;
  return (
    <div className="table-wrap">
      <table>
        <thead><tr><th>Product</th><th className="num">Current</th><th className="num">Minimum</th><th className="num">Recommended</th><th>Status</th></tr></thead>
        <tbody>
          {(expanded ? all : preview.shown).map((row) => (
            <tr key={row.sku}>
              <td>{row.name} <span className="cell-code">{row.sku}</span></td>
              <td className="num">{formatNumber(row.current, 2)}</td>
              <td className="num">{formatNumber(row.minimum, 2)}</td>
              <td className="num">{formatNumber(row.recommended, 2)}</td>
              <td><span className={`status ${row.tone}`}>{row.statusLabel}</span></td>
            </tr>
          ))}
        </tbody>
      </table>
      <MoreToggle hidden={preview.hidden} total={rows.length} expanded={expanded} onToggle={() => setExpanded(!expanded)} />
    </div>
  );
}

/** One vehicle's stops; long lists open with "Show all". */
function RouteStops({ stops }) {
  const [expanded, setExpanded] = useState(false);
  const preview = previewRows(stops, PREVIEW);
  return (
    <div className="table-wrap">
      <table>
        <thead><tr><th className="num">#</th><th>Customer</th><th className="num">Units</th><th className="num">Distance (km)</th></tr></thead>
        <tbody>
          {(expanded ? stops : preview.shown).map((stop) => (
            <tr key={stop.sequence}>
              <td className="num">{stop.sequence}</td>
              <td>{stop.name}</td>
              <td className="num">{formatNumber(stop.units)}</td>
              <td className="num">{formatNumber(stop.km, 1)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <MoreToggle hidden={preview.hidden} total={stops.length} expanded={expanded} onToggle={() => setExpanded(!expanded)} />
    </div>
  );
}

function RoutesView({ data }) {
  const routes = routeGroups(data);
  const unassigned = Array.isArray(data?.unassigned_stops) ? data.unassigned_stops.length : 0;
  if (routes.length === 0) {
    return <p className="notice">No deliveries planned{data?.planned_date ? ` for ${formatDate(data.planned_date)}` : ""}.</p>;
  }
  return (
    <>
      {unassigned > 0 && (
        <p className="warning">{unassigned} {unassigned === 1 ? "delivery" : "deliveries"} could not be placed on a vehicle.</p>
      )}
      {routes.map((route) => (
        <div key={route.vehicle} className="route">
          <h3>
            {route.vehicle}
            <span className="muted"> {route.driver} · {route.stops.length} stops · {formatNumber(route.totalKm, 1)} km</span>
          </h3>
          <RouteStops stops={route.stops} />
        </div>
      ))}
    </>
  );
}

const VIEWS = { forecasting: ForecastTable, inventory: InventoryTable, pricing: PricingTable, routing: RoutesView };

export default function DashboardsPage() {
  const router = useRouter();
  const [token, setToken] = useState(null);
  const [results, setResults] = useState({});
  const [errors, setErrors] = useState({});
  const [busy, setBusy] = useState({});
  const started = useRef(false);

  useEffect(() => {
    const current = readToken();
    const user = readUser();
    if (!current) {
      router.replace("/login");
      return;
    }
    if (!canOpen(user, "/dashboards")) {
      router.replace("/chat");
      return;
    }
    setToken(current);
  }, [router]);

  /** Same call as before: ask one agent its section question. */
  const run = useCallback(async (slug, question) => {
    if (!token) return;
    setBusy((current) => ({ ...current, [slug]: true }));
    setErrors((current) => ({ ...current, [slug]: "" }));
    try {
      const result = await api.askAgent(token, slug, question, {});
      setResults((current) => ({ ...current, [slug]: result }));
    } catch (err) {
      if (isSessionExpired(err)) {
        expireSession(router);
        return;
      }
      setErrors((current) => ({
        ...current,
        [slug]: err instanceof ApiError ? err.message : "This section could not be loaded. Try Refresh.",
      }));
    } finally {
      setBusy((current) => ({ ...current, [slug]: false }));
    }
  }, [token, router]);

  /** One section after another, so the backend is not asked four things at once. */
  const runAll = useCallback(async () => {
    for (const [slug, , , question] of SECTIONS) {
      await run(slug, question);
    }
  }, [run]);

  // Load everything once when the page opens.
  useEffect(() => {
    if (token && !started.current) {
      started.current = true;
      runAll();
    }
  }, [token, runAll]);

  const anyBusy = Object.values(busy).some(Boolean);
  const tiles = kpiTiles(results);

  return (
    <main className="shell">
      <div className="page-head">
        <div>
          <h1>Dashboards</h1>
          <p className="muted">Demand, stock, prices and delivery routes, loaded when you open the page.</p>
        </div>
        <button type="button" className="small" disabled={anyBusy || !token} onClick={runAll}>
          <RefreshIcon /> {anyBusy ? "Loading…" : "Refresh all"}
        </button>
      </div>

      {tiles.length > 0 && (
        <div className="kpis">
          {tiles.map((tile) => (
            <div key={tile.key} className="kpi">
              <span className="kpi-label">{tile.label}</span>
              <span className="kpi-value num">{tile.value}</span>
              {tile.note && <span className="kpi-note">{tile.note}</span>}
            </div>
          ))}
        </div>
      )}

      {SECTIONS.map(([slug, title, description, question]) => {
        const View = VIEWS[slug];
        const data = results[slug]?.data;
        const loading = busy[slug] && !data;
        return (
          <section key={slug} className="card" aria-busy={busy[slug] ? "true" : "false"}>
            <div className="card-head">
              <div>
                <h2>{title}</h2>
                <p className="muted">{description}</p>
              </div>
              <button
                type="button"
                className="small ghost icon-button"
                disabled={busy[slug] || !token}
                onClick={() => run(slug, question)}
                aria-label={`Refresh ${title.toLowerCase()}`}
                title="Refresh"
              >
                <RefreshIcon />
              </button>
            </div>
            {errors[slug] && <div className="error">{errors[slug]}</div>}
            {loading && <Skeleton />}
            {!loading && data && <View data={data} />}
            {!loading && !data && !errors[slug] && <p className="notice">Not loaded yet.</p>}
          </section>
        );
      })}
    </main>
  );
}
