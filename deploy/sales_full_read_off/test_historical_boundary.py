import hashlib,unittest
from historical_boundary import parse,build,COUNTS
def digest(b):return hashlib.sha256(b).hexdigest()
def evidence(change=None):
    rows=[]
    for i,(name,count) in enumerate(COUNTS.items()):
        h=digest(name.encode())
        if change==name:h=digest(b"changed")
        rows.append(f"PROTECTED|{name}|{count}|{h}")
    return ("BEGIN\n"+"\n".join(rows)+"\nROLLBACK\n").encode()
class HistoricalBoundary(unittest.TestCase):
    def test_exact_parity_cutoff_no_publication(self):
        a=evidence();p=build(a,a,digest(a),digest(a),"fixture-only-review")
        self.assertEqual(p["certified_through"],"2026-12-29")
        self.assertEqual(p["protected_groups"],7)
        self.assertFalse(p["proves_every_day_complete"]);self.assertFalse(p["fresh_current_qualified"]);self.assertFalse(p["publication_allowed"])
    def test_mismatch_and_duplicate_rejected(self):
        a=evidence();b=evidence("sales_records_protected")
        with self.assertRaises(RuntimeError):build(a,b,digest(a),digest(b),"fixture-only-review")
        with self.assertRaises(RuntimeError):parse(a+next(x for x in a.splitlines() if x.startswith(b"PROTECTED"))+b"\n")
        with self.assertRaises(RuntimeError):build(a,a,"0"*64,digest(a),"fixture-only-review")
if __name__=="__main__":unittest.main()
