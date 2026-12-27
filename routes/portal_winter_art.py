"""Server-rendered decorations. Only static art goes into the shared cache."""
from functools import lru_cache
import re

GREETING = "С наступающим Новым годом!"
THANKS = "Спасибо за вашу работу"
STAR = ('<svg viewBox="0 0 16 16" aria-hidden="true"><path fill="currentColor" '
        'd="M8 0c.8 5 2.4 6.7 8 8-5.6 1.3-7.2 3-8 8-.8-5-2.4-6.7-8-8 5.6-1.3 7.2-3 8-8"/></svg>')
CRYSTAL = ('<svg viewBox="0 0 20 20"><path d="M10 1v18 M2.2 5.5l15.6 9 M2.2 14.5l15.6-9 '
           'M7 3.8l3 2.2 3-2.2 M7 16.2l3-2.2 3 2.2 M3 9l2.5-1.6-.1-3 M17 11l-2.5 1.6.1 3 '
           'M3 11l2.5 1.6-.1 3 M17 9l-2.5-1.6-.1-3"/></svg>')
WIRE = ('<svg class="scene-word-wire" viewBox="0 0 100 100" preserveAspectRatio="none">'
        '<path d="M22 48 Q50 62 79 48" stroke="#674624" stroke-width=".58" fill="none"/>'
        '<path d="M22 47.8 Q50 61.8 79 47.8" stroke="#e4b976" stroke-width=".27" fill="none"/></svg>')
BULBS = [(50,14),(42,23),(55,26),(61,28),(39,32),(48,34),(59,37),(34,39),(45,42),(54,45),
         (66,43),(30,46),(39,48),(66,62),(77,64),(24,68),(34,69),(48,70),(60,72),(69,74),
         (80,76),(22,80),(31,82),(43,81),(54,84),(66,84),(75,86),(49,89)]
ICICLES = [(56,34,10),(62,44,5),(36,67,-9),(53,76,6),(72,83,8)]
LETTERS = [(24,52,-10),(34.5,55,-7),(45,57,-3),(55.5,57,3),(66,55,7),(76.5,52,10)]
BAUBLES = [(38,42),(51,25),(65,72)]


