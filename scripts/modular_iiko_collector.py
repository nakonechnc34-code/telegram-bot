"""Dedicated collector executable; OFF unless separately production-qualified."""
from utils.modular_iiko_collector import standalone_status

if __name__=="__main__":
    status,code=standalone_status()
    print(status,flush=True)
    raise SystemExit(code)
