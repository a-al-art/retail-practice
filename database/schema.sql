PRAGMA foreign_keys = ON;

CREATE TABLE store (
    id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL
) STRICT;

CREATE TABLE product (
    code TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL
) STRICT;

CREATE TABLE assortment (
    store_id TEXT NOT NULL REFERENCES store(id),
    product_code TEXT NOT NULL REFERENCES product(code),
    price_kop INTEGER NOT NULL CHECK (price_kop BETWEEN 1 AND 10000000),
    PRIMARY KEY (store_id, product_code)
) STRICT;

CREATE TABLE lot (
    id TEXT PRIMARY KEY NOT NULL,
    store_id TEXT NOT NULL,
    product_code TEXT NOT NULL,
    received_on TEXT NOT NULL CHECK (date(received_on, '+0 days') IS received_on),
    valid_through TEXT NOT NULL CHECK (date(valid_through, '+0 days') IS valid_through),
    remaining INTEGER NOT NULL CHECK (remaining BETWEEN 0 AND 1000000),
    CHECK (valid_through >= received_on),
    FOREIGN KEY (store_id, product_code) REFERENCES assortment(store_id, product_code),
    UNIQUE (id, store_id)
) STRICT;

CREATE TABLE sale (
    id TEXT PRIMARY KEY NOT NULL,
    store_id TEXT NOT NULL REFERENCES store(id),
    sold_on TEXT NOT NULL CHECK (date(sold_on, '+0 days') IS sold_on),
    UNIQUE (id, store_id)
) STRICT;

CREATE TABLE sale_line (
    sale_id TEXT NOT NULL,
    lot_id TEXT NOT NULL,
    store_id TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity BETWEEN 1 AND 10000),
    unit_price_kop INTEGER NOT NULL CHECK (unit_price_kop BETWEEN 1 AND 10000000),
    PRIMARY KEY (sale_id, lot_id),
    FOREIGN KEY (sale_id, store_id) REFERENCES sale(id, store_id),
    FOREIGN KEY (lot_id, store_id) REFERENCES lot(id, store_id)
) STRICT;

CREATE INDEX lot_fefo ON lot (store_id, product_code, valid_through, id);
CREATE INDEX sale_store_day ON sale (store_id, sold_on);
CREATE INDEX sale_line_lot ON sale_line (lot_id);

CREATE VIEW sale_total AS
SELECT sale.id, sale.store_id, sale.sold_on,
       SUM(sale_line.quantity * sale_line.unit_price_kop) AS total_kop
FROM sale
JOIN sale_line ON sale_line.sale_id = sale.id
GROUP BY sale.id, sale.store_id, sale.sold_on;