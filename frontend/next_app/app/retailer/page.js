"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import MoreToggle from "@/components/MoreToggle";
import { api, ApiError, isSessionExpired } from "@/lib/api";
import { formatNumber, previewRows } from "@/lib/dashboard";
import { formatDate, rowsOf } from "@/lib/format";
import { examplePrompts } from "@/lib/messageText";
import {
  orderStatusLabel,
  orderStatusTone,
  productIndex,
  purchaseRows,
  retailerKpis,
} from "@/lib/retailer";
import { canOpen } from "@/lib/roles";
import { expireSession, readToken, readUser } from "@/lib/session";

const PURCHASES_SHOWN = 20;
// Long tables show this many rows until "Show all" is pressed (same as Dashboards).
const PREVIEW = 8;
// The API returns purchases oldest first, so ask for its maximum and keep the newest.
const SALES_LIMIT = 5000;
const PRODUCT_PAGE = 200;

/** Every product page, so purchases can show names instead of ids. */
async function loadProducts(token) {
  const all = [];
  for (let page = 1; page <= 10; page += 1) {
    const rows = rowsOf(await api.business(token, "products", { page, page_size: PRODUCT_PAGE }));
    all.push(...rows);
    if (rows.length < PRODUCT_PAGE) break;
  }
  return all;
}

function friendly(err, what) {
  return err instanceof ApiError && err.status >= 400 && err.status < 500
    ? err.message
    : `Your ${what} could not be loaded. Please try again in a moment.`;
}

function Skeleton() {
  return (
    <div className="skeleton" aria-hidden="true">
      <span /><span /><span />
    </div>
  );
}

export default function RetailerPage() {
  const router = useRouter();
  const [orders, setOrders] = useState(null);
  const [purchases, setPurchases] = useState(null);
  const [errors, setErrors] = useState({});
  // Which long tables are open ("Show all").
  const [open, setOpen] = useState({});
  const toggle = (key) => setOpen((now) => ({ ...now, [key]: !now[key] }));

  useEffect(() => {
    const current = readToken();
    const user = readUser();
    if (!current) {
      router.replace("/login");
      return;
    }
    if (!canOpen(user, "/retailer")) {
      router.replace("/chat");
      return;
    }
    const fail = (key, what) => (err) => {
      if (isSessionExpired(err)) {
        expireSession(router);
        return;
      }
      setErrors((now) => ({ ...now, [key]: friendly(err, what) }));
    };
    api.business(current, "orders").then((data) => setOrders(rowsOf(data))).catch(fail("orders", "orders"));
    Promise.all([api.business(current, "sales", { limit: SALES_LIMIT }), loadProducts(current)])
      .then(([sales, products]) => setPurchases(purchaseRows(rowsOf(sales), productIndex(products), PURCHASES_SHOWN)))
      .catch(fail("purchases", "purchases"));
  }, [router]);

  const tiles = retailerKpis(orders);
  const examples = examplePrompts("retailer");

  return (
    <main className="shell">
      <div className="page-head">
        <div>
          <h1>My orders</h1>
          <p className="muted">Your orders and recent purchases.</p>
        </div>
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

      <section className="card">
        <div className="card-head">
          <div>
            <h2>Ask a question</h2>
            <p className="muted">About prices, fees or your orders. The answer opens in Chat.</p>
          </div>
          <Link className="button small" href="/chat">Ask in Chat</Link>
        </div>
        <div className="chips">
          {examples.map((text) => (
            <Link key={text} className="button chip" href={`/chat?ask=${encodeURIComponent(text)}`}>
              {text}
            </Link>
          ))}
        </div>
      </section>

      <div className="two-col even">
        <section className="card" aria-busy={orders === null && !errors.orders ? "true" : "false"}>
          <div className="card-head">
            <div>
              <h2>Orders</h2>
              <p className="muted">Newest first.</p>
            </div>
          </div>
          {errors.orders && <div className="error">{errors.orders}</div>}
          {orders === null && !errors.orders && <Skeleton />}
          {orders?.length === 0 && <p className="notice">You have no orders yet.</p>}
          {orders?.length > 0 && (
            <div className="table-wrap">
              <table>
                <thead><tr><th>Placed</th><th>Status</th><th className="num">Total (EGP)</th></tr></thead>
                <tbody>
                  {(open.orders ? orders : previewRows(orders, PREVIEW).shown).map((row, index) => (
                    <tr key={row.id || index}>
                      <td className="nowrap">{formatDate(row.ordered_at)}</td>
                      <td><span className={`status ${orderStatusTone(row.status)}`}>{orderStatusLabel(row.status)}</span></td>
                      <td className="num">{formatNumber(row.total_amount, 2)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <MoreToggle
                hidden={previewRows(orders, PREVIEW).hidden}
                total={orders.length}
                expanded={Boolean(open.orders)}
                onToggle={() => toggle("orders")}
              />
            </div>
          )}
        </section>

        <section className="card" aria-busy={purchases === null && !errors.purchases ? "true" : "false"}>
          <div className="card-head">
            <div>
              <h2>Recent purchases</h2>
              <p className="muted">Your latest {PURCHASES_SHOWN} purchases.</p>
            </div>
          </div>
          {errors.purchases && <div className="error">{errors.purchases}</div>}
          {purchases === null && !errors.purchases && <Skeleton />}
          {purchases?.length === 0 && <p className="notice">No purchases yet.</p>}
          {purchases?.length > 0 && (
            <div className="table-wrap">
              <table>
                <thead><tr><th>Date</th><th>Product</th><th className="num">Qty</th><th className="num">Amount (EGP)</th></tr></thead>
                <tbody>
                  {(open.purchases ? purchases : previewRows(purchases, PREVIEW).shown).map((row) => (
                    <tr key={row.key}>
                      <td className="nowrap">{row.date}</td>
                      <td>{row.name}{row.sku && <span className="cell-sub">{row.sku}</span>}</td>
                      <td className="num">{formatNumber(row.quantity)}</td>
                      <td className="num">{formatNumber(row.amount, 2)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <MoreToggle
                hidden={previewRows(purchases, PREVIEW).hidden}
                total={purchases.length}
                expanded={Boolean(open.purchases)}
                onToggle={() => toggle("purchases")}
              />
            </div>
          )}
        </section>
      </div>
    </main>
  );
}
