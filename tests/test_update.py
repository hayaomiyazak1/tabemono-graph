import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parents[1]/"scripts"))
from update import metrics,merge,validate

def example(points,frequency="monthly"):
    return dict(id="a",name="キャベツ",category="野菜",mode="retail",region="全国",
                unit="円/kg",source="demo",frequency=frequency,qualifier="サンプル",points=points)

class UpdateTests(unittest.TestCase):
    def test_five_years(self):
        values = [[f"{n}-11-01",100] for n in range(2020,2025)] + [["2025-10-01",95],["2025-11-01",120]]
        outcome=metrics(example(values))
        self.assertEqual(outcome["yoy"],20)
        self.assertEqual(outcome["normal"],20)
        self.assertEqual(outcome["normalPrice"],100)
        self.assertEqual(outcome["previousDate"],"2025-10-01")
        self.assertEqual(outcome["min"],95)
    def test_missing_reference_and_official(self):
        self.assertIsNone(metrics(example([["2025-11-01",120]]))["normal"])
        outcome=metrics(example([["2025-11-01",120,150,100]],"weekly"))
        self.assertEqual(outcome["normal"],-20)
        self.assertEqual(outcome["yoy"],20)
    def test_unique_and_revisions(self):
        past=example([["2025-10-01",100],["2025-11-01",120]])
        new=example([["2025-11-01",115],["2025-12-01",110]])
        self.assertEqual(len(merge(past,new)["points"]),3)
        self.assertEqual(merge(past,new)["points"][1][1],115)
        with self.assertRaises(ValueError):
            merge(past,{**new,"unit":"円/10kg"})
    def test_validate(self):
        source={"id":"demo","url":"https://example.org/"}
        self.assertEqual(validate([example([["2025-11-01",120]])],source),{"a"})
        for d,v in [("2025-11-01",0),("2100-01-01",120),("2025-11-01",1e9)]:
            with self.assertRaises(ValueError): validate([example([[d,v]])],source)
        with self.assertRaises(ValueError): validate([example([["2025-11-01",120],["2025-11-01",110]])],source)

if __name__=="__main__":
    unittest.main()
