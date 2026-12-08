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
def start():
    shell('am','force-stop', PKG)
    shell('am','start','-W',PKG+'/ru.wokker.sales.MainActivity')
trace_start = 0
def read_trace():
    logs=shell('logcat','-d','-s','WokkerSessionQA:I','*:S')
    return re.findall(r'route=([A-Z_]+) state=(\w+)', logs)
def trace_clear():
    global trace_start
    trace_start=len(read_trace())
def trace_events():
    return read_trace()[trace_start:]
def verify_restore_auth_events():
    events=trace_events()
    assert events and events[0]==('DASHBOARD','start'), events
    assert ('DASHBOARD','verified') in events, events
    assert not any(route in ('LOGIN','RESTAURANTS','PLANS') for route,_ in events), events
def set_fixture_flag(flag, enabled):
    assert flag in ('offline','revoked','slow')
    path='files/qa-'+flag
    if enabled:
        shell('run-as',PKG,'mkdir','-p','files')
        shell('run-as',PKG,'touch',path)
        shell('run-as',PKG,'ls',path)
    else:
        shell('run-as',PKG,'rm','-f',path)
def assert_restore_rejected(state):
    events=trace_events()
    assert events and events[0]==('DASHBOARD','start'), events
    assert ('DASHBOARD',state) in events, events
    assert ('DASHBOARD','verified') not in events, events
    assert not any(route in ('LOGIN','RESTAURANTS','PLANS') for route,_ in events), events
def assert_no_turnover_on_screen():
    visible=nodes()
    assert not any((desc('Последнее обновление:',exact=False)(n) or desc('Показатели')(n)) for n in visible), [
        n.get('text') for n in visible if n.get('package')==PKG]
def encrypted_session_only():
    data=shell('run-as',PKG,'cat','shared_prefs/wokker_sales_vault_v1.xml')
    root=ET.fromstring(data)
    entries=list(root)
    assert len(entries)==1 and entries[0].tag=='string' and entries[0].get('name')=='session'
    record=entries[0].text
    assert record and re.fullmatch(r'[A-Za-z0-9+/=]+\.[A-Za-z0-9+/=]+',record)
    assert not any(raw in data for raw in ('qa-sales','FixturePass42','fixture-only-session-token42'))
    check('session-only encrypted storage has no plaintext credentials')
