"""add_card_section_fields_to_catalog

Revision ID: 4ee7302ac66b
Revises: e5b8d2c7a930
Create Date: 2026-12-07 00:00:00.000000

Adds the serie/administrator fields consumed by the boba-fett-mcp 3-section cards:
- catalog_product_series: entry_minimum_usd, min_permanence_months, early_exit,
  penalty_pct, has_insurance, maturity_date
- catalog_product_series_admin: fixed_sale_cost_usd

NUMERIC fee/amount columns follow the existing catalog convention (penalty_pct is a
FRACTION, 0.05 = 5%). Uses ADD COLUMN IF NOT EXISTS so the migration is safe in
environments where the columns were already applied out of band (local dev).
"""

from alembic import op

revision = "4ee7302ac66b"
down_revision = "e5b8d2c7a930"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE catalog_product_series
            ADD COLUMN IF NOT EXISTS entry_minimum_usd     NUMERIC,
            ADD COLUMN IF NOT EXISTS min_permanence_months NUMERIC,
            ADD COLUMN IF NOT EXISTS early_exit            TEXT,
            ADD COLUMN IF NOT EXISTS penalty_pct           NUMERIC,
            ADD COLUMN IF NOT EXISTS has_insurance         BOOLEAN,
            ADD COLUMN IF NOT EXISTS maturity_date         DATE;
        """
    )
    op.execute(
        """
        ALTER TABLE catalog_product_series_admin
            ADD COLUMN IF NOT EXISTS fixed_sale_cost_usd   NUMERIC;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE catalog_product_series_admin
            DROP COLUMN IF EXISTS fixed_sale_cost_usd;
        """
    )
    op.execute(
        """
        ALTER TABLE catalog_product_series
            DROP COLUMN IF EXISTS maturity_date,
            DROP COLUMN IF EXISTS has_insurance,
            DROP COLUMN IF EXISTS penalty_pct,
            DROP COLUMN IF EXISTS early_exit,
            DROP COLUMN IF EXISTS min_permanence_months,
            DROP COLUMN IF EXISTS entry_minimum_usd;
        """
    )
