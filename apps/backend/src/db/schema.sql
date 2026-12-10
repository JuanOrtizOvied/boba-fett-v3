CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
    created_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    active_thread_id TEXT,
    first_name TEXT NOT NULL DEFAULT '',
    last_name TEXT NOT NULL DEFAULT ''
);

ALTER TABLE users ADD COLUMN IF NOT EXISTS active_thread_id TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS first_name TEXT NOT NULL DEFAULT '';
ALTER TABLE users ADD COLUMN IF NOT EXISTS last_name TEXT NOT NULL DEFAULT '';

CREATE TABLE IF NOT EXISTS refresh_tokens (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_refresh_tokens_user ON refresh_tokens (user_id);

CREATE TABLE IF NOT EXISTS products (
    id TEXT PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id),
    name TEXT NOT NULL,
    provider TEXT DEFAULT '',
    amount NUMERIC NOT NULL CHECK (amount > 0),
    underlying JSONB DEFAULT '[]',
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

ALTER TABLE products ADD COLUMN IF NOT EXISTS asset_class TEXT DEFAULT '';
ALTER TABLE products ADD COLUMN IF NOT EXISTS geographic_focus TEXT DEFAULT '';

-- Migration: geographic_focus TEXT -> JSONB
DO $$ BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name='products' AND column_name='geographic_focus' AND data_type='text'
  ) THEN
    -- Drop the TEXT default first: ALTER TYPE would otherwise try to cast the
    -- existing DEFAULT '' to jsonb and fail on a fresh apply.
    ALTER TABLE products ALTER COLUMN geographic_focus DROP DEFAULT;
    ALTER TABLE products ALTER COLUMN geographic_focus TYPE JSONB
      USING CASE WHEN geographic_focus IS NOT NULL AND geographic_focus != ''
        THEN jsonb_build_array(jsonb_build_object('name', geographic_focus, 'percentage', 100))
        ELSE '[]'::jsonb END;
    ALTER TABLE products ALTER COLUMN geographic_focus SET DEFAULT '[]'::jsonb;
  END IF;
END $$;

ALTER TABLE products ADD COLUMN IF NOT EXISTS commission TEXT DEFAULT '';
ALTER TABLE products ADD COLUMN IF NOT EXISTS currency TEXT DEFAULT '';
ALTER TABLE products ADD COLUMN IF NOT EXISTS administrator TEXT DEFAULT '';
ALTER TABLE products ADD COLUMN IF NOT EXISTS manager TEXT DEFAULT '';
ALTER TABLE products ADD COLUMN IF NOT EXISTS liquidity TEXT DEFAULT '';
ALTER TABLE products ADD COLUMN IF NOT EXISTS return_rate TEXT DEFAULT '';
ALTER TABLE products ADD COLUMN IF NOT EXISTS catalog_product_id INTEGER;
ALTER TABLE products ADD COLUMN IF NOT EXISTS isin TEXT DEFAULT '';
ALTER TABLE products ADD COLUMN IF NOT EXISTS distribution TEXT DEFAULT '';

-- Migration: normalize legacy category labels, backfill into asset_class,
-- then drop category (asset_class absorbs its role — same taxonomy values).
DO $$ BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name='products' AND column_name='category'
  ) THEN
    UPDATE products SET category = 'inversiones_directas' WHERE lower(category) IN ('real estate directo', 'inversiones directas', 'directas');
    UPDATE products SET category = 'mercados_privados' WHERE lower(category) IN ('mercados privados', 'mercados privado', 'privados');
    UPDATE products SET category = 'club_deals' WHERE lower(category) IN ('club deals', 'club');
    UPDATE products SET category = 'mercados_publicos' WHERE lower(category) IN ('mercados publicos', 'mercados públicos', 'publicos');
    UPDATE products SET category = 'cash_y_equivalentes' WHERE lower(category) IN ('cash y equivalentes', 'cash');
    UPDATE products SET asset_class = category WHERE asset_class IS NULL OR asset_class = '';
    ALTER TABLE products DROP COLUMN category;
  END IF;
END $$;
ALTER TABLE products ALTER COLUMN asset_class SET NOT NULL;

-- Migration: asset_class TEXT -> JSONB array
DO $$ BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name='products' AND column_name='asset_class' AND data_type='text'
  ) THEN
    UPDATE products SET asset_class = CASE
      WHEN asset_class IS NOT NULL AND asset_class != ''
      THEN jsonb_build_array(jsonb_build_object('name', asset_class, 'percentage', 100))::text
      ELSE '[]' END;
    ALTER TABLE products ALTER COLUMN asset_class TYPE JSONB USING asset_class::jsonb;
    ALTER TABLE products ALTER COLUMN asset_class SET DEFAULT '[]'::jsonb;
  END IF;
END $$;

DO $$ BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name='product_catalog' AND column_name='category'
  ) THEN
    UPDATE product_catalog SET category = 'inversiones_directas' WHERE lower(category) IN ('real estate directo', 'inversiones directas', 'directas');
    UPDATE product_catalog SET category = 'mercados_privados' WHERE lower(category) IN ('mercados privados', 'mercados privado', 'privados');
    UPDATE product_catalog SET category = 'club_deals' WHERE lower(category) IN ('club deals', 'club');
    UPDATE product_catalog SET category = 'mercados_publicos' WHERE lower(category) IN ('mercados publicos', 'mercados públicos', 'publicos');
    UPDATE product_catalog SET category = 'cash_y_equivalentes' WHERE lower(category) IN ('cash y equivalentes', 'cash');
    UPDATE product_catalog SET asset_class = category WHERE asset_class IS NULL OR asset_class = '';
    ALTER TABLE product_catalog DROP COLUMN category;
  END IF;
END $$;

