# SPDX-License-Identifier: AGPL-3.0-or-later
"""Procurement metadata on bom_lines and items for cost rollup and 1-click vendor exports."""

SQL = """
ALTER TABLE bom_lines ADD COLUMN make_or_buy TEXT NOT NULL DEFAULT '';
ALTER TABLE bom_lines ADD COLUMN vendor_name TEXT NOT NULL DEFAULT '';
ALTER TABLE bom_lines ADD COLUMN vendor_sku TEXT NOT NULL DEFAULT '';
ALTER TABLE bom_lines ADD COLUMN product_url TEXT NOT NULL DEFAULT '';
ALTER TABLE bom_lines ADD COLUMN unit_price REAL;
ALTER TABLE bom_lines ADD COLUMN currency TEXT NOT NULL DEFAULT 'USD';
ALTER TABLE bom_lines ADD COLUMN lead_time_days INTEGER;
ALTER TABLE bom_lines ADD COLUMN qty_ordered REAL NOT NULL DEFAULT 0;
ALTER TABLE bom_lines ADD COLUMN qty_received REAL NOT NULL DEFAULT 0;
ALTER TABLE bom_lines ADD COLUMN order_status TEXT NOT NULL DEFAULT 'Not Ordered';
ALTER TABLE bom_lines ADD COLUMN subsystem_budget_code TEXT NOT NULL DEFAULT '';

ALTER TABLE items ADD COLUMN make_or_buy TEXT NOT NULL DEFAULT '';
ALTER TABLE items ADD COLUMN vendor_name TEXT NOT NULL DEFAULT '';
ALTER TABLE items ADD COLUMN vendor_sku TEXT NOT NULL DEFAULT '';
ALTER TABLE items ADD COLUMN product_url TEXT NOT NULL DEFAULT '';
ALTER TABLE items ADD COLUMN unit_price REAL;
ALTER TABLE items ADD COLUMN currency TEXT NOT NULL DEFAULT 'USD';
ALTER TABLE items ADD COLUMN lead_time_days INTEGER;
ALTER TABLE items ADD COLUMN qty_ordered REAL NOT NULL DEFAULT 0;
ALTER TABLE items ADD COLUMN qty_received REAL NOT NULL DEFAULT 0;
ALTER TABLE items ADD COLUMN order_status TEXT NOT NULL DEFAULT 'Not Ordered';
ALTER TABLE items ADD COLUMN subsystem_budget_code TEXT NOT NULL DEFAULT '';
"""
