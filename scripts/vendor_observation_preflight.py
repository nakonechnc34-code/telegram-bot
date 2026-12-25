"""Explicit receiver preflight: normal TLS, no browser or queue operation."""
import getpass
import json
import sys
from utils.vendor_observation_client import ObservationTransport,TransportError

SAFE={"preflight_tls_or_host_unverified","preflight_credential_or_context_unverified",
      "preflight_disabled_or_unavailable","server_unavailable_or_unconfirmed","invalid_token"}

def main():
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        print("STOP: interactive private credential prompt required",file=sys.stderr)
        return 2
    try:
        token=getpass.getpass("Отдельный токен WOKKER для preflight (не пароль Яндекса): ")
        value=ObservationTransport(token).post("preflight",{})
        print(json.dumps(value),flush=True)
        return 0
    except (KeyboardInterrupt,EOFError):
        code="operator_stopped"
    except TransportError as exc:
        code=str(exc) if str(exc) in SAFE else "server_unavailable_or_unconfirmed"
    except Exception:
        code="server_unavailable_or_unconfirmed"
    print("STOP: "+code,file=sys.stderr,flush=True)
    return 2

if __name__=="__main__":raise SystemExit(main())