-- Migration: remove subcategory, merge composition into underlying
ALTER TABLE products DROP COLUMN IF EXISTS subcategory;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='products' AND column_name='composition') THEN
    ALTER TABLE products DROP COLUMN IF EXISTS underlying;
    ALTER TABLE products RENAME COLUMN composition TO underlying;
  END IF;
END $$;

ALTER TABLE product_catalog DROP COLUMN IF EXISTS subcategory;
DO $$ BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name='product_catalog' AND column_name='underlying' AND data_type='text'
  ) THEN
    ALTER TABLE product_catalog DROP COLUMN underlying;
    ALTER TABLE product_catalog ADD COLUMN underlying JSONB DEFAULT '[]';
  END IF;
END $$;

-- Backfill: copy underlying from source products into catalog entries that have
-- none (skipped on a fresh apply — product_catalog is created further below).
DO $$ BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name='product_catalog' AND column_name='approved_from_product_id'
  ) THEN
    UPDATE product_catalog pc
    SET underlying = p.underlying
    FROM products p
    WHERE pc.approved_from_product_id = p.id
      AND (pc.underlying IS NULL OR pc.underlying = '[]'::jsonb)
      AND p.underlying IS NOT NULL
      AND p.underlying != '[]'::jsonb;
  END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_products_user ON products (user_id);
CREATE INDEX IF NOT EXISTS idx_products_catalog_product_id ON products (catalog_product_id);

CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE IF NOT EXISTS product_catalog (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    geographic_focus JSONB DEFAULT '[]',
    asset_class JSONB DEFAULT '[]',
    underlying JSONB DEFAULT '[]',
    commission TEXT DEFAULT '',
    currency TEXT DEFAULT '',
    administrator TEXT DEFAULT '',
    manager TEXT DEFAULT '',
    liquidity TEXT DEFAULT '',
    return_rate TEXT DEFAULT '',
    isin TEXT DEFAULT '',
    distribution TEXT DEFAULT '',
    is_deleted BOOLEAN NOT NULL DEFAULT false,
    codigo VARCHAR(50),
    cash_flows TEXT NOT NULL DEFAULT ''
);

-- Migration: product_catalog asset_class TEXT -> JSONB array
DO $$ BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name='product_catalog' AND column_name='asset_class' AND data_type='text'
  ) THEN
    UPDATE product_catalog SET asset_class = CASE
      WHEN asset_class IS NOT NULL AND asset_class != ''
      THEN jsonb_build_array(jsonb_build_object('name', asset_class, 'percentage', 100))::text
      ELSE '[]' END;
    -- Drop any TEXT default first (no-op when none): its '' cannot cast to jsonb.
    ALTER TABLE product_catalog ALTER COLUMN asset_class DROP DEFAULT;
    ALTER TABLE product_catalog ALTER COLUMN asset_class TYPE JSONB USING asset_class::jsonb;
    ALTER TABLE product_catalog ALTER COLUMN asset_class SET DEFAULT '[]'::jsonb;
  END IF;
END $$;

-- Migration: product_catalog geographic_focus TEXT -> JSONB
DO $$ BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name='product_catalog' AND column_name='geographic_focus' AND data_type='text'
  ) THEN
    -- Drop any TEXT default first (no-op when none): its '' cannot cast to jsonb.
    ALTER TABLE product_catalog ALTER COLUMN geographic_focus DROP DEFAULT;
    ALTER TABLE product_catalog ALTER COLUMN geographic_focus TYPE JSONB
      USING CASE WHEN geographic_focus IS NOT NULL AND geographic_focus != ''
        THEN jsonb_build_array(jsonb_build_object('name', geographic_focus, 'percentage', 100))
        ELSE '[]'::jsonb END;
    ALTER TABLE product_catalog ALTER COLUMN geographic_focus SET DEFAULT '[]'::jsonb;
  END IF;
END $$;
ALTER TABLE product_catalog ADD COLUMN IF NOT EXISTS approved_from_product_id TEXT;
ALTER TABLE product_catalog ADD COLUMN IF NOT EXISTS approved_at TIMESTAMPTZ;

ALTER TABLE product_catalog ADD COLUMN IF NOT EXISTS alternative_names TEXT[] DEFAULT '{}';

CREATE INDEX IF NOT EXISTS idx_catalog_name_trgm
    ON product_catalog USING gin (name gin_trgm_ops);

-- Mirrors migrations/versions/a1b2c3d4e5f6_enable_search_extensions.py.
-- Needed here too: insert/update/replace on product_catalog now call
-- normalize_catalog_text() to compute `slugs`, not just the read-side
-- search in get_catalog().
CREATE EXTENSION IF NOT EXISTS unaccent;

CREATE OR REPLACE FUNCTION normalize_catalog_text(input_text text)
RETURNS text
LANGUAGE sql
IMMUTABLE
PARALLEL SAFE
STRICT
AS $$
    SELECT lower(unaccent(input_text));
$$;

-- Mirrors migrations/versions/c3d4e5f6a1b2_add_slugs_to_product_catalog.py.
ALTER TABLE product_catalog ADD COLUMN IF NOT EXISTS slugs TEXT[] DEFAULT '{}';

UPDATE product_catalog
SET slugs = (
    SELECT COALESCE(ARRAY_AGG(DISTINCT normalize_catalog_text(btrim(v))), '{}')
    FROM unnest(array_prepend(name, COALESCE(alternative_names, '{}'::text[]))) AS v
    WHERE v IS NOT NULL AND btrim(v) <> ''
)
WHERE slugs = '{}';

