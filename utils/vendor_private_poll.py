"""Amvera-only cadence for the existing private Vendor staging receiver."""
import os
from utils import vendor_periodic_stage as health

PREFIX="WOKKER_VENDOR_PERIODIC_"

def poll_interval(result):
    # This is only the existing private pinned mTLS staging endpoint, NOT
    # Vendor. Keep the provider reader at its independent five-minute cadence.
    # A healthy acknowledged/empty snapshot can otherwise leave a fixed phase
    # offset: each subsequent snapshot arrives too close to the claim fence.
    if result=="source_checking":return 30
    if (os.getenv(PREFIX+"FAST_PULL")=="1"
            and os.getenv(PREFIX+"ORDER_ALERTS")=="1"
            and os.getenv(PREFIX+"ORDER_SOURCE_OK")=="1"
            and os.getenv(PREFIX+"PARTIAL_PROOF")=="1"
            and result in ("snapshot_acknowledged","empty")):return 30
    # Preserve the normal five-minute delay for every refusal/error, including
    # expired grant, invalid proof, changed pins and uncertain delivery.
    return health.INTERVAL
