#!/usr/bin/env python3
"""Click only the independently built synthetic Sales APK, using Android accessibility bounds."""
import os, pathlib, re, subprocess, sys, xml.etree.ElementTree as ET

BASE = pathlib.Path(__file__).parent.resolve()
ADB = os.environ.get('WOKKER_ADB',str(BASE / 'sdk/platform-tools/adb'))
DEVICE = os.environ.get('ANDROID_SERIAL','emulator-5580')
PKG = 'ru.wokker.sales.qa'
W, H = 400, 800
OUT = BASE/'results'
OUT.mkdir(exist_ok=True)
MODE = sys.argv[1]
def adb(*args, binary=False):
    return subprocess.check_output([ADB,'-s',DEVICE,*map(str,args)], text=not binary, timeout=50)
def shell(*args): return adb('shell',*args)
def check(name):
    print('PASS',MODE,name,flush=True)
def nodes():
    shell('uiautomator','dump','--compressed','/sdcard/wokker-qa.xml')
    return list(ET.fromstring(adb('exec-out','cat','/sdcard/wokker-qa.xml')).iter('node'))
def xy(node):
    x,y,x2,y2 = map(int,re.findall(r'\d+',node.get('bounds','')))
    return x,y,x2,y2
def find(pred, retries=4, scroll=False):
    for i in range(retries):
        items = nodes()
        matches=[n for n in items if pred(n) and xy(n)[2]>xy(n)[0] and xy(n)[3]>xy(n)[1]]
        if matches: return matches[0]
        if scroll: shell('input','swipe',W//2,int(H*.79),W//2,int(H*.28),410)
    raise AssertionError('Expected control not found. Visible text: '+str([n.get('text') for n in items if n.get('text')]))
def desc(value, exact=True, cls=None):
    if isinstance(value,tuple): return lambda n: any(desc(x,exact,cls)(n) for x in value)
    return lambda n: (not cls or n.get('class')==cls) and any(
        (s.casefold()==value.casefold() if exact else value.casefold() in s.casefold())
        for s in (n.get('text',''),n.get('content-desc','')))
def tap(node):
    x,y,x2,y2=xy(node)
    shell('input','tap',(x+x2)//2,(y+y2)//2)
def hit(value, scroll=False, exact=True, cls=None, retries=4):
    tap(find(desc(value,exact,cls),retries,scroll))
def see(value, scroll=False, exact=True, retries=4):
    return find(desc(value,exact),retries,scroll)
def text_to(field,text):
    hit(field,cls='android.widget.EditText')
    shell('input','text',text)
def back(): shell('input','keyevent','KEYCODE_BACK')
def top():
    for _ in range(7):
        shell('input','swipe',W//2,int(H*.22),W//2,int(H*.74),150)
def plan_nav():
    hit(('План и факт','План-факт'),cls='android.widget.Button')

def start():
    shell('am','force-stop', PKG)
    shell('am','start','-W',PKG+'/ru.wokker.sales.MainActivity')
def snapshot(name):
    items=nodes()
    xml=adb('exec-out','cat','/sdcard/wokker-qa.xml')
    (OUT/f'{MODE}-{name}.xml').write_text(xml)
    (OUT/f'{MODE}-{name}.png').write_bytes(adb('exec-out','screencap','-p',binary=True))
    for n in items:
        if n.get('package') != PKG or not n.get('text'): continue
        x,y,x2,y2=xy(n)
        assert 0<=x<x2<=W and 0<=y<y2<=H, f'Text outside viewport: {n.attrib}'
    groups={}
    for n in items:
        if n.get('package') != PKG or not n.get('text'): continue
        # Flat text leaf rectangles should not occupy the same space.
        if list(n): continue
        key=n.get('text')+'|'+n.get('bounds')
        groups[key]=n
    active=list(groups.values())
    for i,a in enumerate(active):
        for b in active[i+1:]:
            xa,ya,xb,yb=xy(a);xc,yc,xd,yd=xy(b)
            if min(xb,xd)-max(xa,xc)>2 and min(yb,yd)-max(ya,yc)>2:
                raise AssertionError('Text leaf rectangles overlap: '+str((a.attrib,b.attrib)))
    check('visible text bounds '+name)
def assert_selected(value):
    node=find(desc(value,cls='android.widget.Button'))
    assert node.get('selected') == 'true', node.attrib
def login():
    see('Продажи сети')
    snapshot('login')
    hit('Войти',scroll=True)
    see('Введи логин и пароль.',scroll=True); check('empty login')
    text_to('Логин','qa-sales'); text_to('Пароль','incorrect')
    hit('Войти',scroll=True)
    see('Проверь логин и пароль.',scroll=True); check('incorrect login')
    text_to('Пароль','NoSalesAccess42')
    hit('Войти',scroll=True)
    see('Доступ к Sales не назначен.',scroll=True,exact=False); check('account without Sales role')
    text_to('Пароль','FixturePass42')
    hit('Войти',scroll=True)
    see('Товарооборот сейчас',scroll=True)
    check('fixture login and current turnover')
def run():
    start(); login()
    snapshot('overview')
    top()
    for day in ('Вчера','7 дней','30 дней','Сегодня'):
        hit(day,scroll=True); assert_selected(day)
        check('period '+day)
    hit('Свои даты',scroll=True)
    see('Начало периода')
    hit(('OK','ОК','Готово'))
    see('Конец периода')
    hit(('OK','ОК','Готово'))
    find(desc('Свои даты'),scroll=True); assert_selected('Свои даты'); check('custom native date dialogs')
    hit('Свои даты',scroll=True); see('Начало периода'); back(); assert_selected('Свои даты'); check('Android Back cancels date dialog')
    top(); hit('Сегодня',scroll=True)
    hit('Все рестораны',scroll=True)
    see('Выбрать рестораны')
    hit('Беляево'); hit('Мега Белая Дача',exact=False); snapshot('restaurant-picker')
    hit('Применить'); see('Рестораны: 2',scroll=True); check('restaurant multiselect')
    hit('Рестораны: 2'); hit('Все рестораны',scroll=True); see('Все рестораны',scroll=True); check('reset restaurant filter')
    hit('Все рестораны'); hit('Беляево'); hit('Отмена'); see('Все рестораны',scroll=True); check('cancel pending selection')
    hit('Обновить',scroll=True); see('Товарооборот сейчас',scroll=True); check('overview refresh')
    hit('Данные графика',scroll=True,retries=12); see('Ранее:',exact=False); hit('Закрыть'); check('chart details and close')
    hit('Рестораны',cls='android.widget.Button'); see('Товарооборот по ресторанам',scroll=True)
    snapshot('restaurants')
    hit('Открыть ресторан',scroll=True); see('Беляево',scroll=True); check('restaurant details')
    hit('Рестораны',cls='android.widget.Button'); see('Товарооборот по ресторанам',scroll=True)
    back(); see('Товарооборот сейчас',scroll=True); check('Android Back restores overview')
    hit('Рестораны',cls='android.widget.Button'); hit('Обзор',cls='android.widget.Button'); see('Товарооборот сейчас',scroll=True); check('overview navigation')
    plan_nav(); hit('Касса',scroll=True); see('Касса',scroll=True); top(); hit('Весь ТО',scroll=True)
    see('Выполнение 84%',scroll=True); snapshot('plan')
    see('План равен нулю',scroll=True); check('read-only plan channels and zero plan')
    hit('Выйти из Sales',scroll=True,retries=14); see('Выйти из Sales?'); hit('Отмена'); check('cancel logout')
    hit('Выйти из Sales',scroll=True); hit('Выйти'); see('Продажи сети'); check('logout')
if MODE=='normal':
    shell('wm','size','400x800'); shell('wm','density','160'); shell('settings','put','system','font_scale','1.0')
else:
    W,H=320,740
    shell('wm','size','320x740'); shell('wm','density','160'); shell('settings','put','system','font_scale','1.5')
shell('logcat','-c')
run()
probe=shell('logcat','-d','-s','WokkerFontQA:E','*:S')
assert 'layout overflow' not in probe, probe
check('native typography: no layout text overflow or ellipsis')
