"""Permit only the favicon in HTML documents with strict image policies."""

FAVICON_SOURCE = "https://wokkeruser.ru/favicon.ico"


def with_favicon_source(policy):
    directives = policy.split(";")
    for index, directive in enumerate(directives):
        fields = directive.split()
        if not fields:
            continue
        name, *sources = fields
        if name != "img-src":
            continue
        if "'self'" not in sources and FAVICON_SOURCE not in sources:
            directives[index] = " img-src " + " ".join(
                [value for value in sources if value != "'none'"] + [FAVICON_SOURCE]
            )
        return ";".join(directives)
    if any(directive.split() == ["default-src", "'none'"] for directive in directives):
        return policy.rstrip("; ") + "; img-src " + FAVICON_SOURCE + ";"
    return policy
