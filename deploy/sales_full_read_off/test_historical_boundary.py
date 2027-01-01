import hashlib,unittest
from historical_boundary import parse,build,COUNTS,FOCUS
def digest(b):return hashlib.sha256(b).hexdigest()
def evidence(change=None):
    rows=[]
    for name,count in COUNTS.items():
        h=digest(name.encode())
        if change==name:h=digest(b"changed")
        rows.append(f"PROTECTED|{name}|{count}|{h}")
    return ("BEGIN\n"+"\n".join(rows)+"\nROLLBACK\n").encode()
def focus(change=None):
    rows=[]
    for name in sorted(FOCUS):
        h=digest(name.encode())
        if change==name:h=digest(b"changed")
        rows.append(f"public|{name}|r|5|{h}")
    return ("FINGERPRINT_OK|schemas=9|hold=0\n"+"\n".join(rows)+"\n").encode()
def proof(a,b,f,g):
    return build(a,b,digest(a),digest(b),"fixture-only-review",f,g,digest(f),digest(g))
class HistoricalBoundary(unittest.TestCase):
    def test_exact_parity_cutoff_no_publication(self):
        a=evidence();f=focus();p=proof(a,a,f,f)
        self.assertEqual(p["certified_through"],"2026-12-29")
        self.assertEqual(p["protected_groups"],7);self.assertEqual(p["configuration_plan_groups"],5)
        self.assertFalse(p["proves_every_day_complete"]);self.assertFalse(p["fresh_current_qualified"]);self.assertFalse(p["publication_allowed"])
    def test_mismatch_and_duplicate_rejected(self):
        a=evidence();b=evidence("sales_records_protected");f=focus()
        with self.assertRaises(RuntimeError):proof(a,b,f,f)
        with self.assertRaises(RuntimeError):proof(a,a,f,focus("sales_daily_plans"))
        with self.assertRaises(RuntimeError):parse(a+next(x for x in a.splitlines() if x.startswith(b"PROTECTED"))+b"\n")
        with self.assertRaises(RuntimeError):build(a,a,"0"*64,digest(a),"fixture-only-review",f,f,digest(f),digest(f))
if __name__=="__main__":unittest.main()
