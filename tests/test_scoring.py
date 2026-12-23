import unittest
from monitor import scoring as s

class CrossTests(unittest.TestCase):
    def test_background_retained_without_new_impulse(self):
        for f in (-3,-2,-1,0,1,2,3):
            self.assertEqual(s.cross(f,0,0),(f,"BACKGROUND_ONLY","DERIVED"))
    def test_same_direction_requires_coherent_strength(self):
        self.assertEqual(s.cross(1,1,2),(2,"ALIGNED","VALID"))
        self.assertEqual(s.cross(2,1,2),(2,"ALIGNED","VALID"))
        self.assertEqual(s.cross(1,1,3),(None,"ALIGNED","INCONSISTENT"))
    def test_opposition_dominance_and_residual(self):
        self.assertEqual(s.cross(3,-1,2),(2,"BACKGROUND_DOMINATES","VALID"))
        self.assertEqual(s.cross(1,-3,-1),(-1,"DAILY_DOMINATES","VALID"))
        self.assertEqual(s.cross(2,-2,-1),(0,"BALANCED_OPPOSITION","DERIVED"))
        self.assertEqual(s.cross(3,-2,-1),(None,"BACKGROUND_DOMINATES","INCONSISTENT"))
        self.assertEqual(s.cross(-3,1,-3),(None,"BACKGROUND_DOMINATES","INCONSISTENT"))
    def test_unknown_not_filled(self):
        self.assertEqual(s.cross(None,-3,-3),(None,"UNRESOLVED","UNRESOLVED"))
        self.assertEqual(s.cross(3,-1,None),(None,"BACKGROUND_DOMINATES","UNRESOLVED"))
    def test_decisive_distinct_from_known_balance(self):
        score={"net":-.0316,"unknown_bound":.0455}
        self.assertEqual(s.known_direction(score),"DOWN")
        self.assertEqual(s.decisive(score),"NO_DATA")
        self.assertEqual(s.decisive({"net":.03,"unknown_bound":.01}),"UP")
        self.assertEqual(s.decisive({"net":0,"unknown_bound":0}),"NEUTRAL")

if __name__=="__main__":unittest.main()
