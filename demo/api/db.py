"""Database access for the demo shop."""

import os

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

MAX_ORDERS_KEPT = 200

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id    int PRIMARY KEY,
    name  text NOT NULL,
    price_cents int NOT NULL
);
CREATE TABLE IF NOT EXISTS orders (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    product_id int NOT NULL REFERENCES products(id),
    quantity   int NOT NULL CHECK (quantity BETWEEN 1 AND 10),
    created_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO products VALUES (1, 'Coffee', 350), (2, 'Tea', 250), (3, 'Cookie', 200)
ON CONFLICT (id) DO NOTHING;
"""

# open=False: importing this file never touches the network.
pool = ConnectionPool(
    os.environ.get("DATABASE_URL", ""),
    min_size=1,
    max_size=5,
    timeout=3,
    open=False,
    kwargs={"row_factory": dict_row, "connect_timeout": 3},
    check=ConnectionPool.check_connection,
)

_schema_ready = False


def check() -> None:
    """Raise if the database can't answer. Creates the tables the first time."""
    global _schema_ready
    with pool.connection() as conn:
        if not _schema_ready:
            # The lock stops two starting Pods from creating the tables at once.
            conn.execute("SELECT pg_advisory_xact_lock(1)")
            conn.execute(SCHEMA)
        else:
            conn.execute("SELECT 1")
    _schema_ready = True


def products() -> list[dict]:
    with pool.connection() as conn:
        return conn.execute("SELECT id, name, price_cents FROM products ORDER BY id").fetchall()


def orders() -> list[dict]:
    with pool.connection() as conn:
        return conn.execute(
            """SELECT o.id, p.name AS product, o.quantity, o.created_at
               FROM orders o JOIN products p ON p.id = o.product_id
               ORDER BY o.id DESC LIMIT 20"""
        ).fetchall()


def add_order(product_id: int, quantity: int) -> int | None:
    """Return the new order id, or None if the product does not exist."""
    with pool.connection() as conn:
        row = conn.execute(
            """INSERT INTO orders (product_id, quantity)
               SELECT id, %s FROM products WHERE id = %s RETURNING id""",
            (quantity, product_id),
        ).fetchone()
        # The page is public, so old orders are removed and the table stays small.
        conn.execute(
            "DELETE FROM orders WHERE id <= (SELECT max(id) FROM orders) - %s",
            (MAX_ORDERS_KEPT,),
        )
        return row["id"] if row else None