-- Mirrors migrations/versions/d4e5f6a1b2c3_add_administrator_manager_entities.py and
-- e3a7c5b9d102_update_administrator_manager_tables.py (no score_is_fixed; slugs and
-- updated_at added) and b7d3f1a9c245_add_deleted_at_to_administrator_manager.py
-- (deleted_at, the soft delete marker: null means active) and
-- e5b8d2c7a930_add_entity_score_sync.py (origin: who created the row; the Excel sync only
-- deletes 'excel' rows, and the default is the protected 'initial').
CREATE TABLE IF NOT EXISTS administrator (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    score INTEGER,
    slugs JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    deleted_at TIMESTAMPTZ,
    origin TEXT NOT NULL DEFAULT 'initial' CONSTRAINT administrator_origin_check
        CHECK (origin IN ('initial', 'app', 'excel'))
);

CREATE TABLE IF NOT EXISTS manager (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    score INTEGER,
    slugs JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    deleted_at TIMESTAMPTZ,
    origin TEXT NOT NULL DEFAULT 'initial' CONSTRAINT manager_origin_check
        CHECK (origin IN ('initial', 'app', 'excel'))
);

-- A database created with the old shape is brought to the new one in place. The seed
-- inserts below come after this, so they never see score_is_fixed.
ALTER TABLE administrator DROP COLUMN IF EXISTS score_is_fixed;
ALTER TABLE administrator ADD COLUMN IF NOT EXISTS slugs JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE administrator ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ;
UPDATE administrator SET updated_at = COALESCE(created_at, now()) WHERE updated_at IS NULL;
ALTER TABLE administrator ALTER COLUMN updated_at SET DEFAULT now();
ALTER TABLE manager ADD COLUMN IF NOT EXISTS slugs JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE manager ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ;
UPDATE manager SET updated_at = COALESCE(created_at, now()) WHERE updated_at IS NULL;
ALTER TABLE manager ALTER COLUMN updated_at SET DEFAULT now();
ALTER TABLE administrator ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;
ALTER TABLE manager ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;
ALTER TABLE administrator ADD COLUMN IF NOT EXISTS origin TEXT NOT NULL DEFAULT 'initial'
    CONSTRAINT administrator_origin_check CHECK (origin IN ('initial', 'app', 'excel'));
ALTER TABLE manager ADD COLUMN IF NOT EXISTS origin TEXT NOT NULL DEFAULT 'initial'
    CONSTRAINT manager_origin_check CHECK (origin IN ('initial', 'app', 'excel'));

-- State and open problems of the administrator and manager Excel sync. Mirrors
-- migrations/versions/e5b8d2c7a930_add_entity_score_sync.py. One state row; the issues are
-- those of the last run only.
CREATE TABLE IF NOT EXISTS entity_score_sync_state (
    id INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    last_processed_hash TEXT,
    last_run_at TIMESTAMPTZ,
    error_code TEXT,
    error_detail TEXT,
    summary JSONB NOT NULL DEFAULT '{}'::jsonb
);
CREATE TABLE IF NOT EXISTS entity_score_sync_issue (
    id SERIAL PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('administrators', 'managers')),
    row_number INTEGER NOT NULL,
    name TEXT NOT NULL,
    value TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL
);

-- Markowitz correlation matrix of asset classes. Mirrors
-- migrations/versions/c9a4e6d2f815_add_markowitz_matrix.py. One row per asset and one row per
-- cell (both directions stored); the diagonal is always 1 and a value stays within -1 to 1.
CREATE TABLE IF NOT EXISTS markowitz_asset (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    slugs JSONB NOT NULL DEFAULT '[]'::jsonb,
    position INTEGER NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS markowitz_correlation (
    row_asset_id INTEGER NOT NULL REFERENCES markowitz_asset(id) ON DELETE RESTRICT,
    col_asset_id INTEGER NOT NULL REFERENCES markowitz_asset(id) ON DELETE RESTRICT,
    value NUMERIC(5, 4) NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (row_asset_id, col_asset_id),
    CONSTRAINT markowitz_correlation_value_range CHECK (value BETWEEN -1 AND 1),
    CONSTRAINT markowitz_correlation_diagonal CHECK (row_asset_id <> col_asset_id OR value = 1)
);
CREATE INDEX IF NOT EXISTS idx_markowitz_correlation_col ON markowitz_correlation (col_asset_id);

ALTER TABLE product_catalog ADD COLUMN IF NOT EXISTS administrator_score INTEGER;
ALTER TABLE product_catalog ADD COLUMN IF NOT EXISTS manager_score INTEGER;
ALTER TABLE product_catalog ADD COLUMN IF NOT EXISTS isin TEXT DEFAULT '';
ALTER TABLE product_catalog ADD COLUMN IF NOT EXISTS distribution TEXT DEFAULT '';
-- Soft delete + Excel sync fields. Mirrors
-- migrations/versions/a7c3e91d5b24_add_soft_delete_codigo_cash_flows.py.
ALTER TABLE product_catalog ADD COLUMN IF NOT EXISTS is_deleted BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE product_catalog ADD COLUMN IF NOT EXISTS codigo VARCHAR(50);
-- Mirrors migrations/versions/9c4e7a2b5d16_widen_product_catalog_codigo.py: a database
-- created with the old VARCHAR(20) column is widened in place (keeps data and the index).
DO $$ BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name='product_catalog' AND column_name='codigo'
      AND character_maximum_length < 50
  ) THEN
    ALTER TABLE product_catalog ALTER COLUMN codigo TYPE VARCHAR(50);
  END IF;
END $$;
ALTER TABLE product_catalog ADD COLUMN IF NOT EXISTS cash_flows TEXT NOT NULL DEFAULT '';
CREATE UNIQUE INDEX IF NOT EXISTS uq_product_catalog_codigo ON product_catalog (codigo);

