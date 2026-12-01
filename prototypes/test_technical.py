import unittest
from technical import SMA, crossover, rvol


class TechnicalTests(unittest.TestCase):
    def test_rolling_matches_independent_sums(self):
        data = [10, 11, 8, 12, 12, 14, 7]
        for n in (1, 3, 5, 8):
            sma = SMA(n)
            actual = [sma.push(x) for x in data]
            expected = [sum(data[i-n+1:i+1])/n if i+1 >= n else None for i in range(len(data))]
            self.assertEqual(actual, expected)

    def test_crossovers_and_equalities(self):
        self.assertEqual(crossover((1, 1), (2, 1)), 'bullish')
        self.assertEqual(crossover((1, 1), (0, 1)), 'bearish')
        self.assertIsNone(crossover((2, 1), (3, 1)))
        self.assertIsNone(crossover((0, 1), (1, 1)))
        self.assertIsNone(crossover((None, 1), (2, 1)))

    def test_volume(self):
        self.assertEqual(rvol(30, [10]*20), (3.0, 'confirmed'))
        self.assertEqual(rvol(10, [10]*20), (1.0, 'unconfirmed'))
        self.assertEqual(rvol(1, [0]*20), (None, 'unavailable'))
        self.assertEqual(rvol(None, [10]*20), (None, 'unavailable'))
        self.assertEqual(rvol(10, [10]*19), (None, 'unavailable'))


if __name__ == '__main__':
    unittest.main()