@lru_cache(maxsize=2)
def artwork(mobile):
    """Generate HTML and matching CSP-safe CSS together, once per layout."""
    rules = []

    def rule(selector, **values):
        rules.append(selector + "{" + ";".join(f"--{k}:{v}" for k,v in values.items()) + "}")

    def snow(name, count):
        flakes = []
        for i in range(count):
            sign = 1 if i % 2 else -1
            if mobile:
                crystal = i % 7 == 0
                flakes.append('<i class="holiday-crystal">❄</i>' if crystal else '<i></i>')
                if name == "holiday-snow" and count == 36:
                    rule(f".holiday-snow>i:nth-child({i+1})", x=f"{3+i*37.7%93:g}%",
                         size=f"{12+i%4 if crystal else 3.6+i*7%6/1.6:g}px",
                         time=f"{9+i*3%12}s", delay=f"{-(1+i*7.37%23):g}s", drift=f"{sign*(5+i*11%9)}px")
            else:
                crystal = i % 6 == 0
                flakes.append(f'<i class="desk-flake desk-crystal">{CRYSTAL}</i>' if crystal
                              else '<i class="desk-flake desk-dot"></i>')
                if name.endswith("home"):
                    rule(f".desk-flake:nth-child({i+1})", sx=f"{2+i*41.7%96:g}%",
                         size=f"{12+i%5 if crystal else 4+i*7%6/1.6:g}px",
                         duration=f"{9+i*3%13}s", delay=f"{-(1+i*7.37%25):g}s", drift=f"{sign*(8+i*11%21)}px")
        return f'<span aria-hidden="true" class="{name}">{"".join(flakes)}</span>'

    tree = ['<i class="scene-star"></i>']

    def ornament(kind, x, y, content="", **props):
        tag = "b" if kind == "lantern" else "i"
        rule(f".scene-tree>.scene-{kind}:nth-child({len(tree)+1})", x=f"{x}%", y=f"{y}%", **props)
        tree.append(f'<{tag} class="scene-{kind}">{content}</{tag}>')

    for i,(x,y) in enumerate(BULBS):
        phase = -i*.37 if mobile else -(i*197%600)/100
        tempo = 3.2+i%4*.34 if mobile else 2.6+(i*67%220)/100
        ornament("light", x, y, phase=f"{phase:g}s", tempo=f"{tempo:g}s")
    for x,y,angle in ICICLES:
        ornament("icicle", x, y, **({} if mobile else {"angle":f"{angle}deg"}))
    tree.append(WIRE)
    for i,(x,y,angle) in enumerate(LETTERS):
        ornament("lantern", x, y, "WOKKER"[i], angle=f"{angle}deg", phase=f"{-i*.53:g}s")
    for i,(x,y) in enumerate(BAUBLES):
        ornament("wokker-bauble", x, y, '<svg viewBox="57 57 398 398" width="42" height="42" '
                 'aria-hidden="true"><use href="#winter-smile"/></svg>', phase=f"{-i*.92:g}s")
    scene = ('<span class="scene-tree" aria-hidden="true">' + ''.join(tree) +
             '</span><span class="scene-boxes" aria-hidden="true"></span>')
    if mobile:
        parts = {
            "login-snow": snow("holiday-snow",34),
            "home-snow": snow("holiday-snow",36),
            "greeting": f'<small class="vitrine-greeting">{GREETING}</small>',
            "login": '<span class="holiday-mobile-corners" aria-hidden="true"></span>'
                     '<span class="holiday-mobile-entry-gift" aria-hidden="true"></span>',
            "message": f'<small class="holiday-mobile-home-copy">{GREETING}</small>',
            "tree": f'<aside class="holiday-mobile-scene" aria-label="Новогоднее оформление Wokker"><p>{THANKS}!</p>{scene}</aside>',
        }
    else:
        parts = {
            "sky": snow("desk-snow desk-snow-home",64) + snow("desk-snow desk-snow-entry",64) +
                   '<div class="top-holiday" aria-hidden="true"><span class="corner corner--left"></span>'
                   '<span class="corner corner--right"></span><span class="hanging"></span></div>',
            "greeting": f'<p class="wokker-winter-greeting">{STAR}<span>{GREETING}</span>{STAR}</p>',
            "login": f'<div class="hall-gift"><span class="hall-gift-image"></span><p>{THANKS}</p></div>',
            "message": f'<aside class="desk-season"><div><strong>{GREETING}</strong><small>{THANKS}</small></div></aside>',
            "tree": f'<div class="desk-season-gifts" aria-hidden="true">{scene}</div>',
        }
    return {f"<!--winter:{k}-->".encode(): v.encode() for k,v in parts.items()}, ("\n"+"\n".join(rules)).encode()


def winter_styles(document, mobile):
    # Replace the single base stylesheet in place. No second CSS round trip
    # or inline styles. Only these fixed filenames can enter the bundle.
    base = b"portal-mobile" if mobile else b"portal-pilot"
    theme = b"portal-vitrine-v1" if mobile else b"portal-desktop-holiday-v1"
    return re.sub(b'href="/' + base + rb'\.css[^"]*"', b'href="/' + theme + b'.css?bundle=1"', document, count=1)


def decorate(document, mobile):
    for marker, fragment in artwork(mobile)[0].items():
        document = document.replace(marker, fragment, 1)
    return document


REVISIONS = {
    "/portal-vitrine-v1/home-fir.png": "dc9765938eb84cd8",
    "/portal-vitrine-v1/home-gifts.png": "0817353d6989bd62",
    "/portal-vitrine-v1/login-fir.png": "b7605008057be923",
    "/portal-vitrine-v1/login-gifts.png": "7a79c99a3cfcbade",
    "/portal-vitrine-v1/tree.webp": "6a7b52a35d922cd5",
}

def preload(home, mobile):
    names = ("home-fir.png","tree.webp","home-gifts.png") if home else ("login-fir.png","login-gifts.png")
    media = '' if mobile else ' media="(min-width:850px) and (hover:hover) and (pointer:fine)"'
    links = []
    for name in names:
        url = "/portal-vitrine-v1/" + name
        links.append(f'<link rel="preload" as="image" href="{url}?v={REVISIONS[url]}"{media} fetchpriority="low">')
    return "".join(links).encode("ascii")
