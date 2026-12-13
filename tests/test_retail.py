import csv
from datetime import date
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'python'))
from retail import connect, initialize, register_sale


DAY = date(2026, 11, 25)


class CheckoutTests(unittest.TestCase):
    def database(self, path=':memory:'):
        db = connect(path)
        self.addCleanup(db.close)
        initialize(db)
        return db

    def test_shared_vectors(self):
        with (ROOT / 'tests' / 'cases.tsv').open(encoding='utf-8', newline='') as f:
            cases = list(csv.DictReader(f, delimiter='\t'))
        for case in cases:
            with self.subTest(id=case['id']):
                db = self.database()
                before = db.execute('SELECT id, remaining FROM lot ORDER BY id').fetchall()
                items = [(code, int(qty)) for code, qty in
                         (token.split(':') for token in case['basket'].split(',')
                          if token != '-')]
                params = (db, case['id'], case['store'],
                          date.fromisoformat(case['day']), items)
                if case['total_kop'] == '-':
                    with self.assertRaises(ValueError) as err:
                        register_sale(*params)
                    self.assertEqual(str(err.exception), case['expected'])
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM sale').fetchone(), (0,))
                    self.assertEqual(
                        db.execute('SELECT id, remaining FROM lot ORDER BY id').fetchall(),
                        before
                    )
                else:
                    lines, total = register_sale(*params)
                    self.assertEqual(','.join(f'{lot}:{qty}' for lot, qty, _ in lines),
                                     case['expected'])
                    self.assertEqual(total, int(case['total_kop']))
                    self.assertEqual(db.execute('SELECT total_kop FROM sale_total').fetchone(),
                                     (total,))
                    changes = {lot: qty for lot, qty, _ in lines}
                    self.assertEqual(
                        db.execute('SELECT id, remaining FROM lot ORDER BY id').fetchall(),
                        [(lot, n - changes.get(lot, 0)) for lot, n in before]
                    )
                print(case['id'], 'OK')

    def test_P16_duplicate_is_not_charged_again(self):
        db = self.database()
        register_sale(db, 'R', 'N1', DAY, [('MILK', 3)])
        with self.assertRaisesRegex(ValueError, '^DUPLICATE_SALE$'):
            register_sale(db, 'R', 'N1', DAY, [('MILK', 1)])
        self.assertEqual(db.execute('SELECT remaining FROM lot WHERE id="M02"').fetchone(),
                         (5,))

    def test_P17_price_snapshot(self):
        db = self.database()
        register_sale(db, 'R', 'N1', DAY, [('MILK', 1)])
        db.execute("UPDATE assortment SET price_kop = 9990 WHERE product_code = 'MILK'")
        self.assertEqual(db.execute('SELECT total_kop FROM sale_total').fetchone(), (8990,))
        self.assertEqual(register_sale(db, 'R2', 'N1', DAY, [('MILK', 1)])[1], 9990)

    def test_P18_rolls_back_write_error(self):
        db = self.database()
        db.executescript("""
            CREATE TRIGGER simulated_fault BEFORE INSERT ON sale_line
            WHEN NEW.lot_id = 'M02' BEGIN SELECT RAISE(ABORT, 'fault'); END;
        """)
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'fault'):
            register_sale(db, 'R', 'N1', DAY, [('MILK', 7)])
        self.assertEqual(db.execute('SELECT COUNT(*) FROM sale').fetchone(), (0,))
        self.assertEqual(db.execute('SELECT COUNT(*) FROM sale_line').fetchone(), (0,))
        self.assertEqual(db.execute(
            'SELECT remaining FROM lot WHERE id IN ("M01","M02") ORDER BY id'
        ).fetchall(), [(3,), (5,)])

    def test_P19_constraints(self):
        db = self.database()
        db.execute("INSERT INTO sale VALUES ('R','N1','2026-11-25')")
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute("INSERT INTO sale_line VALUES ('R','M90','N1',1,9190)")
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute("UPDATE lot SET remaining=-1 WHERE id='M01'")
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute("UPDATE lot SET valid_through='2026-11-31' WHERE id='M01'")
        self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_P20_second_writer_rechecks_available_stock(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / 'retail.sqlite'
            writer = connect(path)
            other = connect(path)
            try:
                initialize(writer)
                writer.execute('BEGIN IMMEDIATE')
                other.execute('PRAGMA busy_timeout = 0')
                with self.assertRaisesRegex(sqlite3.OperationalError, 'locked'):
                    register_sale(other, 'B', 'N1', DAY, [('MILK', 12)])
                writer.execute('ROLLBACK')
                register_sale(writer, 'A', 'N1', DAY, [('MILK', 12)])
                with self.assertRaisesRegex(ValueError, '^INSUFFICIENT_STOCK$'):
                    register_sale(other, 'B', 'N1', DAY, [('MILK', 12)])
            finally:
                other.close()
                writer.close()


if __name__ == '__main__':
    unittest.main(verbosity=2)