INSERT INTO administrator (name, score) VALUES
    ('ACRES Sociedad Titulizadora S.A', 5),
    ('AFP Habitat', 8),
    ('Amara Foods EIRL', 2),
    ('American Ventures', 5),
    ('Art Atlas S.R.L', 5),
    ('Aurora Grupo Inmobiliario', 4),
    ('Banco comercio', 5),
    ('Baring', 10),
    ('Barings', 10),
    ('BBVA SAB', 9),
    ('BBVA SAF', 9),
    ('BCP', 9),
    ('Blum SAF', 7),
    ('BNP Paribas', 10),
    ('BNY', 10),
    ('BTG Pactual SAB', 8),
    ('BTG Pactual SAF', 8),
    ('Caja Arequipa', 8),
    ('Caja Huancayo', 5),
    ('Caja Piura', 6),
    ('Cash o efectivo', NULL),
    ('Celta Contratistas', 4),
    ('Charles Schwab', 10),
    ('Citibank', 10),
    ('Compartamos', 8),
    ('Compass SAF', 8),
    ('Cooperativa Kori', 7),
    ('Core Capital', 6),
    ('Coril', 5),
    ('Coril SAF', 8),
    ('Credicorp Capital SAB', 9),
    ('Credicorp Capital SAF', 9),
    ('El Dorado SAF', 5),
    ('Faro Capital / Edifica', 8),
    ('Fidelity', 10),
    ('Financiera Oh', 6),
    ('Financiera surgir', 6),
    ('Flip', 4),
    ('GSDynamic', 6),
    ('HAPI', 6),
    ('HSBC', 10),
    ('Inteligo Bank', 8),
    ('Inteligo SAB', 9),
    ('Interactive Brokers', 9),
    ('Interbank', 9),
    ('Interfondos SAF', 9),
    ('Inversiones directas en empresas fuera de Peru', 6),
    ('Inversiones directas en empresas Peru', 5),
    ('Inversiones directas en propiedades fuera de peru', 9),
    ('Inversiones directas en propiedades Peru', 9),
    ('JPM', 10),
    ('Kallpa SAB', 7),
    ('LarrainVial SAB', 8),
    ('LPL', 10),
    ('Macrocapitales SAF', 7),
    ('Mapfre', 8),
    ('Medalist Partners', 9),
    ('Northern Trust', 10),
    ('Numa', 8),
    ('Pacifico Seguros', 6),
    ('PAHO', 7),
    ('Pershing', 10),
    ('Pichincha', 6),
    ('Prisma Inmobiliaria', 4),
    ('Produbanco', 7),
    ('Propio', 5),
    ('Propio / Exchange', 5),
    ('Prudential SAF', 7),
    ('S &T Comunicaciones Integral', 2),
    ('Sabadell', 9),
    ('Scotia Fondos SAF', 9),
    ('Scotia SAB', 9),
    ('Seminario SAB', 7),
    ('State Street', 10),
    ('Sura', 7),
    ('Sura SAB', 8),
    ('Sura SAF', 8),
    ('Tyba - Credicorp', 9),
    ('UBS', 10),
    ('Vanguard', 10),
    ('Zest Capital', 4)
ON CONFLICT (name) DO NOTHING;

INSERT INTO manager (name, score) VALUES
    ('Acciones directas', 10),
    ('Aegon Asset Management', 8),
    ('AFP Habitat', 8),
    ('Amara Foods EIRL', 2),
    ('American Ventures', 4),
    ('Apollo', 10),
    ('AQR', 10),
    ('Aurora Grupo Inmobiliario', 4),
    ('AXA Investment Managers', 9),
    ('Banco comercio', 5),
    ('Baring', 10),
    ('Barings', 10),
    ('BBVA SAF', 6),
    ('Blackrock', 10),
    ('Blackstone', 10),
    ('Blue Owl', 10),
    ('Blum SAF', 4),
    ('Bonos directos', 10),
    ('Brookfield', 10),
    ('BTG Pactual SAF', 5),
    ('Caja Arequipa', 8),
    ('Caja Huancayo', 5),
    ('Caja Piura', 6),
    ('Carlyle', 10),
    ('Cash o efectivo', 10),
    ('Celta Contratistas', 4),
    ('Cía. de Minas Buenaventura', 8),
    ('Citibank', 9),
    ('Cliffwater', 9),
    ('Compartamos', 8),
    ('Compass SAF', 6),
    ('Cooperativa Kori', 7),
    ('Core Capital', 5),
    ('Coril', 5),
    ('Credicorp Capital SAF', 6),
    ('Edifica', 8),
    ('Financiera Confianza', 3),
    ('Financiera Oh', 6),
    ('Financiera surgir', 6),
    ('Finsmart', 3),
    ('FLIP', 4),
    ('Global X', 8),
    ('GSA', 6),
    ('GSDynamic', 6),
    ('HPS', 9),
    ('iCapital', 8),
    ('Illusione', 6),
    ('Inteligo Bank', 8),
    ('Inteligo SAB', 9),
    ('Interactive Brokers', 9),
    ('Interbank', 9),
    ('Interfondos', 7),
    ('Interseguro', 8),
    ('Inversiones Directas', 10),
    ('Inversiones directas en empresas fuera de Peru', 5),
    ('Inversiones directas en empresas Peru', 4),
    ('Inversiones directas en propiedades fuera de peru', 9),
    ('Inversiones directas en propiedades Peru', 9),
    ('Invesco', 9),
    ('Janus Henderson', 9),
    ('JPMorgan', 8),
    ('KKR', 10),
    ('Mapfre', 7),
    ('Medalist', 9),
    ('Medalist Partners', 7),
    ('MFS', 10),
    ('Ninety One', 8),
    ('Nordea', 9),
    ('Numa', 8),
    ('Nvidia Corp', 8),
    ('Oaktree', 10),
    ('Pacifico Seguros', 6),
    ('Partners Group', 9),
    ('Pharmakon Advisors', 7),
    ('PIMCO', 10),
    ('Prisma Inmobiliaria', 4),
    ('Prologis / Palantir', 8),
    ('Prudential SAF', 5),
    ('S&T Comunicaciones Integral', 2),
    ('Sabadell', 8),
    ('Sabbi', 6),
    ('Schroders', 10),
    ('Scotia Fondos SAF', 6),
    ('SMART', 3),
    ('State Street Global', 9),
    ('Stepstone', 10),
    ('Sura SAF', 6),
    ('Tyba - Credicorp', 6),
    ('Vanguard', 10),
    ('Verition', 7),
    ('Xtrackers', 7),
    ('Zest Capital', 4)
