"""Finite counterexample checks for corpus propositions; not formal verification."""
import math
import unittest

from proof_learning.curriculum import ITEMS, TOPICS


def divides(d, n):
    return n == 0 if d == 0 else n % d == 0


class CurriculumTests(unittest.TestCase):
    def test_corpus_has_unique_ids_and_complete_private_material(self):
        self.assertEqual(len({i.id for i in ITEMS}), 12)
        for topic in TOPICS:
            self.assertEqual(sum(i.topic == topic for i in ITEMS), 3)
        for item in ITEMS:
            self.assertEqual(len(item.hints), 3)
            self.assertTrue(item.solution)
            self.assertNotIn("solution", item.public())

    def test_divisibility_propositions_include_zero_and_negative_edges(self):
        for a in range(-8, 9):
            for b in range(-8, 9):
                for c in range(-8, 9):
                    if divides(a, b) and divides(b, c):
                        self.assertTrue(divides(a, c))
                    if divides(a, b) and divides(a, c):
                        self.assertTrue(divides(a, 3*b-2*c))
                    if c and divides(a*c, b*c):
                        self.assertTrue(divides(a, b))

    def test_gcd_and_bezout_propositions_on_small_integers(self):
        for a in range(-12, 13):
            self.assertEqual(math.gcd(a, a+1), 1)
            self.assertEqual(math.gcd(a, a+2) == 1, a % 2 != 0)
            for b in range(-12, 13):
                if a or b:
                    self.assertEqual(math.gcd(a+b, b), math.gcd(a,b))
                    for x in range(-3, 4):
                        for y in range(-3, 4):
                            self.assertTrue(divides(math.gcd(a,b), a*x+b*y))
                if math.gcd(a,b) == 1:
                    self.assertEqual(math.gcd(a,b*b), 1)
                    for c in range(-8, 9):
                        if math.gcd(a,c) == 1:
                            self.assertEqual(math.gcd(a,b*c), 1)
                        if divides(a,b*c):
                            self.assertTrue(divides(a,c))

    def test_euclid_applications_and_required_counterexamples(self):
        for a in range(1,12):
            for b in range(1,12):
                for n in range(-30,31):
                    if math.gcd(a,b)==1 and divides(a,n) and divides(b,n):
                        self.assertTrue(divides(a*b,n))
        for p in (2,3,5,7,11,13,17,19):
            for n in range(-40,41):
                if divides(p,n*n):
                    self.assertTrue(divides(p,n))
        self.assertTrue(divides(4,2*2))
        self.assertFalse(divides(4,2))
        self.assertTrue(divides(2*0,1*0))
        self.assertFalse(divides(2,1))


if __name__ == "__main__":
    unittest.main()