def restore_flow():
    trace_clear()
    start()
    see('Последнее обновление: 15:03 МСК',scroll=True)
    verify_restore_auth_events()
    encrypted_session_only()
    check('process restart opens authenticated dashboard only after server validation')
    # The current screen is Overview; the button is not merely below the fold.
    top()
    for _ in range(10):
        assert not any(desc('Выйти из Sales')(n) for n in nodes()), 'Logout leaked into Overview'
        shell('input','swipe',W//2,int(H*.79),W//2,int(H*.28),180)
    check('logout absent from Overview')
def logout_flow():
    hit('Ещё',cls='android.widget.Button')
    see('Выйти из Sales',scroll=True)
    snapshot('more')
    assert_no_repeated_header(); snapshot('account')
    hit('Выйти из Sales',scroll=True); see('Выйти из Sales?'); hit('Отмена')
    see('Выйти из Sales',scroll=True); check('cancel logout in More')
    hit('Выйти из Sales',scroll=True); hit('Выйти'); see('Продажи сети')
    for _ in range(5):
        if ('LOGOUT','complete') in trace_events(): break
        see('Продажи сети')
    else: raise AssertionError(trace_events())
    trace_clear()
    start()
    see('Продажи сети')
    assert not trace_events(), trace_events()
    assert_no_turnover_on_screen()
    check('explicit logout revokes session on server and clears persisted token')
def login_valid():
    see('Продажи сети')
    text_to('Логин','qa-sales'); text_to('Пароль','FixturePass42')
    hit('Войти',scroll=True); see('Последнее обновление: 15:03 МСК',scroll=True)
def unavailable_sessions():
    login_valid()
    set_fixture_flag('offline',True)
    trace_clear()
    start()
    see('Не удалось обновить данные.',scroll=True,exact=False)
    assert_no_turnover_on_screen()
    assert_restore_rejected('offline')
    set_fixture_flag('offline',False)
    trace_clear()
    hit('Обновить',scroll=True)
    see('Последнее обновление: 15:03 МСК',scroll=True)
    verify_restore_auth_events()
    check('offline relaunch hides analytics, then retries without a password')
    set_fixture_flag('revoked',True)
    trace_clear()
    start()
    see('Продажи сети')
    see('Сессия завершена или доступ к Sales отозван.',scroll=True)
    assert_restore_rejected('revoked')
    assert_no_turnover_on_screen()
    set_fixture_flag('revoked',False)
    trace_clear()
    start()
    see('Продажи сети')
    assert not trace_events(), trace_events()
    check('revoked relaunch clears token and returns to login')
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
def assert_no_repeated_header():
    visible=nodes()
    captions={'WOKKER Sales','Обзор продаж','Рестораны','План и факт','Рейтинг','Рейтинг продаж','Ещё'}
    wrong=[n.get('text') for n in visible if n.get('package')==PKG and n.get('text','').strip() in captions]
    assert not wrong, wrong
    loose_dates=[n.get('text') for n in visible if re.fullmatch(r'\d{2}\.\d{2}\.\d{4}',n.get('text',''))]
    assert not loose_dates, loose_dates
def assert_selected(value):
    node=find(desc(value,cls='android.widget.Button'))
    assert node.get('selected') == 'true', node.attrib
def assert_period_layout():
    periods=['Сегодня','Вчера','7 дней','30 дней']
    bounds=[xy(find(desc(name,cls='android.widget.Button'))) for name in periods]
    dates=xy(find(desc('Свои даты',cls='android.widget.Button')))
    assert dates[1]>=max(b[3] for b in bounds), (dates,bounds)
    assert all(b[3]-b[1]>=48 for b in [*bounds,dates]), bounds
    expected_rows=1 if MODE=='normal' else 2
    assert len({b[1] for b in bounds})==expected_rows, bounds
    check('fast presets above separate calendar and accessible touch targets')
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
    see('Последнее обновление: 15:03 МСК',scroll=True)
    check('fixture login and current turnover')
def initial_start():
    shell('pm','clear',PKG)
    start()
    # Changing emulator size/font can hang the system launcher at boot.
    # Recover once before login, never dismiss app dialogs or skip assertions.
    for _ in range(4):
        items = nodes()
        if any(n.get('package') == PKG for n in items):
            return
        if any(n.get('package') == 'android' and
               n.get('text') == "Pixel Launcher isn't responding" for n in items):
            close = next((n for n in items if n.get('package') == 'android' and
                          n.get('text') == 'Close app'), None)
            if close is not None:
                print('QA: closed unresponsive Pixel Launcher before fixture login', flush=True)
                tap(close)
                start()
            return

def run():
    initial_start(); login()
    snapshot('overview')
    assert_period_layout()
    assert_no_repeated_header()
    def assert_overview_clean():
        top()
        for _ in range(6):
            assert not any(desc(('Обзор продаж','Динамика ТО','Товарооборот по ресторанам'))(n) for n in nodes())
            shell('input','swipe',W//2,int(H*.79),W//2,int(H*.28),180)
        see('Структура продаж',scroll=True)
        top()
    assert_overview_clean()
    hit('Сравнение по ресторанам',scroll=True)
    see('Оба дня до 15:00 МСК',scroll=True,exact=False)
    see('Сейчас, сортировка: по убыванию')
    hit('Сейчас, сортировка',exact=False)
    see('Сейчас, сортировка: по возрастанию')
    hit('Сейчас, сортировка',exact=False)
    see('Сейчас, сортировка: по убыванию')
    hit('Разница, сортировка',exact=False)
    see('Разница, сортировка: по возрастанию')
    hit('Разница, сортировка',exact=False)
    see('Разница, сортировка: по убыванию')
    hit('Сейчас, сортировка',exact=False)
    see('Сейчас, сортировка: по убыванию')

    snapshot('comparison')
    if MODE!='normal':
        see('Разница: Нет сравнения',scroll=True)
    else:
        see('Нет данных для сравнения',scroll=True,exact=False)
    hit('Закрыть')
    check('compact Overview with no duplicate section and restaurant comparison with missing baseline')
    top()
    set_fixture_flag('slow',True)
    trace_clear()
    try:
        hit('Обновить',scroll=True)
        see('Последнее обновление: 15:03 МСК',scroll=True)
        hit('Рестораны',cls='android.widget.Button')
        see('Беляево,',exact=False,scroll=True)
        see('План равен нулю',scroll=True)
        hit('Сводка',cls='android.widget.Button')
        see('Последнее обновление: 15:03 МСК',scroll=True)
        events=trace_events()
        assert ('RESTAURANT_TURNOVER','start') in events, events
        assert events.count(('DASHBOARD','start')) == 1, events
    finally:
        set_fixture_flag('slow',False)
    check('refresh keeps old cards; Restaurants loads separately without duplicating Overview')
    top()

    for day in ('Вчера','7 дней','30 дней','Сегодня'):
        hit(day,scroll=True); assert_selected(day)
        check('period '+day)
    hit('Свои даты',scroll=True)
    see('Начало периода')
    hit(('OK','ОК','Готово'))
    see('Конец периода')
    hit(('OK','ОК','Готово'))
    find(desc('Свои даты'),scroll=True); assert_selected('Свои даты'); snapshot('custom-period'); check('custom native date dialogs')
    hit('Свои даты',scroll=True); see('Начало периода'); back(); assert_selected('Свои даты'); check('Android Back cancels date dialog')
    top(); hit('Сегодня',scroll=True)
    hit('Все рестораны',scroll=True)
    see('Выбрать рестораны')
    hit('Беляево'); hit('Мега Белая Дача',exact=False); snapshot('restaurant-picker')
    hit('Применить'); see('Рестораны: 2',scroll=True); check('restaurant multiselect')
    hit('Рестораны: 2'); hit('Все рестораны',scroll=True); see('Все рестораны',scroll=True); check('reset restaurant filter')
    hit('Все рестораны'); hit('Беляево'); hit('Отмена'); see('Все рестораны',scroll=True); check('cancel pending selection')
    hit('Обновить',scroll=True); see('Последнее обновление: 15:03 МСК',scroll=True); check('overview refresh')
    for metric in ('Чеки','Средний чек','Скидки','Приложение'):
        top()
        tile=find(lambda n: n.get('content-desc','').startswith(metric+',') and n.get('clickable')=='true', 12, True)
        tap(tile)
        see(metric+' по ресторанам')
        see('Сейчас, сортировка',exact=False)
        see('Разница, сортировка',exact=False)
        hit('Разница, сортировка',exact=False)
        see('Беляево',scroll=True,exact=False)
        hit('Закрыть')
        check('metric details '+metric)
    trace_clear()
    hit('Рейтинг',cls='android.widget.Button')
    see('Цель на ресторан',scroll=True)
    see('50 шт.',scroll=True); see('62',scroll=True); see('Нет данных',scroll=True)
    assert ('RATING','verified') in trace_events(), trace_events()
    hit('Продано, от большего к меньшему',scroll=True)
    see('Продано, от меньшего к большему',scroll=True)
    top()
    hit('Допы',cls='android.widget.Button',scroll=True)
    see('24 шт.',scroll=True); see('31',scroll=True)
    top(); hit('Все рестораны',scroll=True)
    see('Выбрать рестораны')
    hit('Беляево'); hit('Применить')
    see('31',scroll=True)
    assert_no_repeated_header()
    snapshot('rating')
    top(); hit('Беляево',cls='android.widget.Button',scroll=True)
    hit('Все рестораны',scroll=True)
    see('Нет данных',scroll=True)
    check('native rating categories, goal, sorting, restricted restaurant selection and missing facts')
    hit('Рестораны',cls='android.widget.Button')
    see('Беляево',scroll=True); see('План равен нулю',scroll=True)
    assert not any(n.get('text') in ('Открыть ресторан','Место') or
        n.get('text','').startswith(('Получено в','Последнее обновление:')) for n in nodes())
    top(); assert_no_repeated_header(); snapshot('restaurants')
    items=nodes()
    assert not any(n.get('text') in ('Факт','План','›','Весь ТО') for n in items), [n.attrib for n in items]
    date_controls=[find(desc(name,cls='android.widget.Button')) for name in ('Сегодня','Вчера','7 дней','30 дней')]
    assert len({xy(n)[1] for n in date_controls})==1
    assert all(44 <= xy(n)[3]-xy(n)[1] <= 48 for n in date_controls)
    assert xy(see('Все рестораны'))[1]==xy(see('Свои даты'))[1]
    check('compact restaurant controls and fact-only tappable rows')
    all_row=find(desc('Беляево,',False,'android.widget.Button'),8,True)
    assert re.search(r'360\s000\s₽.*85,7%.*−60\s000\s₽',all_row.get('content-desc','')), all_row.attrib
    tap(all_row)
    see('Факт'); see('План к этому времени'); see('Отстаёт',scroll=True)
    see('Чеки: 197',scroll=True)
    see('Касса',scroll=True); see('Доставка',scroll=True)
    see('Приложение',scroll=True); see('Киоск',scroll=True)
    snapshot('restaurant-detail-channels')
    top(); snapshot('restaurant-detail-plan')
    hit('Закрыть')
    top(); hit('Зал',cls='android.widget.Button',scroll=True); assert_selected('Зал')
    verify_hall_pace()
    see('Чеки по всем каналам: 197',scroll=True)
    see('Каналы продаж · все',scroll=True)
    back(); see('Беляево,',exact=False,scroll=True); top()
    hit('Все каналы',cls='android.widget.Button'); assert_selected('Все каналы')
    check('current day restaurants, plan, checks and channels')
    back(); see('Последнее обновление: 15:03 МСК',scroll=True); check('Android Back restores overview')
    hit('Рестораны',cls='android.widget.Button'); hit('Сводка',cls='android.widget.Button'); see('Последнее обновление: 15:03 МСК',scroll=True); check('overview navigation')
    top(); hit('7 дней',scroll=True); assert_selected('7 дней')
    discount=find(lambda n: re.match(r'^Скидки, 18\s270\s₽', n.get('content-desc','')) is not None, 12, True)
    discount_caption=discount.get('content-desc','')
    assert re.fullmatch(r'Скидки, 18\s270\s₽, \+5\s970\s₽ · \+48,5%',discount_caption), discount_caption
    snapshot('discount-card-comparison')
    tap(discount); see('Скидки по ресторанам')
    see('За выбранные даты'); see('За период сравнения')
    assert any(re.match(r'^12\s300\s₽$', n.get('text','')) for n in nodes())
    hit('Закрыть'); check('weekly card shows delta; detail keeps exact prior total')
    top(); hit('Вчера',scroll=True); assert_selected('Вчера')
    discount=find(lambda n: re.match(r'^Скидки, 6\s743\s₽', n.get('content-desc','')) is not None, 12, True)
    assert re.fullmatch(r'Скидки, 6\s743\s₽, −757\s₽ · −10,1%',discount.get('content-desc','')), discount.attrib
    tap(discount); see('Скидки по ресторанам')
    see('За выбранные даты'); see('За период сравнения')
    assert any(re.match(r'^7\s500\s₽$', n.get('text','')) for n in nodes())
    hit('Закрыть'); check('yesterday card shows negative delta; detail keeps exact prior total')
    top(); hit('7 дней',scroll=True); assert_selected('7 дней')
    top(); hit('Все рестораны',scroll=True)
    hit('Беляево'); hit('Применить')
    see('Беляево',scroll=True)
    hit('Рестораны',cls='android.widget.Button')
    assert_selected('Сегодня')
    hit('Вчера',scroll=True); assert_selected('Вчера')
    row=find(desc('Беляево,',False,'android.widget.Button'),12,True)
    assert '10' in row.get('content-desc',''), row.attrib
    assert not any('Мега Белая Дача' in (n.get('content-desc','')+' '+n.get('text','')) for n in nodes())
    tap(row); see('Чеки: 58',scroll=True); back(); see('Беляево,',exact=False,scroll=True)
    top(); hit('Свои даты',scroll=True)
    see('Начало периода'); hit(('OK','ОК','Готово'))
    see('Конец периода'); hit(('OK','ОК','Готово'))
    see('Свои даты',scroll=True); assert_selected('Свои даты')
    hit('Рейтинг',cls='android.widget.Button'); assert_selected('Сегодня')
    see('Беляево',scroll=True)
    assert not any('Мега Белая Дача' in (n.get('content-desc','')+' '+n.get('text','')) for n in nodes())
    hit('Сводка',cls='android.widget.Button'); assert_selected('7 дней')
    see('Беляево',scroll=True)
    hit('Рестораны',cls='android.widget.Button'); assert_selected('Свои даты')
    check('one restaurant selection across tabs; independent periods and historical detail')
    restore_flow()
    logout_flow()
    unavailable_sessions()
def verify_hall_pace():
    see('Темп дневного плана',scroll=True)
    see('История: 1 из 3 · нужно 2',scroll=True)
    top()
    row=find(desc('Беляево,',False,'android.widget.Button'),8,True)
    card=row.get('content-desc','')
    assert re.search(r'218\s000\s₽.*103,8%.*\+8\s000\s₽',card), row.attrib
    snapshot('hall-today')
    tap(row)
    see('На 14:37 МСК',scroll=True); see('План к этому времени',scroll=True)
    see('План на день',scroll=True); see('План по часам',scroll=True)
    see('Из них к 14:37',scroll=True)
    top(); snapshot('hall-detail')
    check('hall pace compares the same iiko minute with the split day plan')

def preview_restaurants():
    initial_start(); login_valid()
    hit('Рестораны',cls='android.widget.Button')
    see('Беляево,',exact=False,retries=8)
    see('Все каналы')
    snapshot('restaurants')
    hit('Беляево,',exact=False,cls='android.widget.Button')
    see('Факт'); see('План к этому времени'); see('Чеки: 197',scroll=True)
    top(); snapshot('restaurant-detail')
    hit('Закрыть')
    hit('Вчера')
    row=find(desc('Беляево,',False,'android.widget.Button'),8)
    assert '10' in row.get('content-desc',''), row.attrib
    snapshot('restaurants-yesterday')
    top(); hit('Сегодня',cls='android.widget.Button',scroll=True)
    hit('Зал',cls='android.widget.Button',scroll=True)
    verify_hall_pace()

if MODE=='normal':
    shell('wm','size','400x800'); shell('wm','density','160'); shell('settings','put','system','font_scale','1.0')
else:
    W,H=320,740
    shell('wm','size','320x740'); shell('wm','density','160'); shell('settings','put','system','font_scale','1.5')
shell('logcat','-c')
if os.environ.get('WOKKER_QA_PREVIEW')=='1': preview_restaurants()
else: run()
probe=shell('logcat','-d','-s','WokkerFontQA:E','*:S')
assert 'layout overflow' not in probe, probe
check('native typography: no layout text overflow or ellipsis')
