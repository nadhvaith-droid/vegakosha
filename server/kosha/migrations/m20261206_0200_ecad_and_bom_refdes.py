# SPDX-License-Identifier: AGPL-3.0-or-later
"""ECAD metadata on BOM lines & items (RefDes, Footprint, Value, MPN, DNP, Config) + read-only library folders."""

SQL = """
ALTER TABLE bom_lines ADD COLUMN refdes TEXT NOT NULL DEFAULT '';
ALTER TABLE bom_lines ADD COLUMN footprint TEXT NOT NULL DEFAULT '';
ALTER TABLE bom_lines ADD COLUMN value TEXT NOT NULL DEFAULT '';
ALTER TABLE bom_lines ADD COLUMN mpn TEXT NOT NULL DEFAULT '';
ALTER TABLE bom_lines ADD COLUMN manufacturer TEXT NOT NULL DEFAULT '';
ALTER TABLE bom_lines ADD COLUMN dnp INTEGER NOT NULL DEFAULT 0;
ALTER TABLE bom_lines ADD COLUMN configuration_name TEXT NOT NULL DEFAULT '';

ALTER TABLE items ADD COLUMN mpn TEXT NOT NULL DEFAULT '';
ALTER TABLE items ADD COLUMN manufacturer TEXT NOT NULL DEFAULT '';
ALTER TABLE items ADD COLUMN footprint TEXT NOT NULL DEFAULT '';

ALTER TABLE folders ADD COLUMN read_only_library INTEGER NOT NULL DEFAULT 0;
"""
