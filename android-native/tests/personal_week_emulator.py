"""Native personal schedule UI scenario, synthetic API and dedicated emulator only.

Start: python android-native/tests/personal_week_emulator.py server
Then: adb reverse tcp:39147 tcp:39147
With the existing CI-localhost test build installed (not a signed production APK):
python android-native/tests/personal_week_emulator.py ui adb
"""
from datetime import date, timedelta
from http.server import ThreadingHTTPServer
import json
import os
import re
import subprocess as sp
import sys
import time
from urllib.request import urlopen
import xml.etree.ElementTree as ET

from emulator_fixture import Fixture, PORT

class PersonalFixture(Fixture):
    reads = []
    revoked = False

    def do_GET(self):
        if self.path == '/__personal_state':
            self.send(200, {'reads': type(self).reads})
            return
        if self.path == '/__personal_revoke':
            type(self).revoked = True
            self.send(200, {'ok': True})
            return
        return super().do_GET()

    def report(self, command, payload=None):
        cls = type(self)
        if command in ('workspace', 'personal-week/current', 'personal-week/next'):
            if not cls.enabled or not cls.token or self.headers.get('Authorization') != 'Bearer ' + cls.token:
                self.send(401, {'error': 'unauthorized'})
                return
            if command == 'workspace':
                self.send(200, {'name':'Демо','role':'employee',
                    'modules': [] if cls.revoked else ['personal_week'],
                    'home':{'tiles': [] if cls.revoked else ['schedule'], 'preview_tiles':[],
                            'position':'Повар горячего цеха','directory':True,'news':True}})
                return
            cls.reads.append(command)
            if cls.revoked:
                self.send(403, {'error':'forbidden'})
                return
            monday = date(2027,1,4)
            first = monday + timedelta(days=7 if command.endswith('/next') else 0)
            days = [{'date':(first+timedelta(days=i)).isoformat(),'shifts':None} for i in range(7)]
            days[0]['shifts']=[]
            if command.endswith('/current'):
                days[1]['shifts']=[[540,780],[540,840]]
                days[1]['assignments']=[{'start':540,'end':720,'restaurant':'Ереван Плаза','position':'Повар холодного цеха'},
                                       {'start':900,'end':1260,'restaurant':'Беляево','position':'Управляющий сменой'}]
                days[2]['shifts']=[[600,960]]
            else:
                days[1]['assignments']=[{'start':480,'end':780,'restaurant':'Кузьминки','position':'Повар холодного цеха'}]
            self.send(200, {'restaurant':'Метрополис','position':'Повар горячего цеха',
                            'today':monday.isoformat(),'days':days})
            return
        return super().report(command,payload)

def run_ui(adb):
    def shell(*args):
        return sp.check_output([adb,'shell',*args],timeout=30)
    def request(path):
        with urlopen(f'http://127.0.0.1:{PORT}/'+path,timeout=5) as reply:
            return json.load(reply)
    def nodes():
        dump='/sdcard/personal-week-test.xml'
        for _ in range(4):
            shell('rm','-f',dump)
            try:
                shell('uiautomator','dump',dump)
                return list(ET.fromstring(shell('cat',dump)).iter('node'))
            except (sp.CalledProcessError,ET.ParseError):
                time.sleep(.5)
        raise AssertionError('No fresh hierarchy')
    def bounds(node):
        return tuple(map(int,re.findall(r'\d+',node.get('bounds',''))))
    def lookup(label,scroll=False):
        for _ in range(9):
            for node in nodes():
                if label in (node.get('text'),node.get('content-desc')):
                    a,b,c,d=bounds(node)
                    if 0<=a<c<=width and 0<=b<d:return a,b,c,d
            if scroll:
                shell('input','swipe',str(width//2),str(height*3//4),str(width//2),str(height//3),'400')
            time.sleep(.3)
        raise AssertionError(('Missing visible text',label))
    def tap(label,scroll=False):
        a,b,c,d=lookup(label,scroll)
        shell('input','tap',str((a+c)//2),str((b+d)//2))
        time.sleep(.3)
    def home():
        shell('am','start','-n','ru.wokker.nativepilot/.MainActivity')
        lookup('Рабочий логин')
        tap('Рабочий логин'); shell('input','text','fixture12')
        tap('Рабочий пароль'); shell('input','text','testOnly42')
        tap('Войти',True)
        try:
            tap('Расписание',True)
        except AssertionError:
            for _ in range(4):shell('input','swipe',str(width//2),str(height//3),str(width//2),str(height*3//4),'350')
            tap('Моё расписание',True)

    assert request('__personal_state') == {'reads':[]},'Use a fresh dedicated fixture'
    for width,height,scale in [(390,844,'1.0'),(320,720,'1.5')]:
        shell('am','force-stop','ru.wokker.nativepilot')
        shell('pm','clear','ru.wokker.nativepilot')
        shell('wm','size',f'{width}x{height}')
        shell('wm','density','160')
        shell('settings','put','system','font_scale',scale)
        before=len(request('__personal_state')['reads'])
        home()
        lookup('Wokker расписание');lookup('Эта неделя');lookup('Следующая')
        lookup('Сегодня');lookup('Нет смены')
        lookup('Ближайшая смена',True)
        if os.environ.get('NATIVE_CI_VISUAL_DIR'):
            with open(os.path.join(os.environ['NATIVE_CI_VISUAL_DIR'],f'android-{width}-schedule-personal.png'),'wb') as output:
                output.write(sp.check_output([adb,'exec-out','screencap','-p'],timeout=20))
        lookup('09:00–12:00',True);lookup('Ереван Плаза',True)
        lookup('Повар холодного цеха',True)
        lookup('09:00–13:00',True);lookup('Метрополис',True)
        lookup('Повар горячего цеха',True)
        lookup('09:00–14:00',True)
        lookup('15:00–21:00',True);lookup('Беляево',True);lookup('Управляющий сменой',True)
        lookup('Не опубликовано',True)
        for _ in range(4):shell('input','swipe',str(width//2),str(height//3),str(width//2),str(height*3//4),'350')
        assert len(request('__personal_state')['reads'])==before+1
        tap('Следующая')
        lookup('08:00–13:00',True);lookup('Кузьминки',True)
        assert len(request('__personal_state')['reads'])==before+2
        for _ in range(4):shell('input','swipe',str(width//2),str(height//3),str(width//2),str(height*3//4),'350')
        tap('Эта неделя');lookup('Ближайшая смена',True)
        assert len(request('__personal_state')['reads'])==before+3
        print(f'PASS native personal week: {width} dp, font {scale}, same-start and cross-point shifts, publication states, 3 reads')
    request('__personal_revoke')
    for _ in range(4):shell('input','swipe','160','220','160','550','350')
    tap('Следующая')
    time.sleep(2)
    assert not any(node.get('text') in ('Wokker расписание','Ереван Плаза') for node in nodes())
    assert not any(node.get('text') in ('Расписание','Моё расписание') for node in nodes())
    print('PASS native personal access revocation')

if __name__=='__main__':
    if sys.argv[1]=='server':
        ThreadingHTTPServer(('127.0.0.1', PORT), PersonalFixture).serve_forever()
    else:
        run_ui(sys.argv[2])
