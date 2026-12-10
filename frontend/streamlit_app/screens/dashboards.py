"""Manager analytics: forecasting, inventory, routing and pricing dashboards."""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from frontend.streamlit_app.api import DistriMinClient
from frontend.streamlit_app.components import bar_chart, metric_cards, show_error, to_frame
from frontend.streamlit_app.session import can_view_analytics


def _agent_data(client: DistriMinClient, slug: str, question: str, metadata: dict[str, str] | None = None) -> dict[str, Any] | None:
    try:
        response = client.ask_agent(slug, question, metadata)
    except Exception as exc:
        show_error(exc)
        return None
    if not isinstance(response, dict):
        show_error("Agent returned an unexpected response shape")
        return None
    data = response.get("data")
    return data if isinstance(data, dict) else {}


def render_dashboards(client: DistriMinClient) -> None:
    st.header("Operations dashboards")
    if not can_view_analytics():
        st.info("Analytics are available to managers and sales representatives.")
        return

    if st.button("Refresh forecasting", key="refresh-forecast", use_container_width=True):
        result = _agent_data(client, "forecasting", "Forecast demand for the next 30 days")
        if result is not None:
            products = to_frame(result.get("products"))
            st.session_state["forecast-frame"] = products
            st.markdown(result.get("answer", ""))
    forecast = st.session_state.get("forecast-frame", pd.DataFrame())
    if not forecast.empty and "sku" in forecast and "predicted" in forecast:
        chart = forecast[["sku", "predicted"]].copy()
        chart["predicted"] = pd.to_numeric(chart["predicted"], errors="coerce").fillna(0)
        st.bar_chart(chart.set_index("sku"), use_container_width=True)
    else:
        st.info("Run a forecast to see demand by product.")

    st.subheader("Inventory replenishment")
    if st.button("Review inventory", key="refresh-inventory", use_container_width=True):
        result = _agent_data(client, "inventory", "Which products need replenishment?")
        if result is not None:
            frame = to_frame(result.get("recommendations"))
            st.session_state["inventory-frame"] = frame
            st.markdown(result.get("answer", ""))
    inventory = st.session_state.get("inventory-frame", pd.DataFrame())
    if not inventory.empty:
        metric_cards(
            {
                "Products reviewed": len(inventory),
                "Reorder candidates": int(sum(bool(value) for value in inventory.get("low_stock", []))),
            }
        )
        bar_chart(
            inventory,
            label="sku" if "sku" in inventory else "product_id",
            value="reorder_quantity",
            title="reorder quantities",
        )
    else:
        st.info("No inventory review has been run in this session.")

    st.subheader("Route plan")
    if st.button("Optimize routes", key="refresh-routes", use_container_width=True):
        result = _agent_data(client, "routing", "Optimize today's delivery routes")
        if result is not None:
            routes = result.get("routes") or []
            stops = [
                {
                    "vehicle_id": route.get("vehicle_id"),
                    "sequence": stop.get("sequence"),
                    "distance_km": stop.get("distance_from_previous_km"),
                    "delivery_id": stop.get("delivery_id"),
                }
                for route in routes
                for stop in (route.get("stops") or [])
            ]
            st.session_state["route-frame"] = to_frame(stops)
            st.markdown(result.get("answer", ""))
    routes = st.session_state.get("route-frame", pd.DataFrame())
    if not routes.empty:
        st.dataframe(routes, use_container_width=True, hide_index=True)
        bar_chart(
            routes.sort_values("sequence") if "sequence" in routes else routes,
            label="delivery_id",
            value="distance_km",
            title="route legs",
        )
    else:
        st.info("Run route optimization to see delivery sequences.")

    st.subheader("Pricing review")
    if st.button("Review pricing", key="refresh-pricing", use_container_width=True):
        result = _agent_data(client, "pricing", "Review prices for margin violations")
        if result is not None:
            st.session_state["pricing-frame"] = to_frame(result.get("reviews"))
            st.markdown(result.get("answer", ""))
    pricing = st.session_state.get("pricing-frame", pd.DataFrame())
    if not pricing.empty:
        st.dataframe(pricing, use_container_width=True, hide_index=True)
        bar_chart(
            pricing,
            label="sku" if "sku" in pricing else "product_id",
            value="recommended_price",
            title="recommended prices",
        )
    else:
        st.info("Run a pricing review to see recommendations.")
