"""Manual, one-owner, one-device v9 News transport verification. Never imported by startup."""
import argparse
import logging


def execute(expected, send, *, current, lookup, read_notice, get_access_token, make_sender):
    from routes.wokker_native_manual_news_pilot import PilotBlocked

    def check():
        actual = current()
        if actual is None or actual != expected:
            raise PilotBlocked("disabled_or_scope_mismatch")
        return actual

    scope = check()
    first, _ = lookup(scope)
    if not send:
        return "dry_run_ready"
    # No receipt is consumed for an unavailable workload identity.
    credential = get_access_token()
    emit = make_sender(scope.project, lambda: credential)
    target, receipt = lookup(check(), expected=first, reserve=True)
    # Re-check the exact receipt, current session, current News visibility and title after claim.
    opened = read_notice(check(),target.session,target.user_id,receipt)
    if not opened or opened.get("notice") != str(receipt) or opened.get("target") != "news":
        raise PilotBlocked("receipt_no_longer_authorized")
    emit(target.token, {"kind": "work_event"})
    return "provider_accepted_not_delivery_proof"


class QuietParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("invalid arguments")


def main(argv=None):
    logging.disable(logging.CRITICAL)
    parser = QuietParser(description="One owner v9 OS notification test; dry-run by default.")
    parser.add_argument("--login", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--news-id", required=True,type=int)
    parser.add_argument("--title-sha256", required=True)
    parser.add_argument("--send-confirmed", action="store_true")
    try:
        args=parser.parse_args(argv)
    except ValueError:
        print("manual_news_pilot:invalid_arguments")
        return 2
    try:
        from routes import wokker_native_manual_news_pilot as pilot
        from utils.wokker_fcm_pilot_adc import fresh_adc_token
        from utils.wokker_fcm_transport import build_manual_work_pilot_sender
        try:
            result=execute(pilot.Scope(args.login,args.news_id,args.title_sha256,args.project),args.send_confirmed,
                current=pilot.scope_from_env,lookup=pilot.lookup,read_notice=pilot.read_notice,
                get_access_token=fresh_adc_token,make_sender=build_manual_work_pilot_sender)
        except pilot.PilotBlocked as blocked:
            print("manual_news_pilot:"+str(blocked))
            return 2
    except Exception:
        # Do not emit exception text, provider response, IDs, title, session or device tokens.
        print("manual_news_pilot:failed_no_automatic_retry")
        return 3
    print("manual_news_pilot:"+result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
