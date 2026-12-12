"""Synthetic fixtures only. No production host, credentials or signed release artifact."""
import json
import os
import re
import subprocess as sp
import sys
import time
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse

ROOT = '/api/wokker/native/v1'
TOKEN = 'wn1.1780000000.' + 'A' * 43
PORT = 39147
PEERS = [{'name': 'Точка А', 'key': 'a'}, {'name': 'Точка Б', 'key': 'b'}]

class Fixture(BaseHTTPRequestHandler):
    enabled = False

    def send(self, code, payload):
        data = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def report(self, command):
        if not type(self).enabled or self.headers.get('Authorization') != 'Bearer ' + TOKEN:
            self.send(401, {'error': 'unauthorized'})
            return
        if command == 'workspace':
            self.send(200, {'name': 'Демо', 'role': 'hr', 'modules': ['sales']})
        elif command == 'sales/restaurants':
            self.send(200, {'restaurants': PEERS})
        elif command == 'sales/overview':
            self.send(200, {'has_data': True, 'turnover': 62000, 'previous_turnover': 53000,
                            'live_today': {'turnover': 63000, 'loaded_at': '15:20'},
                            'metrics': {'checks': 20, 'avg_check': 3100}})
        elif command == 'sales/plans':
            self.send(200, {'success': True, 'data': {'intraday': False, 'days': 1, 'hall_configured': True,
                            'restaurants': [{'name': 'Точка А', 'actual': 200, 'plan': 400,
                                             'actual_days': 1, 'plan_days': 1}]}})
        elif command == 'sales/rating':
            self.send(200, {'configured': True, 'period_goal': 8,
                            'rows': [{'name': 'Точка А', 'quantity': 7}, {'name': 'Точка Б', 'quantity': None}]})
        elif command == 'logout':
            type(self).enabled = False
            self.send(200, {'ok': True})
        else:
            self.send(404, {})

    def do_GET(self):
        path = urlparse(self.path).path
        self.report(path.removeprefix(ROOT + '/'))

    def do_POST(self):
        path = urlparse(self.path).path.removeprefix(ROOT + '/')
        raw = self.rfile.read(int(self.headers['Content-Length']))
        payload = json.loads(raw)
        if path != 'login':
            self.report(path)
        elif payload == {'login': 'fixture12', 'password': 'testOnly42'}:
            type(self).enabled = True
            self.send(200, {'access_token': TOKEN, 'token_type': 'Bearer', 'expires_in': 43200})
        else:
            self.send(401, {'error': 'invalid_credentials'})

def run_ui(adb):
    def shell(*args):
        return sp.check_output([adb, 'shell', *args], timeout=30)

    def nodes():
        dump = '/sdcard/wokker.xml'
        for _ in range(4):
            shell('rm', '-f', dump)  # Never read an older successful snapshot.
            try:
                shell('uiautomator', 'dump', dump)
                return list(ET.fromstring(shell('cat', dump)).iter('node'))
            except (sp.CalledProcessError, ET.ParseError):
                time.sleep(.5)  # Android can have no UI root mid-transition.
        raise AssertionError('No fresh UI hierarchy after four attempts')

    def bounds(node):
        return tuple(map(int, re.findall(r'\d+', node.get('bounds', ''))))

    def lookup(label, scroll_login=False):
        visible = []
        for _ in range(5):
            visible = nodes()
            for n in visible:
                if label.casefold() in (n.get('text', '').casefold(), n.get('content-desc', '').casefold()):
                    a, b, c, d = bounds(n)
                    assert 0 <= a < c <= 320 and b < d, (label, (a, b, c, d))
                    return n
            if scroll_login:
                scroller = next((n for n in visible if n.get('class') == 'android.widget.ScrollView'), None)
                if scroller is not None:
                    left, top, right, bottom = bounds(scroller)
                    x = (left + right) // 2
                    shell('input', 'swipe', str(x), str(bottom - 35), str(x), str(top + 50), '350')
            time.sleep(.5)
        raise AssertionError(('Visible control missing', label, [(n.get('text'), n.get('bounds')) for n in visible if n.get('text')]))

    def tap(label, scroll_login=False):
        a,b,c,d=bounds(lookup(label, scroll_login))
        shell('input','tap',str((a+c)//2),str((b+d)//2))
        time.sleep(.35)

    real = os.getenv('NATIVE_CI_POSTGRES') == '1'

    def sign_in(login):
        lookup('Вход для сотрудников')
        tap('Рабочий логин'); shell('input','text',login)
        tap('Рабочий пароль'); shell('input','text','testOnly42')
        shell('input','keyevent','4')
        tap('Войти', scroll_login=True); lookup('Разделы')

    def sign_out():
        tap('Выйти из Wokker'); tap('Выйти'); lookup('Вход для сотрудников')

    # First launch at 320 dp/150%: hint text, accessible native fields and visible CTA.
    lookup('Вход для сотрудников')
    assert lookup('Рабочий логин').get('class') == 'android.widget.EditText'
    assert lookup('Рабочий пароль').get('password') == 'true'
    lookup('Логин'); lookup('Пароль')
    tap('Войти', scroll_login=True); lookup('Укажите рабочий логин и пароль.', scroll_login=True)

    # Hardware Enter invokes the same forward/submit handlers as IME Next/Done.
    tap('Рабочий логин'); shell('input','text','nobody01')
    shell('input','keyevent','66')
    assert lookup('Рабочий пароль', scroll_login=True).get('focused') == 'true'
    shell('input','text','incorrect123')
    shell('input','keyevent','66')
    lookup('Проверьте рабочий логин и пароль.', scroll_login=True)
    lookup('Пароль')  # Password must be cleared upon failure.
    sign_in('dem01' if real else 'fixture12')
    assert all(n.get('text') not in ('Админ-панель','Личный кабинет','Заказы') for n in nodes())
    tap('Sales')
    if real:
        tap('Вчера')
        lookup('Товарооборот')
        assert any(re.sub(r'\s+', '', n.get('text', '')) == '62000₽' for n in nodes())
    else:
        lookup('Товарооборот сейчас')
    tap('Рейтинг'); lookup('Цель на ресторан')
    if real:
        lookup('8 шт.')
    tap('Допы'); lookup('Цель на ресторан')
    if real:
        lookup('6 шт.')
    tap('Сводка'); tap('Все рестораны'); lookup('Точка А')
    if real:
        assert all(n.get('text') != 'Точка Б' for n in nodes())
    tap('Отмена')
    tap('Рестораны')
    if real:
        tap('Вчера')
        lookup('77,5% плана')
    lookup('Точка А')
    tap('‹ К разделам'); sign_out()
    if real:
        sign_in('dem02')
        lookup('Для этой учётной записи нет подключённых разделов.')
        assert all(n.get('text') not in ('Sales','Админ-панель') for n in nodes())
        sign_out()
    print('PASS: Android 35, 320dp / 150% font scale:', 'real API + PostgreSQL' if real else 'mock API')

if __name__ == '__main__':
    if sys.argv[1] == 'server':
        HTTPServer(('127.0.0.1', PORT), Fixture).serve_forever()
    else:
        run_ui(sys.argv[2])
