"""OFF native Russian single-field operator for exact alternate vault."""
from datetime import datetime,timezone
import getpass
import hashlib
import hmac
import os
from pathlib import Path
import stat
import sys
import types
import warnings

ALT_SHA="ae7d79578353108cb6c4cf3a95b2a2c188d815c260404ade41b0bfd12843fafa"
PROMPT=(
    "\nСохраняем только Client Secret выбранного приложения и его App ID "
    "на уже зашифрованном диске сервера. Общий API Key не меняется и не копируется.\n"
    "Администратор сервера с правами root может читать данные при открытом диске. "
    "Запросов в iiko, изменений базы, прав доступа и запуска ядра не будет.\n"
    "Вводите только НОВЫЙ Client Secret из личного кабинета iiko, НЕ App ID и НЕ API Key.\n"
    "Ввод скрыт. Отправка Client Secret клавишей Enter означает моё согласие на такое сохранение. "
    "Ctrl+C отменяет действие.\n"
    "Client Secret (hidden, Enter = save; Ctrl+C = cancel): "
)

def need(ok):
    if not ok:raise ValueError("HOLD")

def exact_module(path):
    p=Path(path);need(p.is_absolute() and p.resolve()==p)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o022 and 0<s.st_size<=65536)
        data=f.read(65537)
    need(0<len(data)<=65536 and hashlib.sha256(data).hexdigest()==ALT_SHA)
    m=types.ModuleType("verified_alternate_vault");m.__file__=str(p)
    exec(compile(data,str(p),"exec"),m.__dict__)
    return m

def owner(m,vscript,vault,portal,portal_pin,archive_pin):
    need(all(os.isatty(n) for n in (0,1,2)))
    selected=m.portal_receipt(portal,portal_pin,archive_pin)["app_id"]
    # getpass displays the entire preamble only after disabling echo.
    # No visible-input confirmation field or fallback to stdin.
    with open("/dev/tty","r",encoding="utf-8") as tty,open("/dev/tty","w",encoding="utf-8",buffering=1) as out:
        need(os.isatty(tty.fileno()) and os.tcgetpgrp(tty.fileno())==os.getpgrp())
        with warnings.catch_warnings():
            warnings.simplefilter("error",getpass.GetPassWarning)
            secret=getpass.getpass(PROMPT,stream=out).strip()
    need(secret and secret.isascii() and len(secret)<=4096 and all(33<=ord(c)<127 for c in secret))
    need(not hmac.compare_digest(secret,selected))
    # Reject accidental submission of the already stored API Key, old App ID
    # or old secret, without displaying or copying either credential.
    values,*_=m.original(m.module(vscript),vault,archive_pin)
    try:need(not any(hmac.compare_digest(secret,values[k]) for k in ("apiKey","appId","clientSecret")))
    finally:values.clear()
    # Direct owner's hidden submission is the explicit storage consent; all
    # identical #997 rechecks and atomic encrypted writes happen thereafter.
    return secret,datetime.now(timezone.utc).isoformat()

def main(args):
    if not args:
        print("ALTERNATIVE_OWNER_RU_OFF_NO_PROVIDER_NO_DATABASE");return 0
    try:
        need(len(args)==8 and args[0] in ("--check","--provision"))
        mode,source,vscript,vault,luks,archivepin,portal,portalpin=args
        m=exact_module(source)
        m.owner=lambda:owner(m,vscript,vault,portal,portalpin,archivepin)
        m.execute(mode,vscript,vault,luks,archivepin,portal,portalpin)
        return 0
    except BaseException:
        print("ALTERNATIVE_APP_VAULT_HOLD_NO_PROVIDER_NO_DATABASE",flush=True);return 78

if __name__=="__main__":sys.exit(main(sys.argv[1:]))
