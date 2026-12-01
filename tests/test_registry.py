import gzip
import json
from pathlib import Path
import tempfile
import unittest

from argus.registry import parse_constituents, parse_upstox_master, reconcile


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.time = '2026-12-02T10:00:00+05:30'

    def snapshots(self, rows, master):
        csv_path = self.path / 'constituents.csv'
        csv_path.write_text('Company Name,Industry,Symbol,Series,ISIN Code\n' + rows, encoding='utf-8')
        master_path = self.path / 'master.json.gz'
        master_path.write_bytes(gzip.compress(json.dumps(master).encode()))
        c = parse_constituents(csv_path, 'fixture:constituents', self.time, 'SYNTHETIC')
        p = parse_upstox_master(master_path, 'fixture:upstox', self.time, 'SYNTHETIC')
        return c, p

    def test_all_reconciliation_states_and_symbol_evidence(self):
        rows = ('Alpha,Industrial,ALPHA,EQ,IN0000000001\n'
                'Beta,Tech,BETA,EQ,IN0000000002\n'
                'Gamma,Bank,GAMMA,EQ,IN0000000003\n'
                'Delta,Tech,DELTA,EQ,IN0000000004\n'
                'Epsilon,Tech,EPS,EQ,\n')
        def item(isin, key, exchange='NSE', segment='NSE_EQ', typ='EQ', symbol='OTHER'):
            return dict(isin=isin, instrument_key=key, exchange=exchange, segment=segment,
                        instrument_type=typ, trading_symbol=symbol, name='Example')
        master = [item('IN0000000001', 'NSE_EQ|1'), item('IN0000000003', 'NSE_EQ|3a'),
                  item('IN0000000003', 'NSE_EQ|3b'), item('IN0000000004', 'BSE_EQ|4', 'BSE', 'BSE_EQ')]
        c, p = self.snapshots(rows, master)
        result = reconcile(c, p)
        self.assertEqual(result['counts'], {'MATCHED': 1, 'UNMATCHED': 1, 'AMBIGUOUS': 1, 'INELIGIBLE': 1, 'INVALID': 1})
        self.assertEqual(result['records'][0]['provider_instrument_key'], 'NSE_EQ|1')
        self.assertFalse(result['records'][0]['symbol_matches'])
        self.assertEqual(c['provenance']['retrieved_at'], '2026-12-02T04:30:00Z')
        self.assertEqual(len(c['provenance']['sha256']), 64)

    def test_duplicate_constituents_and_duplicate_keys_invalid(self):
        rows = 'Alpha,X,A,EQ,IN0000000001\nAlpha,X,A,EQ,IN0000000001\n'
        c, p = self.snapshots(rows, [])
        self.assertEqual(reconcile(c, p)['counts']['INVALID'], 2)
        rows = 'Alpha,X,A,EQ,IN0000000001\n'
        record = dict(isin='IN0000000001', instrument_key='NSE_EQ|1', exchange='NSE', segment='NSE_EQ', instrument_type='EQ')
        c, p = self.snapshots(rows, [record, record])
        self.assertEqual(reconcile(c, p)['counts']['AMBIGUOUS'], 1)

    def test_exchange_and_type_mismatch_never_match(self):
        rows = 'Alpha,X,A,EQ,IN0000000001\n'
        master = [dict(isin='IN0000000001', instrument_key='NSE_FO|1', exchange='NSE', segment='NSE_FO', instrument_type='FUT')]
        c, p = self.snapshots(rows, master)
        self.assertEqual(reconcile(c, p)['counts']['INELIGIBLE'], 1)

    def test_duplicate_symbols_do_not_merge_distinct_isins(self):
        rows = 'Alpha,X,DUP,EQ,IN0000000001\nBeta,X,DUP,EQ,IN0000000002\n'
        master = [dict(isin=f'IN000000000{i}', instrument_key=f'NSE_EQ|{i}', exchange='NSE',
                       segment='NSE_EQ', instrument_type='EQ', trading_symbol='DUP') for i in (1, 2)]
        c, p = self.snapshots(rows, master)
        result = reconcile(c, p)
        self.assertEqual(result['counts']['MATCHED'], 2)
        self.assertEqual([r['provider_instrument_key'] for r in result['records']], ['NSE_EQ|1', 'NSE_EQ|2'])

    def test_invalid_headers_time_and_source(self):
        f = self.path / 'bad.csv'
        f.write_text('Symbol\nA\n')
        with self.assertRaisesRegex(ValueError, 'missing constituent CSV headers'):
            parse_constituents(f, 'fixture', self.time, 'SYNTHETIC')
        with self.assertRaisesRegex(ValueError, 'timezone'):
            parse_constituents(f, 'fixture', '2026-12-02T10:00:00', 'SYNTHETIC')
        with self.assertRaisesRegex(ValueError, 'credentials'):
            parse_constituents(f, 'https://example.com/?token=secret', self.time, 'AUTHENTIC')

    def test_modes_must_match(self):
        c, p = self.snapshots('Alpha,X,A,EQ,IN0000000001\n', [])
        p['provenance']['mode'] = 'AUTHENTIC'
        with self.assertRaisesRegex(ValueError, 'cannot mix'):
            reconcile(c, p)


if __name__ == '__main__':
    unittest.main()
