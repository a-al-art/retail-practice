"""Procedural sale planning and SQLite persistence for the retail prototype."""

import argparse
from contextlib import closing
from datetime import date
from pathlib import Path
import sqlite3

DATABASE = Path(__file__).resolve().parents[1] / 'database'
MAX_QUANTITY = 10_000
MAX_CODES = 100


def basket_totals(items):
    """Merge repeated product codes, preserving their first occurrence."""
    totals = {}
    for code, quantity in items:
        if not code or type(quantity) is not int or quantity <= 0:
            raise ValueError('INVALID_BASKET')
        totals[code] = totals.get(code, 0) + quantity
        if totals[code] > MAX_QUANTITY or len(totals) > MAX_CODES:
            raise ValueError('INVALID_BASKET')
    if not totals:
        raise ValueError('INVALID_BASKET')
    return totals


def allocate_fefo(lots, need):
    """Consume the requested quantity from preordered eligible lots."""
    result = []
    for lot_id, remaining in lots:
        taken = min(need, remaining)
        result.append((lot_id, taken))
        need -= taken
        if need == 0:
            return result
    raise ValueError('INSUFFICIENT_STOCK')


def connect(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=5)
    db.execute('PRAGMA foreign_keys = ON')
    return db


def initialize(db):
    for filename in ('schema.sql', 'seed.sql'):
        db.executescript((DATABASE / filename).read_text(encoding='utf-8'))


def plan_sale(db, store_id, sold_on, totals):
    result = []
    for code, need in totals.items():
        price = db.execute(
            'SELECT price_kop FROM assortment '
            'WHERE store_id = ? AND product_code = ?', (store_id, code)
        ).fetchone()
        if price is None:
            raise ValueError('UNKNOWN_PRODUCT')
        lots = db.execute(
            'SELECT id, remaining FROM lot '
            'WHERE store_id = ? AND product_code = ? AND received_on <= ? '
            'AND valid_through >= ? AND remaining > 0 '
            'ORDER BY valid_through, id', (store_id, code, sold_on, sold_on)
        )
        result.extend((lot, qty, price[0])
                      for lot, qty in allocate_fefo(lots, need))
    return result


def register_sale(db, sale_id, store_id, sold_on, items):
    if not sale_id or not store_id or not isinstance(sold_on, date):
        raise ValueError('INVALID_SALE')
    totals = basket_totals(items)
    db.execute('BEGIN IMMEDIATE')
    try:
        if db.execute('SELECT 1 FROM sale WHERE id = ?', (sale_id,)).fetchone():
            raise ValueError('DUPLICATE_SALE')
        if not db.execute('SELECT 1 FROM store WHERE id = ?', (store_id,)).fetchone():
            raise ValueError('UNKNOWN_STORE')
        day = sold_on.isoformat()
        plan = plan_sale(db, store_id, day, totals)
        db.execute('INSERT INTO sale VALUES (?, ?, ?)', (sale_id, store_id, day))
        for lot_id, qty, price in plan:
            updated = db.execute(
                'UPDATE lot SET remaining = remaining - ? '
                'WHERE id = ? AND remaining >= ?', (qty, lot_id, qty)
            )
            if updated.rowcount != 1:
                raise ValueError('INSUFFICIENT_STOCK')
            db.execute(
                'INSERT INTO sale_line VALUES (?, ?, ?, ?, ?)',
                (sale_id, lot_id, store_id, qty, price)
            )
        total = sum(qty * price for _, qty, price in plan)
        db.execute('COMMIT')
    except BaseException:
        db.execute('ROLLBACK')
        raise
    return plan, total


def parse_item(spec):
    code, sep, number = spec.partition(':')
    if not sep:
        raise argparse.ArgumentTypeError('use CODE:QTY')
    try:
        return code, int(number)
    except ValueError as exc:
        raise argparse.ArgumentTypeError('QTY must be an integer') from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', default='retail.sqlite')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('init')
    sell = commands.add_parser('sell')
    sell.add_argument('sale')
    sell.add_argument('store')
    sell.add_argument('day', type=date.fromisoformat)
    sell.add_argument('items', type=parse_item, nargs='+')
    args = parser.parse_args()
    with closing(connect(args.db)) as db:
        try:
            if args.command == 'init':
                initialize(db)
                print('READY')
            else:
                plan, total = register_sale(
                    db, args.sale, args.store, args.day, args.items
                )
                print(' '.join(f'{lot}:{qty}@{price}' for lot, qty, price in plan))
                print(f'TOTAL_KOP={total}')
        except (ValueError, sqlite3.Error) as exc:
            parser.exit(2, f'{exc}\n')


if __name__ == '__main__':
    main()