ON CONFLICT (name) DO NOTHING;

-- Slugs of the rows the seeds above just added (same rule as slugify_name).
UPDATE administrator AS t
SET slugs = CASE WHEN s.slug = '' THEN '[]'::jsonb ELSE jsonb_build_array(s.slug) END
FROM (
    SELECT id, trim(both '-' from regexp_replace(
        normalize_catalog_text(name), '[^a-z0-9]+', '-', 'g'
    )) AS slug
    FROM administrator
) AS s
WHERE t.id = s.id AND t.slugs = '[]'::jsonb;

UPDATE manager AS t
SET slugs = CASE WHEN s.slug = '' THEN '[]'::jsonb ELSE jsonb_build_array(s.slug) END
FROM (
    SELECT id, trim(both '-' from regexp_replace(
        normalize_catalog_text(name), '[^a-z0-9]+', '-', 'g'
    )) AS slug
    FROM manager
) AS s
WHERE t.id = s.id AND t.slugs = '[]'::jsonb;

-- Mirrors migrations/versions/e5f6a1b2c3d4_add_catalog_slugs_trgm_index.py.
-- array_to_string() is STABLE, not IMMUTABLE, so it can't be used directly
-- in an index expression (Postgres error 42P17) — wrap it the same way
-- normalize_catalog_text() wraps unaccent() above.
CREATE OR REPLACE FUNCTION catalog_slugs_text(input_slugs text[])
RETURNS text
LANGUAGE sql
IMMUTABLE
PARALLEL SAFE
AS $$
    SELECT array_to_string(input_slugs, ' ');
$$;

CREATE INDEX IF NOT EXISTS idx_catalog_slugs_trgm
    ON product_catalog USING gin (catalog_slugs_text(slugs) gin_trgm_ops);

-- Portfolio Versioning: Snapshots
CREATE TABLE IF NOT EXISTS portfolio_snapshots (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    product_count INTEGER NOT NULL DEFAULT 0,
    total_amount NUMERIC NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Migration: rename category_summary -> asset_class_summary, rewrite JSONB keys
DO $$ BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name='portfolio_snapshots' AND column_name='category_summary'
  ) AND NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name='portfolio_snapshots' AND column_name='asset_class_summary'
  ) THEN
    ALTER TABLE portfolio_snapshots RENAME COLUMN category_summary TO asset_class_summary;
    UPDATE portfolio_snapshots
    SET asset_class_summary = (
        SELECT jsonb_agg(
            jsonb_build_object('asset_class', elem->>'category', 'percentage', elem->'percentage')
        )
        FROM jsonb_array_elements(asset_class_summary) AS elem
    )
    WHERE asset_class_summary IS NOT NULL AND asset_class_summary != '[]'::jsonb;
  END IF;
END $$;

ALTER TABLE portfolio_snapshots ADD COLUMN IF NOT EXISTS asset_class_summary JSONB DEFAULT '[]';

DO $backfill$ BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name='snapshot_products' AND column_name='product_data' AND data_type='jsonb'
  ) THEN
    EXECUTE $sql$
      UPDATE portfolio_snapshots ps
      SET asset_class_summary = COALESCE(agg.summary, '[]'::jsonb)
      FROM (
          SELECT
              sp.snapshot_id,
              jsonb_agg(
                  jsonb_build_object('asset_class', ac, 'percentage', round(ac_total / NULLIF(ps2.total_amount, 0) * 100, 1))
                  ORDER BY ac_total DESC
              ) AS summary
          FROM (
              SELECT snapshot_id,
                     COALESCE(product_data->>'asset_class', 'otros') AS ac,
                     SUM((product_data->>'amount')::numeric) AS ac_total
              FROM snapshot_products
              GROUP BY snapshot_id, ac
          ) sp
          JOIN portfolio_snapshots ps2 ON ps2.id = sp.snapshot_id
          GROUP BY sp.snapshot_id, ps2.total_amount
      ) agg
      WHERE agg.snapshot_id = ps.id
        AND (ps.asset_class_summary IS NULL OR ps.asset_class_summary = '[]'::jsonb)
    $sql$;
  END IF;
END $backfill$;

CREATE INDEX IF NOT EXISTS idx_snapshots_user_created
    ON portfolio_snapshots (user_id, created_at DESC);

