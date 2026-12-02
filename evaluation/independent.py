"""Second, independent computation of the gold-set expected values.

The six raw tables are read once with plain SELECT statements and every value is computed in
pandas, without `dashboard.metrics` or `investigation.tools`. Both computations follow the
metric definitions shown on the dashboard's Data Guide page (`dashboard/guide.py`), so agreement shows that the
implementations match, not that the definitions are right.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

import pandas as pd

FUNNEL_STEPS = ("Landing", "Products", "Product detail", "Cart", "Shipping", "Billing", "Thank-you")
STEP_URLS = {
    "Products": ("/products",),
    "Product detail": (
        "/the-original-mr-fuzzy",
        "/the-forever-love-bear",
        "/the-birthday-sugar-panda",
        "/the-hudson-river-mini-bear",
    ),
    "Cart": ("/cart",),
    "Shipping": ("/shipping",),
    "Billing": ("/billing", "/billing-2"),
    "Thank-you": ("/thank-you-for-your-order",),
}
FILTER_COLUMNS = {
    "devices": "device_type",
    "traffic_sources": "traffic_source",
    "session_types": "session_type",
    "ad_contents": "utm_content",
    "referrer_types": "referrer_type",
    "campaigns": "campaign",
}
# The dashboard's campaign labels, as the raw utm_campaign values they stand for (no campaign is "Untracked").
CAMPAIGN_VALUES = {"Brand": "brand", "Nonbrand": "nonbrand", "Desktop targeted": "desktop_targeted", "Pilot": "pilot",
                   "Untracked": "Untracked"}
DIMENSION_COLUMNS = {
    "Traffic source": "traffic_source",
    "Campaign": "campaign",
    "Device": "device_type",
    "Session type": "session_type",
}

Window = tuple[pd.Timestamp, pd.Timestamp]


def windows(start_month: str, end_month: str, compare: str) -> tuple[Window, Window | None]:
    """Current and comparison half-open windows made of whole calendar months."""
    start = pd.Timestamp(datetime.strptime(start_month, "%Y-%m"))
    end = pd.Timestamp(datetime.strptime(end_month, "%Y-%m")) + pd.DateOffset(months=1)
    if compare == "None":
        return (start, end), None
    if compare == "Previous year":
        year = pd.DateOffset(months=12)
        return (start, end), (start - year, end - year)
    if compare == "Previous period":
        length = (end.year - start.year) * 12 + end.month - start.month
        return (start, end), (start - pd.DateOffset(months=length), start)
    raise ValueError(f"Unsupported comparison: {compare}")


def _missing(values: pd.Series) -> pd.Series:
    return values.isna() | values.eq("NULL")


def decomposition(prior: dict, current: dict, basis: str) -> dict[str, float] | None:
    """Closed-form Shapley split of the gross change over sessions, order rate and AOV.

    Returns None when a factor is undefined in either period (no sessions or no orders).
    Net basis adds the signed refund impact.
    """
    factors = ("sessions", "conversion_rate", "aov")
    if any(values[key] is None for values in (prior, current) for key in factors):
        return None
    a0, b0, c0 = (prior[key] for key in factors)
    a1, b1, c1 = (current[key] for key in factors)

    def share(change: float, x0: float, x1: float, y0: float, y1: float) -> float:
        """One factor's Shapley share: its change times the other two factors' product, averaged over the six orders."""
        return change * (2 * x0 * y0 + 2 * x1 * y1 + x0 * y1 + x1 * y0) / 6

    result = {
        "Sessions": share(a1 - a0, b0, b1, c0, c1),
        "Order rate": share(b1 - b0, a0, a1, c0, c1),
        "Gross AOV": share(c1 - c0, a0, a1, b0, b1),
    }
    residual = (current["gross_revenue"] - prior["gross_revenue"]) - sum(result.values())
    if abs(residual) >= 0.005:
        result["Order/session timing residual"] = residual
    if basis == "Net":
        result["Recorded-refund impact"] = -(current["refund_amount"] - prior["refund_amount"])
    return result


class RawData:
    """The six tables, with session attributes joined onto orders and refunds."""

    def __init__(self, path: str | Path) -> None:
        with closing(sqlite3.connect(f"file:{Path(path)}?mode=ro", uri=True)) as connection:

            def read(sql: str) -> pd.DataFrame:
                """One SELECT over the read-only connection, as a DataFrame."""
                return pd.read_sql_query(sql, connection)

            sessions = read(
                "SELECT website_session_id, created_at, is_repeat_session, utm_source, "
                "utm_campaign, utm_content, device_type, http_referer FROM website_sessions"
            )
            self.pageviews = read(
                "SELECT website_pageview_id, website_session_id, pageview_url FROM website_pageviews"
            )
            orders = read("SELECT order_id, created_at, website_session_id, price_usd FROM orders")
            items = read("SELECT order_item_id, order_id, product_id, created_at, price_usd FROM order_items")
            refunds = read("SELECT order_item_id, created_at, refund_amount_usd FROM order_item_refunds")
            products = read("SELECT product_id, product_name FROM products")
            self.latest = {
                table: pd.Timestamp(read(f"SELECT MAX(created_at) AS value FROM {table}").iloc[0]["value"])
                for table in ("website_sessions", "website_pageviews", "orders", "order_items")
            }

        source = sessions["utm_source"].mask(_missing(sessions["utm_source"]))
        referer_missing = _missing(sessions["http_referer"])
        traffic = pd.Series("Other", index=sessions.index)
        traffic.loc[source.isin(["gsearch", "bsearch"])] = "Paid Search"
        traffic.loc[source.eq("socialbook")] = "Paid Social"
        traffic.loc[source.isna() & ~referer_missing] = "Organic Search"
        traffic.loc[source.isna() & referer_missing] = "Direct"
        sessions["traffic_source"] = traffic
        referrer = pd.Series("Direct", index=sessions.index)
        referrer.loc[~referer_missing] = "Organic"
        referrer.loc[source.notna()] = "Paid"
        sessions["referrer_type"] = referrer
        sessions["utm_content"] = sessions["utm_content"].mask(_missing(sessions["utm_content"]))
        sessions["campaign"] = sessions["utm_campaign"].mask(_missing(sessions["utm_campaign"]), "Untracked")
        sessions["session_type"] = sessions["is_repeat_session"].map({1: "Repeat", 0: "New"})
        sessions["created_at"] = pd.to_datetime(sessions["created_at"])
        self.sessions = sessions

        attributes = sessions[["website_session_id", *dict.fromkeys([*DIMENSION_COLUMNS.values(), *FILTER_COLUMNS.values()])]]
        orders["created_at"] = pd.to_datetime(orders["created_at"])
        self.orders = orders.merge(attributes, on="website_session_id", how="left")
        refunds["created_at"] = pd.to_datetime(refunds["created_at"])
        sold = items.merge(products, on="product_id").merge(orders[["order_id", "website_session_id"]], on="order_id")
        sold["created_at"] = pd.to_datetime(sold["created_at"])
        self.items = sold.merge(attributes, on="website_session_id", how="left")
        refunds = refunds.merge(items[["order_item_id", "order_id", "product_id"]], on="order_item_id").merge(
            products, on="product_id")
        refunds = refunds.merge(orders[["order_id", "website_session_id"]], on="order_id")
        self.refunds = refunds.merge(attributes, on="website_session_id", how="left")

    def _select(self, frame: pd.DataFrame, window: Window, filters: dict) -> pd.DataFrame:
        start, end = window
        mask = (frame["created_at"] >= start) & (frame["created_at"] < end)
        for key, values in filters.items():
            if key == "campaigns":
                values = [CAMPAIGN_VALUES.get(value, value) for value in values]
            mask &= frame[FILTER_COLUMNS[key]].isin(values)
        return frame[mask]

    def kpis(self, window: Window, filters: dict, basis: str) -> dict:
        """One window's sessions, orders, gross, refunded and net revenue, revenue on the basis, order rate and AOV."""
        sessions = len(self._select(self.sessions, window, filters))
        orders = self._select(self.orders, window, filters)
        gross = float(orders["price_usd"].sum())
        refund_amount = float(self._select(self.refunds, window, filters)["refund_amount_usd"].sum())
        count = len(orders)
        return {
            "sessions": sessions,
            "orders": count,
            "gross_revenue": gross,
            "refund_amount": refund_amount,
            "net_revenue": gross - refund_amount,
            "revenue": gross - refund_amount if basis == "Net" else gross,
            "conversion_rate": count / sessions if sessions else None,
            "aov": gross / count if count else None,
        }

    def segment_deltas(
        self, dimension: str, current: Window, comparison: Window, filters: dict, basis: str
    ) -> dict[str, float]:
        """Each segment's revenue change in one dimension, from the comparison window to the current one."""
        column = DIMENSION_COLUMNS[dimension]

        def revenue(window: Window) -> pd.Series:
            """Each segment's revenue in one window: gross, less refunds when the basis is not Gross."""
            gross = self._select(self.orders, window, filters).groupby(column)["price_usd"].sum()
            if basis == "Gross":
                return gross
            refunds = self._select(self.refunds, window, filters).groupby(column)["refund_amount_usd"].sum()
            return gross.sub(refunds, fill_value=0)

        return revenue(current).sub(revenue(comparison), fill_value=0).to_dict()

    def funnel(self, window: Window, filters: dict) -> dict[str, float | None]:
        """Step conversion where each step's first pageview follows the previous step's."""
        session_ids = self._select(self.sessions, window, filters)["website_session_id"]
        views = self.pageviews[self.pageviews["website_session_id"].isin(session_ids)]
        table = pd.DataFrame(index=pd.Index(session_ids, name="website_session_id"))
        table["Landing"] = views.groupby("website_session_id")["website_pageview_id"].min()
        for step, urls in STEP_URLS.items():
            matching = views[views["pageview_url"].isin(urls)]
            table[step] = matching.groupby("website_session_id")["website_pageview_id"].min()
        reached = {"Landing": len(table)}
        on_path = pd.Series(True, index=table.index)
        for previous, step in zip(FUNNEL_STEPS, FUNNEL_STEPS[1:]):
            on_path &= table[step] > table[previous]
            reached[step] = int(on_path.sum())
        return {
            f"{previous} → {step}": reached[step] / reached[previous] if reached[previous] else None
            for previous, step in zip(FUNNEL_STEPS, FUNNEL_STEPS[1:])
        }

    def segment_values(self, dimension: str, window: Window, filters: dict, basis: str) -> dict[str, dict]:
        """Each segment's revenue, sessions and orders in one window."""
        column = DIMENSION_COLUMNS[dimension]
        sessions = self._select(self.sessions, window, filters).groupby(column).size()
        orders = self._select(self.orders, window, filters)
        revenue = orders.groupby(column)["price_usd"].sum()
        if basis == "Net":
            revenue = revenue.sub(self._select(self.refunds, window, filters).groupby(column)["refund_amount_usd"].sum(),
                                  fill_value=0)
        counts = orders.groupby(column).size()
        return {
            str(segment): {"revenue": float(revenue.get(segment, 0.0)), "sessions": int(count),
                           "orders": int(counts.get(segment, 0))}
            for segment, count in sessions.items()
        }

    def funnel_reached(self, window: Window, filters: dict) -> dict[str, int]:
        """Sessions reaching each funnel step in order, as in `funnel`."""
        session_ids = self._select(self.sessions, window, filters)["website_session_id"]
        views = self.pageviews[self.pageviews["website_session_id"].isin(session_ids)]
        table = pd.DataFrame(index=pd.Index(session_ids, name="website_session_id"))
        table["Landing"] = views.groupby("website_session_id")["website_pageview_id"].min()
        for step, urls in STEP_URLS.items():
            table[step] = views[views["pageview_url"].isin(urls)].groupby("website_session_id")["website_pageview_id"].min()
        reached = {"Landing": len(table)}
        on_path = pd.Series(True, index=table.index)
        for previous, step in zip(FUNNEL_STEPS, FUNNEL_STEPS[1:]):
            on_path &= table[step] > table[previous]
            reached[step] = int(on_path.sum())
        return reached

    def product_sales(self, window: Window, filters: dict) -> dict[str, dict]:
        """Each product's gross revenue and units from the items sold in one window."""
        selected = self._select(self.items, window, filters)
        grouped = selected.groupby("product_name")["price_usd"].agg(["sum", "count"])
        return {str(name): {"revenue": float(row["sum"]), "units": int(row["count"])} for name, row in grouped.iterrows()}

    def product_refunds(self, window: Window, filters: dict) -> dict[str, float]:
        """Each product's refunded amount in one window, dated by the refund."""
        selected = self._select(self.refunds, window, filters)
        return selected.groupby("product_name")["refund_amount_usd"].sum().to_dict()

    def coverage(self) -> dict[str, str]:
        """Complete calendar months between the first session and the earliest core maximum."""
        first = self.sessions["created_at"].min()
        final = min(self.latest.values())
        months = list(pd.period_range(first.to_period("M"), final.to_period("M"), freq="M"))
        if first.day > 1:
            months = months[1:]
        if final.day < final.days_in_month:
            months = months[:-1]
        return {
            "first_complete_month": str(months[0]),
            "last_complete_month": str(months[-1]),
            "source_start": first.strftime("%Y-%m-%d"),
            "core_end": final.strftime("%Y-%m-%d"),
        }
