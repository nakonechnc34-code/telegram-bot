"""Call only the 0.9.0 bundled, hash-checked WinRT reader. Return suggestions, never marks."""
from hashlib import sha256
from types import SimpleNamespace
from .contract import META, SETS, identify, validate


def recognize(images):
    from win_local import run, dimensions, validate_passes
    digests=SETS[identify(images)]
    replies=[]
    for raw in images:
        size=dimensions(raw,".png")
        replies.append(validate_passes(run("Recognize",raw,size),size))
    return assess(images,replies,digests)


def assess(images,replies,digests):
    from invoice_pages import Blocked, _read, _check
    photos=[SimpleNamespace(digest=sha256(data).hexdigest(),passes=passes)
            for data,passes in zip(images,replies,strict=True)]
    if tuple(x.digest for x in photos)!=digests or digests!=SETS[identify(images)]:
        raise ValueError("Другие снимки")
    try:
        sheets=[_read(photo,i)[0][0] for i,photo in enumerate(photos,1)]
        _check(sheets,digests)
        pages=[dict({k:str(getattr(s,k) or "") for k in META},rows=[list(r) for r in s.rows]) for s in sheets]
        validate(pages,digests)
    except (Blocked,ValueError):
        pages=None
    return replies,pages