-- Portfolio Versioning: Snapshot Products (materialized state)
CREATE TABLE IF NOT EXISTS snapshot_products (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    snapshot_id UUID NOT NULL REFERENCES portfolio_snapshots(id) ON DELETE CASCADE,
    product_id TEXT NOT NULL,
    product_data JSONB NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_snapshot_products_snapshot
    ON snapshot_products (snapshot_id);

CREATE INDEX IF NOT EXISTS idx_snapshot_products_product_id
    ON snapshot_products (product_id);

-- Portfolio Versioning: Change Log (audit trail)
CREATE TABLE IF NOT EXISTS portfolio_changes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    product_id TEXT,
    operation TEXT NOT NULL CHECK (operation IN ('create', 'update', 'delete')),
    before_state JSONB,
    after_state JSONB,
    source TEXT NOT NULL DEFAULT 'api' CHECK (
        source IN ('agent', 'api', 'admin', 'admin_ficha_import')
    ),
    snapshot_id UUID REFERENCES portfolio_snapshots(id) ON DELETE SET NULL,
    metadata JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_changes_user_created
    ON portfolio_changes (user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_changes_product
    ON portfolio_changes (product_id);

CREATE INDEX IF NOT EXISTS idx_changes_snapshot
    ON portfolio_changes (snapshot_id)
    WHERE snapshot_id IS NOT NULL;

-- Migration: encrypt amount columns (NUMERIC -> TEXT)
DO $$ BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name='products' AND column_name='amount' AND data_type='numeric'
  ) THEN
    ALTER TABLE products ALTER COLUMN amount TYPE TEXT USING amount::text;
    ALTER TABLE products DROP CONSTRAINT IF EXISTS products_amount_positive;
  END IF;
END $$;

DO $$ BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name='portfolio_snapshots' AND column_name='total_amount' AND data_type='numeric'
  ) THEN
    ALTER TABLE portfolio_snapshots ALTER COLUMN total_amount TYPE TEXT USING total_amount::text;
  END IF;
END $$;

-- Migration: encrypt JSONB blobs (JSONB -> TEXT)
DO $$ BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name='snapshot_products' AND column_name='product_data' AND data_type='jsonb'
  ) THEN
    ALTER TABLE snapshot_products ALTER COLUMN product_data TYPE TEXT USING product_data::text;
  END IF;
END $$;

DO $$ BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name='portfolio_changes' AND column_name='before_state' AND data_type='jsonb'
  ) THEN
    ALTER TABLE portfolio_changes ALTER COLUMN before_state TYPE TEXT USING before_state::text;
    ALTER TABLE portfolio_changes ALTER COLUMN after_state TYPE TEXT USING after_state::text;
  END IF;
END $$;

-- Migration: allow 'admin_ficha_import' as a portfolio_changes.source value
-- (`sdd/admin-ficha-patrimonial/spec` — "Confirm creates all products" tags
-- ficha-imported products with this source). Idempotent drop+re-add so it
-- is safe to run against both pre-existing and brand-new databases.
ALTER TABLE portfolio_changes DROP CONSTRAINT IF EXISTS changes_source_check;
ALTER TABLE portfolio_changes ADD CONSTRAINT changes_source_check
    CHECK (source IN ('agent', 'api', 'admin', 'admin_ficha_import'));

