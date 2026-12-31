"""Optional safe phase classification for a separately approved future pilot.
No provider call by default, no continuation/grant/reset, no actual credentials.
The original #983 parser, gate and provider calls are unchanged.
"""
if __name__=="__main__":
    print("IDENTITY_PHASE_DIAGNOSTICS_OFF_NO_PROVIDER_NO_DATABASE")
    raise SystemExit(0)

from contextlib import contextmanager
import identity_only as identity
from scripts import check_iiko_sales_access as access
from utils import iiko_shared_admission as admission

AUTH,TREE=identity.PATHS
HTTP={400,401,403,404,408,409,422,429,500,502,503,504}
TRANSPORT={"network","timeout","dns","tls","protocol","content_type","invalid_json",
           "response_too_large","coordination","account_pause"}
CLAIM={"disabled","unqualified","unsupported","clock_regression","duplicate","uncertain",
       "busy","cooldown","held","waiting","ledger_full"}


class PhaseHold(ValueError):
    def __init__(self,markers):
        self.markers=tuple(markers)
        super().__init__("IDENTITY_PHASE_HOLD_NO_RETRY")


class PhaseTrace:
    def __init__(self):
        self.markers=[]
    def add(self,marker):
        # Only constructed constants from fixed map below. Never append
        # exception messages, response bodies, headers, token or credentials.
        if marker not in self.markers and len(self.markers)<16:
            self.markers.append(marker)

    @contextmanager
    def observe(self):
        claim,token,request=admission._claim_sync,access.report_token,access.iiko_request
        def observed_claim(gate,authority,lane,path):
            label="AUTH" if path==AUTH else "TREE" if path==TREE else "OTHER"
            try:
                result=claim(gate,authority,lane,path)
            except admission.AdmissionBlocked as error:
                value=error.args[0] if len(error.args)==1 and type(error.args[0]) is str else None
                self.add(label+"_CLAIM_"+(value.upper() if value in CLAIM else "OTHER_HOLD"))
                raise
            except BaseException:
                self.add(label+"_CLAIM_OTHER_HOLD")
                raise
            self.add(label+"_CLAIM_COMMITTED")
            return result
        def observed_token(response):
            try:return token(response)
            except access.ProbeError:
                self.add("AUTH_TOKEN_FORMAT_REJECTED")
                raise
        def observed_request(opener,idx,payload,token=None,*,timeout=15):
            label={0:"AUTH",4:"TREE"}.get(idx,"OTHER")
            try:
                result=request(opener,idx,payload,token,timeout=timeout)
            except access.ProbeHTTPError as error:
                status=error.status
                self.add(label+"_HTTP_"+(str(status) if type(status) is int and status in HTTP else "OTHER"))
                raise
            except access.ProbeError as error:
                reason=getattr(error,"reason",None)
                if type(reason) is str and reason in TRANSPORT:
                    self.add(label+"_TRANSPORT_"+reason.upper())
                elif not any(v.startswith(label+"_CLAIM_") and v!=label+"_CLAIM_COMMITTED" for v in self.markers) and not (
                        label=="AUTH" and "AUTH_TOKEN_FORMAT_REJECTED" in self.markers):
                    self.add(label+"_GATE_OR_TOKEN_HOLD")
                raise
            except BaseException:
                if label+"_CLAIM_OTHER_HOLD" not in self.markers:
                    self.add(label+"_BOUNDARY_OR_PROOF_HOLD")
                raise
            self.add("AUTH_TOKEN_BOUND" if label=="AUTH" else "TREE_GATE_RETURNED" if label=="TREE" else "OTHER_RESULT_HOLD")
            return result
        try:
            admission._claim_sync=observed_claim
            access.report_token=observed_token
            access.iiko_request=observed_request
            yield
        finally:
            admission._claim_sync=claim
            access.report_token=token
            access.iiko_request=request


def qualify_observed(arm,values):
    """Call only from an already approved isolated one-shot, never autonomously.
    Returns the same candidate SHA; on failure returns only enum-like phase codes
    via PhaseHold. No additional HTTP, database mutations, retries or data leaks.
    """
    trace=PhaseTrace()
    try:
        with trace.observe():
            result=identity.qualify(arm,values)
    except BaseException:
        try:
            arm.current()
        except BaseException:
            trace.add("PROOF_INVALID_AT_DIAGNOSTIC_CHECK")
        if "TREE_GATE_RETURNED" in trace.markers:
            trace.add("POST_TREE_IDENTITY_PROOF_HOLD")
        if not trace.markers:
            trace.add("PRECLAIM_LOCAL_HOLD")
        raise PhaseHold(trace.markers) from None
    trace.add("IDENTITY_STAGE_COMPLETE_NOT_PUBLISHED")
    return result,tuple(trace.markers)

