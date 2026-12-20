"""One isolated origin; the production default never becomes an alias."""
import re

PRODUCTION_HOST = "wokkeruser.ru"
# Deliberately limited to a separately named Wokker pilot Amvera endpoint.
_PILOT = re.compile(r"wokker-ios-pilot-[a-z0-9][a-z0-9-]{0,40}\.msk1\.amvera\.tech")


def configured_host(env):
    mode = env.get("WOKKER_IOS_NEWS_STAGING", "")
    if mode in {"", "0"}:
        return PRODUCTION_HOST
    host = env.get("WOKKER_IOS_PILOT_HOST", "")
    if mode != "1" or not _PILOT.fullmatch(host):
        return None
    return host


def same_origin(request, host):
    """Check exact browser Origin including scheme; never use forwarded headers."""
    return bool(host and request.host.lower() == host
                and request.headers.getall("Origin", []) == ["https://" + host]
                and request.headers.getall("Sec-Fetch-Site", []) in ([], ["same-origin"]))