-- SharePoint catalog sync: tracks the Microsoft Graph webhook subscription
-- and the last successfully processed file hash (idempotency). Mirrors
-- migrations/versions/881f4c8ef19f_add_webhook_subscriptions.py.
CREATE TABLE IF NOT EXISTS webhook_subscriptions (
    id SERIAL PRIMARY KEY,
    subscription_id VARCHAR(255) NOT NULL UNIQUE,
    client_state VARCHAR(255) NOT NULL,
    expiration TIMESTAMPTZ NOT NULL,
    drive_item_id VARCHAR(255) NOT NULL,
    last_processed_hash VARCHAR(64),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_webhook_subs_expiration
    ON webhook_subscriptions (expiration);

-- ---------------------------------------------------------------------------
-- Normalized product catalog (v3): producto -> producto x serie ->
-- producto x serie x administrador. Distinct from the legacy flat
-- `product_catalog` table above, which is untouched and still in use.
-- NOTE: NUMERIC fee/commission/flow/return columns store FRACTIONS exactly as
-- in the source Excel (0.0384 = 3.84%), not percentages.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS catalog_product (
    id SERIAL PRIMARY KEY,
    code TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    ticker_isin TEXT DEFAULT '',
    manager TEXT DEFAULT '',
    -- asset_class / geographic_focus / underlying: each JSON item is
    -- {name, percentage, slugs}; `slugs` is a server-computed kebab-case array
    -- derived from `name` (documentation only, no DDL).
    asset_class JSONB DEFAULT '[]',
    geographic_focus JSONB DEFAULT '[]',
    underlying JSONB DEFAULT '[]',
    currency TEXT DEFAULT '',
    investment_horizon TEXT DEFAULT '',
    created_at TIMESTAMPTZ DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false,
    deleted_at TIMESTAMPTZ
);

-- Mirrors migrations/versions/a9c1e3f5b7d2_backfill_catalog_allocation_slugs.py.
-- Each JSON item of asset_class/geographic_focus/underlying carries a
-- server-computed kebab-case `slugs` array derived from `name`. The SQL slug
-- mirrors db/catalog_normalized.py `slugify_name`: normalize_catalog_text
-- (lower + unaccent), then non-alphanumeric runs collapse to a single '-',
-- edges trimmed. The backfill below is guarded, so re-applying this schema is a
-- no-op once rows carry slugs.
CREATE OR REPLACE FUNCTION catalog_allocation_with_slugs(items jsonb)
RETURNS jsonb
LANGUAGE sql
IMMUTABLE
AS $$
    SELECT COALESCE(
        jsonb_agg(
            elem || jsonb_build_object(
                'slugs',
                CASE
                    WHEN slug = '' THEN '[]'::jsonb
                    ELSE jsonb_build_array(slug)
                END
            )
            ORDER BY ord
        ),
        '[]'::jsonb
    )
    FROM jsonb_array_elements(items) WITH ORDINALITY AS t(elem, ord),
    LATERAL (
        SELECT trim(both '-' from regexp_replace(
            normalize_catalog_text(COALESCE(elem->>'name', '')),
            '[^a-z0-9]+', '-', 'g'
        )) AS slug
    ) s;
$$;

UPDATE catalog_product
SET asset_class = catalog_allocation_with_slugs(asset_class)
WHERE EXISTS (
    SELECT 1 FROM jsonb_array_elements(asset_class) e WHERE NOT (e ? 'slugs')
);
UPDATE catalog_product
SET geographic_focus = catalog_allocation_with_slugs(geographic_focus)
WHERE EXISTS (
    SELECT 1 FROM jsonb_array_elements(geographic_focus) e WHERE NOT (e ? 'slugs')
);
UPDATE catalog_product
SET underlying = catalog_allocation_with_slugs(underlying)
WHERE EXISTS (
    SELECT 1 FROM jsonb_array_elements(underlying) e WHERE NOT (e ? 'slugs')
);

CREATE TABLE IF NOT EXISTS catalog_product_series (
    id SERIAL PRIMARY KEY,
    product_code TEXT NOT NULL REFERENCES catalog_product(code) ON DELETE CASCADE,
    series TEXT NOT NULL,
    management_fee_ter NUMERIC,
    flows_min NUMERIC,
    flows_max NUMERIC,
    return_min NUMERIC,
    return_max NUMERIC,
    entry_minimum_usd NUMERIC,
    min_permanence_months NUMERIC,
    early_exit TEXT,
    penalty_pct NUMERIC,
    has_insurance BOOLEAN,
    maturity_date DATE,
    created_at TIMESTAMPTZ DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false,
    deleted_at TIMESTAMPTZ,
    UNIQUE (product_code, series)
);

CREATE TABLE IF NOT EXISTS catalog_product_series_admin (
    id SERIAL PRIMARY KEY,
    product_code TEXT NOT NULL,
    series TEXT NOT NULL,
    administrator TEXT NOT NULL,
    custody_fee NUMERIC,
    buy_commission NUMERIC,
    sell_commission NUMERIC,
    billing_currency TEXT DEFAULT '',
    minimum_usd NUMERIC,
    min_commission_usd NUMERIC,
    fixed_sale_cost_usd NUMERIC,
    created_at TIMESTAMPTZ DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false,
    deleted_at TIMESTAMPTZ,
    FOREIGN KEY (product_code, series)
        REFERENCES catalog_product_series(product_code, series) ON DELETE CASCADE,
    UNIQUE (product_code, administrator, series)
);

-- Ficha patrimonial validation workbench (Slice 3a persistence).
CREATE TABLE IF NOT EXISTS ficha (
    id SERIAL PRIMARY KEY,
    user_id UUID REFERENCES users(id),
    client_name TEXT NOT NULL DEFAULT '',
    client_email TEXT NOT NULL DEFAULT '',
    client_phone TEXT NOT NULL DEFAULT '',
    parse_failed BOOLEAN NOT NULL DEFAULT false,
    confirmed BOOLEAN NOT NULL DEFAULT false,
    -- Original uploaded .xlsx, kept so the admin can download it later.
    file_data BYTEA,
    file_name TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ficha_line (
    id SERIAL PRIMARY KEY,
    ficha_id INTEGER NOT NULL REFERENCES ficha(id) ON DELETE CASCADE,
    excel_row INTEGER NOT NULL,
    raw_name TEXT NOT NULL DEFAULT '',
    raw_tipo_activo TEXT NOT NULL DEFAULT '',
    raw_amount DOUBLE PRECISION NOT NULL DEFAULT 0,
    raw_currency TEXT NOT NULL DEFAULT '',
    raw_return_rate TEXT NOT NULL DEFAULT '',
    raw_pertenencia TEXT NOT NULL DEFAULT '',
    mapped_asset_class TEXT,
    normalized_return_rate TEXT NOT NULL DEFAULT '',
    enriched JSONB,
    line_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (line_status IN ('pending', 'approved', 'discarded'))
);

CREATE INDEX IF NOT EXISTS ficha_line_ficha_id_idx ON ficha_line (ficha_id);

-- Change history for the normalized V2 catalog (ficha-catalog-curation).
-- Kept independent of catalog_product (no FK) so the audit survives deletes.
CREATE TABLE IF NOT EXISTS catalog_product_history (
    id SERIAL PRIMARY KEY,
    product_code TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('create', 'update')),
    changed_by UUID REFERENCES users(id),
    source TEXT NOT NULL DEFAULT 'ficha',
    changes JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS catalog_product_history_code_idx
    ON catalog_product_history (product_code);

-- Soft delete (migrations/versions/b9d4f6a8c2e1_add_soft_delete_to_normalized_catalog.py).
-- Idempotent so a database built before the columns existed gets them too.
ALTER TABLE catalog_product ADD COLUMN IF NOT EXISTS is_deleted BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE catalog_product ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;
ALTER TABLE catalog_product_series ADD COLUMN IF NOT EXISTS is_deleted BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE catalog_product_series ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;
ALTER TABLE catalog_product_series_admin ADD COLUMN IF NOT EXISTS is_deleted BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE catalog_product_series_admin ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;

-- Series / administrator fields of sheets 2 and 3 of the workbook, added by
-- migrations/versions/4ee7302ac66b_add_card_section_fields_to_catalog.py (the
-- boba-fett-mcp 3-section cards read them). Mirrored here with the same names and types.
-- Nullable, no default: NULL is "not informed". `penalty_pct` is a fraction (0.236 = 23.6 %).
ALTER TABLE catalog_product_series ADD COLUMN IF NOT EXISTS entry_minimum_usd NUMERIC;
ALTER TABLE catalog_product_series ADD COLUMN IF NOT EXISTS min_permanence_months NUMERIC;
ALTER TABLE catalog_product_series ADD COLUMN IF NOT EXISTS early_exit TEXT;
ALTER TABLE catalog_product_series ADD COLUMN IF NOT EXISTS penalty_pct NUMERIC;
ALTER TABLE catalog_product_series ADD COLUMN IF NOT EXISTS has_insurance BOOLEAN;
ALTER TABLE catalog_product_series ADD COLUMN IF NOT EXISTS maturity_date DATE;
ALTER TABLE catalog_product_series_admin ADD COLUMN IF NOT EXISTS fixed_sale_cost_usd NUMERIC;

-- ---------------------------------------------------------------------------
-- Normalized catalog SharePoint sync: hash of the last workbook applied, so an
-- unchanged file is skipped. One row only (id is always 1). Separate from
-- webhook_subscriptions.last_processed_hash, which tracks the file of the
-- legacy `product_catalog` sync.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS normalized_sync_state (
    id SMALLINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    last_processed_hash VARCHAR(64),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- Change history of the normalized catalog sync: one row per create, update,
-- delete or restore that a sync run applied (migrations/versions/
-- c4e8a1b7d205_add_normalized_sync_event.py). Append only and independent of the
-- catalog tables (no FK), so it survives any delete. `trigger` says what started
-- the run; 'web' is reserved for a future write path. Separate from
-- catalog_product_history, which belongs to the ficha curation.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS normalized_sync_event (
    id BIGSERIAL PRIMARY KEY,
    run_id UUID NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    trigger TEXT NOT NULL
        CHECK (trigger IN ('webhook', 'scheduler', 'lifecycle', 'manual', 'web')),
    action TEXT NOT NULL
        CHECK (action IN ('create', 'update', 'delete', 'restore')),
    level TEXT NOT NULL CHECK (level IN ('product', 'series', 'admin')),
    product_code TEXT NOT NULL,
    series TEXT,
    administrator TEXT,
    changes JSONB NOT NULL DEFAULT '[]'
);

CREATE INDEX IF NOT EXISTS normalized_sync_event_product_idx
    ON normalized_sync_event (product_code, occurred_at DESC);
CREATE INDEX IF NOT EXISTS normalized_sync_event_occurred_idx
    ON normalized_sync_event (occurred_at);

-- Who saved the workbook that the run read (migrations/versions/
-- a7d3b9e2c481_add_changed_by_to_normalized_sync_event.py): the corporate email in
-- lower case, the marker 'unknown' when the author of a SharePoint run could not
-- be determined, or NULL when there is no data (rows from before this column and
-- runs started from a local file). A separate statement so databases that already
-- have the table get the column too.
ALTER TABLE normalized_sync_event ADD COLUMN IF NOT EXISTS changed_by TEXT;

-- ---------------------------------------------------------------------------
-- Rows of the workbook that the normalized catalog sync could not apply
-- (migrations/versions/d2f6a8c1b937_add_normalized_sync_issue.py): a skipped row (a
-- number column with text, a blank required cell, a repeated key) or a row whose
-- product or series parent was not found. One issue per row, kept until the
-- workbook is fixed, so it is a condition that lasts and not an event of one run.
-- `problems` lists the row's bad cells as of the last run; the issue is resolved
-- (not deleted) when a run no longer finds the row among the unread ones.
-- `first_seen_by` and `resolved_by` hold who saved the workbook at those moments.
-- No FK, so it survives any delete.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS normalized_sync_issue (
    id BIGSERIAL PRIMARY KEY,
    sheet TEXT NOT NULL,
    level TEXT NOT NULL CHECK (level IN ('product', 'series', 'admin')),
    row_key TEXT NOT NULL,
    product_code TEXT,
    series TEXT,
    administrator TEXT,
    row_number INTEGER NOT NULL,
    problems JSONB NOT NULL,
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved_at TIMESTAMPTZ,
    first_seen_by TEXT,
    resolved_by TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS normalized_sync_issue_open_idx
    ON normalized_sync_issue (sheet, row_key) WHERE resolved_at IS NULL;
CREATE INDEX IF NOT EXISTS normalized_sync_issue_seen_idx
    ON normalized_sync_issue (first_seen_at);
CREATE INDEX IF NOT EXISTS normalized_sync_issue_resolved_idx
    ON normalized_sync_issue (resolved_at);

-- ---------------------------------------------------------------------------
-- Properties section, fed from the sheet `6. Propiedades` of the SharePoint
-- workbook (migrations/versions/b6e1c9f3a874_add_property_holding.py). One row per
-- (code, client), the grain of the sheet: a property owned by two clients has two
-- rows and the API groups them by code. Number columns are nullable (a blank cell
-- or a `-` is stored as NULL). A row that leaves the sheet is soft deleted
-- (is_deleted) and restored if it comes back. No FK to any other table: nothing of
-- the catalog changes.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS property_holding (
    id SERIAL PRIMARY KEY,
    code TEXT NOT NULL,
    client TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    manager TEXT DEFAULT '',
    administrator TEXT DEFAULT '',
    asset_class JSONB DEFAULT '[]',
    geographic_focus JSONB DEFAULT '[]',
    underlying JSONB DEFAULT '[]',
    currency TEXT DEFAULT '',
    investment_horizon TEXT DEFAULT '',
    usage TEXT DEFAULT '',
    flows_min NUMERIC,
    flows_max NUMERIC,
    return_min NUMERIC,
    return_max NUMERIC,
    ownership_pct NUMERIC,
    estimated_value_usd NUMERIC,
    monthly_rent_usd NUMERIC,
    is_deleted BOOLEAN NOT NULL DEFAULT false,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (code, client)
);

-- Hash of the last properties workbook applied, so an unchanged file is skipped.
-- One row only (id is always 1), separate from normalized_sync_state.
CREATE TABLE IF NOT EXISTS properties_sync_state (
    id SMALLINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    last_processed_hash VARCHAR(64),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
