"""The catalog of read-only report tools, one per report.

Each tool reuses the report's existing permission check and read function from the ``database``
facade. No write function is referenced here; ``test_ai_report_tools`` enforces that.
"""

from __future__ import annotations

from typing import Any, Dict

import database

from .registry import (
    LIMIT,
    SORT_ORDER,
    Param,
    ToolRegistry,
    ToolSpec,
    any_of,
    menu_permission,
)


def _limit(args: Dict[str, Any], default: int = 10) -> int:
    return min(int(args.get("limit", default)), 20)


# --- permission checks for reports that only guard by login today ----------
_peak_perm = any_of(database.can_view_reports,
                    menu_permission("Product Peak Period", ("peak-period", "peak_period"), ("/peak-period",)))
_affinity_perm = any_of(database.can_view_reports,
                        menu_permission("Customer Affinity", ("customer-affinity",), ("/menus/customer-affinity",)))
_ink_perm = menu_permission("Ink Dependency", ("ink", "ink-dependency"), ("/menus/ink", "/menus/ink-dependency"))
_dashboard_perm = any_of(database.can_view_reports, lambda user: bool(user))


def build_registry() -> ToolRegistry:
    specs = [
        ToolSpec(
            name="sales_summary",
            report="Sales & Dashboard",
            page_url="/menus/dashboard",
            description="Overall business numbers: KPIs, 12-month sales trend, top selling products and top customers.",
            can_use=_dashboard_perm,
            params=(LIMIT,),
            run=lambda a: {
                "kpis": database.get_dashboard_kpis(),
                "monthly_trend": database.get_monthly_sales_trend(months=12),
                "top_products": database.get_top_selling_products(limit=_limit(a)),
                "top_customers": database.get_top_customers(limit=_limit(a)),
            },
        ),
        ToolSpec(
            name="sales_report",
            report="Sales report",
            page_url="/reports",
            description="Filtered sales totals and revenue change for a date range, optional product/category/customer.",
            can_use=database.can_view_reports,
            params=(
                Param("start_date", "date", "Start of the period (YYYY-MM-DD)."),
                Param("end_date", "date", "End of the period (YYYY-MM-DD)."),
                Param("product_id", "id", "Optional product ID."),
                Param("category_id", "id", "Optional category ID."),
                Param("customer_id", "id", "Optional customer ID (CS_ID)."),
            ),
            link_keys={"start_date": "start_date", "end_date": "end_date", "customer_id": "customer_id"},
            run=lambda a: database.get_sales_report(a),
        ),
        ToolSpec(
            name="customer_payment_risk",
            report="Customer Payment Risk",
            page_url="/customer-payment-risk",
            description="Which customers have unpaid or overdue invoices, and good vs long-due customers. "
                        "'long_due' standing = more than half of purchases unpaid AND oldest unpaid bill 90+ days old "
                        "(the owner's rule); 'good' otherwise. Balances and overdue status are often Unknown; "
                        "never treat Unknown as zero.",
            can_use=database.can_view_customer_payment_risk,
            params=(
                Param("q", "string", "Search by customer name or ID."),
                Param("overdue_status", "enum", "Filter by status.",
                      choices=("all", "overdue", "not_overdue", "unknown", "no_invoices")),
                Param("standing", "enum", "Filter by due standing (good vs long due customers).",
                      choices=("all", "long_due", "good", "unknown")),
                Param("sort_by", "enum", "Sort field.",
                      choices=("overdue_amount", "days_overdue", "unpaid_total", "invoiced_total",
                               "due_share", "oldest_unpaid_days", "customer_name", "last_payment_date")),
                SORT_ORDER, LIMIT,
            ),
            link_keys={"q": "q", "overdue_status": "overdue_status", "standing": "standing", "sort_by": "sort_by"},
            run=lambda a: database.get_customer_payment_risk_report(
                q=a.get("q", ""), overdue_status=a.get("overdue_status", "all"), standing=a.get("standing", "all"),
                sort_by=a.get("sort_by", "overdue_amount"), sort_order=a.get("sort_order", "desc"),
                page=1, page_size=_limit(a)),
        ),
        ToolSpec(
            name="customer_profitability",
            report="Customer Profitability",
            page_url="/customer-profitability",
            description="Gross profit (not net profit) by customer or by product for a date range. "
                        "Gross profit is Unknown when a cost is missing.",
            can_use=database.can_view_customer_profitability,
            params=(
                Param("view", "enum", "Group by customer or product.", choices=("customers", "products")),
                Param("start_date", "date", "Start of the period (YYYY-MM-DD)."),
                Param("end_date", "date", "End of the period (YYYY-MM-DD)."),
                Param("q", "string", "Search by name or ID."),
                Param("customer_id", "id", "Optional customer ID to limit products to one customer."),
                Param("sort_by", "enum", "Sort field.",
                      choices=("gross_profit", "gross_margin", "net_sales", "sales", "returns", "cost_coverage")),
                SORT_ORDER, LIMIT,
            ),
            link_keys={"view": "view", "start_date": "start_date", "end_date": "end_date",
                       "customer_id": "customer_id", "sort_by": "sort_by"},
            run=lambda a: database.get_customer_profitability_report(
                view=a.get("view", "customers"), start_date=a.get("start_date", ""), end_date=a.get("end_date", ""),
                q=a.get("q", ""), customer_id=a.get("customer_id", ""), sort_by=a.get("sort_by", "gross_profit"),
                sort_order=a.get("sort_order", "desc"), page=1, page_size=_limit(a)),
        ),
        ToolSpec(
            name="dormant_clients",
            report="Dormant Clients",
            page_url="/dormant-clients",
            description="Customers who have stopped buying, with how overdue their usual purchase cycle is.",
            can_use=database.can_view_dormant_clients,
            params=(
                Param("search", "string", "Search by customer name or ID."),
                Param("status_filter", "enum", "Filter by status.",
                      choices=("all", "dormant", "insufficient_data", "active")),
                Param("sort_by", "enum", "Sort field.",
                      choices=("days_overdue", "days_since_last", "customer_name", "last_purchase_date", "avg_interval")),
                SORT_ORDER, LIMIT,
            ),
            link_keys={"status_filter": "status"},
            run=lambda a: database.get_dormant_clients_report(
                search=a.get("search") or None, status_filter=a.get("status_filter", "all"),
                sort_by=a.get("sort_by", "days_overdue"), sort_order=a.get("sort_order", "desc"),
                page=1, page_size=_limit(a)),
        ),
        ToolSpec(
            name="stock_out_analysis",
            report="Stock-out Analysis",
            page_url="/menus/stock-out-analysis",
            description="Products that are out of stock or selling down, to decide what to restock. "
                        "Missing stock is Unknown, not zero.",
            can_use=database.can_view_stock_out_analysis,
            params=(
                Param("search", "string", "Search by product name or ID."),
                Param("category_id", "id", "Optional category ID."),
                Param("stock_status", "enum", "Filter by stock state.",
                      choices=("all", "in_stock", "low_stock", "out_of_stock", "unknown")),
                Param("start_date", "date", "Start of the period (YYYY-MM-DD)."),
                Param("end_date", "date", "End of the period (YYYY-MM-DD)."),
                LIMIT,
            ),
            link_keys={"search": "search", "category_id": "category_id", "stock_status": "stock_status"},
            run=lambda a: database.get_stock_out_report(
                {k: a[k] for k in ("search", "category_id", "stock_status", "start_date", "end_date") if k in a},
                page=1, page_size=_limit(a)),
        ),
        ToolSpec(
            name="old_stock_buyers",
            report="Old Stock & Buyers",
            page_url="/old-stock-buyers",
            description="Products sitting in stock a long time and the customers who bought them before. "
                        "Stock age may be Unknown. A past purchase does not prove current need.",
            can_use=database.can_view_old_stock_buyers,
            params=(
                Param("query", "string", "Search by product name, ID, category or brand."),
                Param("min_age_days", "integer", "Only products in stock at least this many days.", minimum=0, maximum=3650),
                Param("sort_by", "enum", "Sort field.",
                      choices=("stock_age", "product_name", "stock_quantity", "category")),
                SORT_ORDER, LIMIT,
            ),
            link_keys={"query": "q", "min_age_days": "min_age_days", "sort_by": "sort_by"},
            run=lambda a: database.search_products_with_stock_age(
                query=a.get("query", ""), min_age_days=a.get("min_age_days"),
                sort_by=a.get("sort_by", "stock_age"), sort_order=a.get("sort_order", "desc"),
                page=1, page_size=_limit(a)),
        ),
        ToolSpec(
            name="customer_warranty",
            report="Warranty Customers",
            page_url="/menus/customer-warranty",
            description="Product warranties and whether each is active, expiring or expired. Status is Unknown when dates are missing.",
            can_use=database.can_view_customer_warranty,
            params=(
                Param("search", "string", "Search by customer or product."),
                Param("status_filter", "enum", "Filter by warranty status.",
                      choices=("all", "active", "expiring", "expired", "unknown")),
                SORT_ORDER, LIMIT,
            ),
            run=lambda a: database.get_warranty_records(
                search=a.get("search") or None,
                status_filter=None if a.get("status_filter", "all") == "all" else a.get("status_filter"),
                sort_order=a.get("sort_order", "asc"), page=1, page_size=_limit(a)),
        ),
        ToolSpec(
            name="customer_gifts",
            report="Customer Gifts",
            page_url="/menus/customer-gifts",
            description="Gift suggestions based on past purchases (new and repeat customers). Listed facts, no scores.",
            can_use=database.can_view_customer_gifts,
            params=(
                Param("search", "string", "Search by customer name or ID."),
                Param("group", "enum", "Which customer group.", choices=("all", "new", "repeat")),
                SORT_ORDER, LIMIT,
            ),
            run=lambda a: database.get_customer_gifts_suggestions(
                search=a.get("search") or None, group=a.get("group", "all"),
                sort_order=a.get("sort_order", "desc"), page=1, page_size=_limit(a)),
        ),
        ToolSpec(
            name="customer_kyc",
            report="Customer KYC",
            page_url="/menus/customer-kyc",
            description="Customer directory with business profile and purchase summary (read only).",
            can_use=database.can_view_customer_kyc,
            params=(
                Param("search", "string", "Search by customer name or ID."),
                Param("business_type", "string", "Optional business type filter."),
                LIMIT,
            ),
            run=lambda a: database.get_customer_kyc_directory(
                search=a.get("search") or None, business_type=a.get("business_type") or None,
                page=1, page_size=_limit(a)),
        ),
        ToolSpec(
            name="equivalent_models",
            report="Equivalent Models",
            page_url="/equivalent-models",
            description="Alternative/compatible product models for a given product. Requires a source product ID.",
            can_use=database.can_view_equivalent_models,
            params=(
                Param("source_product_id", "id", "The product ID to find alternatives for (required)."),
                Param("search", "string", "Optional search within the alternatives."),
                LIMIT,
            ),
            link_keys={"source_product_id": "product_id"},
            run=lambda a: database.list_alternative_relationships(
                a["source_product_id"], search=a.get("search", ""), page=1, page_size=_limit(a))
            if a.get("source_product_id") else {"note": "A source_product_id is required."},
        ),
        ToolSpec(
            name="product_peak_period",
            report="Product Peak Period",
            page_url="/peak-period",
            description="When products sell the most (day, hour, month). All-time data.",
            can_use=_peak_perm,
            params=(Param("product_id", "id", "Optional product ID for a single-product detail."),),
            run=lambda a: database.get_product_peak_detail(a["product_id"]) if a.get("product_id")
            else database.get_peak_timing_summary(),
        ),
        ToolSpec(
            name="customer_affinity",
            report="Customer Affinity",
            page_url="/menus/customer-affinity",
            description="Which customers buy which product categories. Provide a customer_id for one customer's breakdown.",
            can_use=_affinity_perm,
            params=(Param("customer_id", "id", "Optional customer ID for a single-customer breakdown."),),
            run=lambda a: database.get_customer_product_breakdown(a["customer_id"]) if a.get("customer_id")
            else database.get_affinity_overview(),
        ),
        ToolSpec(
            name="ink_refill_due",
            report="Ink Dependency",
            page_url="/menus/ink",
            description="Customers whose ink refill cycle has passed, as refill-due alerts.",
            can_use=_ink_perm,
            params=(),
            run=lambda a: {"refill_due": database.get_refill_due_alerts()},
        ),
    ]
    return ToolRegistry(specs)


REGISTRY = build_registry()
