"""Synthetic fixtures only. No production host, credentials or signed release artifact."""
import base64
import datetime
import secrets
import statistics
import json
import os
import re
import subprocess as sp
import sys
import time
from threading import Event
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from urllib.request import urlopen
from zoneinfo import ZoneInfo

ROOT = '/api/wokker/native/v1'
PORT = 39147
PEERS = [{'name': 'Точка А', 'key': 'a'}, {'name': 'Точка Б', 'key': 'b'}, {'name': 'QA Север', 'key': 'north'}]

class Fixture(BaseHTTPRequestHandler):
    enabled = False
    token = None
    session_ttl = 43200
    workspace_mode = 200
    work_notice_allowed = True
    work_shift_cancelled = False
    work_notice_calls = 0
    daily_case = 'normal'
    workspace_calls = 0
    login_calls = 0
    entry_login_gate = Event()
    entry_workspace_gate = Event()
    entry_hold = False
    refresh_calls = 0
    many_restaurants = False
    overview_calls = 0
    perf = False
    directories = 0
    plans = 0
    ratings = 0
    rating_status = 200
    directory_answers = 0
    directory_gate = Event()
    priority_gate = Event()
    priority_test = False
    priority_overviews = priority_directories = priority_ratings = 0
    directory_mode = 'full'
    slow_directory = False
    orders_enabled = False
    territorial_design = False
    orders_submitted = False
    reject_first_order = True
    layout_role = False
    schedule_v7_role = None
    schedule_v7_calls = []
    layout_gate = Event()
    layout_reads = 0
    layout_control_pages = False
    layout_control_offsets = []

    def send(self, code, payload):
        data = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        if hasattr(self, 'overview_started'):
            elapsed = time.monotonic() - self.overview_started
            print(f'SALES_FIXTURE build_and_write_ms={elapsed*1000:.2f} bytes={len(data)}', flush=True)

    def report(self, command, payload=None):
        server = type(self)
        if not server.enabled or not server.token or self.headers.get('Authorization') != 'Bearer ' + server.token:
            self.send(401, {'error': 'unauthorized'})
            return
        if command == 'updates/push/work/open':
            server.work_notice_calls += 1
            if os.getenv("NATIVE_CI_NOTIFICATION_VERSION")=="1900001000":
                expected={'notice':'5','capability':'personal_schedule_point_v7'}
                self.send(200, {'notice': {'target':'personal_schedule','notice':'5','day':'2026-12-23',
                    'week':'current','capability':'personal_schedule_point_v7','restaurant':'Вторая точка',
                    'cancelled_at_point':server.work_shift_cancelled,
                    'point_shifts':[{'restaurant':'Вторая точка','position':'Горячий цех','start':900,'end':1020}]}
                    if server.work_notice_allowed and payload==expected else None})
                return
            shifts = [] if server.work_shift_cancelled else [[540,1020]]
            self.send(200, {'notice': {'target':'personal_schedule','notice':'5','day':'2026-12-20',
                'shifts':shifts} if server.work_notice_allowed and payload == {'notice':'5'} else None})
            return
        if command == 'workspace':
            server.workspace_calls += 1
            if server.entry_hold and not server.entry_workspace_gate.wait(15):
                self.send(503, {'error': 'fixture_gate_timed_out'})
                return
            if server.workspace_mode in (401,403,503):
                self.send(server.workspace_mode, {'error': 'fixture_access_denied'})
                return
            if os.getenv('NATIVE_CI_NOTIFICATION_VERSION')=='1900001000':
                self.send(200,{'name':'Демо','role':'employee','modules':['personal_week'],
                    'home':{'tiles':['schedule'],'preview_tiles':[],'directory':True,'news':False,'position':'Холодный цех'}})
                return
            if server.schedule_v7_role:
                role=server.schedule_v7_role
                self.send(200,{'name':'Демо','role':role,'modules':['team_schedule'],
                    'team_schedule_v7':True,'team_schedule_v7_single_restaurant':role=='manager','team_schedule_v7_facts':role=='owner',
                    'home':{'tiles':['team_schedule'],'preview_tiles':[],'directory':False,'news':False,
                            'position':'Управляющий сменой' if role=='manager' else 'HR'}})
                return
            if server.daily_case == 'legacy':
                self.send(200, {'name': 'Демо', 'role': 'owner', 'modules': ['sales']})
                return
            if server.territorial_design:
                self.send(200, {'name':'Алексей К.', 'role':'territory_manager',
                    'modules':['sales','orders_owner_read','control','team'],
                    'home':{'tiles':['orders','control','team','schedule','standards'],
                            'preview_tiles':['time','academy'], 'directory':True,'news':True,
                            'position':'Территориальный управляющий'}})
                return
            if server.layout_role:
                self.send(200, {'name':'Демо', 'role':'owner', 'modules':['sales','orders_owner_read','control','team'],
                    'home':{'tiles':['orders','control','team','schedule','time','academy','standards'],
                            'preview_tiles':[], 'directory':True,'news':True,'position':'Руководитель проекта'}})
                return
            self.send(200, {'name': 'Демо', 'role': 'manager' if server.orders_enabled else 'hr',
                'modules': ['sales','orders'] if server.orders_enabled else ['sales'], 'home': {
                'tiles': ['orders','control','schedule','standards','team','admin'], 'preview_tiles':['time','academy'],
                'directory': True, 'news': True, 'position': 'HR'}})
        elif command=='personal-week/current' and os.getenv('NATIVE_CI_NOTIFICATION_VERSION')=='1900001000':
            self.send(200,{'restaurant':'Домашняя точка','position':'Холодный цех','today':'2026-12-21',
                'days':[{'date':f'2026-12-{21+i}','shifts':[[600,840]] if i==2 else [],
                    'assignments':[{'restaurant':'Вторая точка','position':'Горячий цех','start':900,'end':1020}]
                        if i==2 and not server.work_shift_cancelled else []} for i in range(7)]})
        elif command=='team-schedule-v7' and server.schedule_v7_role:
            role=server.schedule_v7_role
            assert set(payload) in ({'date','plan_only'}, {'date','plan_only','restaurant'}, {'date'}, {'date','restaurant'}), payload
            server.schedule_v7_calls.append(payload)
            date=payload['date']
            datetime.date.fromisoformat(date)
            only=payload.get('plan_only',False) or role=='manager'
            assert role!='manager' or payload=={'date':date,'plan_only':True},payload
            def summary(key,name):
                return {'key':key,'name':name,'planned_count':2 if key=='a' else 0,
                        'confirmed_count':None if only else 1 if key=='a' else None,
                        'attendance_state':'plan_only' if only else 'partial' if key=='a' else 'waiting',
                        'observed_at':None}
            if 'restaurant' not in payload and role!='manager':
                self.send(200,{'date':date,'scope':'network','restaurants':[summary('a','Точка А'),summary('b','Точка Б')]})
                return
            key=payload.get('restaurant','a')
            assert key in ('a','b'),payload
            self.send(200,{'scope':'own' if role=='manager' else 'network','date':date,'restaurant_key':key,
                'summary':summary(key,'Точка А' if key=='a' else 'Точка Б'),
                'shifts':[{'employee':'Тестовый повар А','position':'Повар','start':540,'end':1020},
                    {'employee':'Тестовый повар Б','position':'Кассир','start':720,'end':1320}] if key=='a' else [],
                'attendance':{'state':'unavailable' if only else 'ready','mapped_only':not only,
                   'events':[] if only else [{'kind':'planned','shift_indexes':[0],'arrived_minute':540,'closed_minute':1020},
                       {'kind':'outside','name':'Сотрудник вне плана','position':'Кассир','arrived_minute':700}]}})
        elif command in ('control/registry','control/report') and server.layout_role:
            now=datetime.datetime.now(ZoneInfo('Europe/Moscow'))
            checks=[{'id':str(i),'restaurant':'Точка '+site,'title':title,'score':score,
                     'completed_at':(now-datetime.timedelta(days=ago)).isoformat()}
                    for i,(site,title,score,ago) in enumerate((
                        ('А','Контроль открытия',94,1),('Б','Соблюдение стандартов',88,2),
                        ('В','Чистота и хранение',76,10),('Б','Без оценки',None,12)),1)]
            if command=='control/registry':
                offset=payload.get('offset')
                assert payload=={'offset':offset} and offset in (0,50),payload
                server.layout_control_offsets.append(offset)
                if server.layout_control_pages:
                    checks.extend(dict(checks[0],id=str(n),title=f'Архивная проверка {n}',
                                       completed_at=(now-datetime.timedelta(days=40)).isoformat())
                                  for n in range(5,52))
                self.send(200,{'checks':checks[offset:offset+50],'more':len(checks)>offset+50})
            else:
                assert payload=={'id':'1'},payload
                self.send(200,{'check':checks[0],'sections':[
                    {'title':'Готовность ресторана','earned':47,'possible':50,'passed':9,'failed':1,'score':94}]})
        elif server.territorial_design and command == 'orders/owner_queue':
            assert payload == {'offset':0}, payload
            self.send(200, {'data':{'orders':[
                {'name':'Лидер','date':'2026-12-17','status':'submitted','received':4,'missing_count':1},
                {'name':'Лима','date':'2026-12-17','status':'approved','received':5,'missing_count':0},
                {'name':'Овощи','date':'2026-12-17','status':'submitted','received':3,'missing_count':2},
                {'name':'Мясо','date':'2026-12-16','status':'shared','received':5,'missing_count':0},
            ], 'assigned':True,'next_offset':None}})
        elif server.territorial_design and command == 'home/restaurants':
            self.send(200, {'items':[
                {'key':'a','name':'Северный','address':'Северная ул., 17','hours':'10:00 – 22:00','phone':'+7 (000) 000-01-01','map_org':'synthetic/123456'},
                {'key':'b','name':'Парк','address':'Парковая ул., 9','hours':'09:00 – 22:00','phone':'+7 (000) 000-02-02'},
                {'key':'c','name':'Центральный','address':'Центральная пл., 3','hours':'10:00 – 23:00'},
                {'key':'d','name':'Речной','address':'Речная наб., 21'},
                {'key':'e','name':'Южный','address':'Южный проспект, 14'},
            ]})
        elif server.territorial_design and command == 'team':
            self.send(200, {'items':[
                {'full_name':'Анна Л.','position':'Управляющий смены','restaurant_name':'Северный'},
                {'full_name':'Илья К.','position':'Повар горячего цеха','restaurant_name':'Северный'},
                {'full_name':'Ева С.','position':'Кассир','restaurant_name':'Северный'},
                {'full_name':'Денис Т.','position':'Управляющий смены','restaurant_name':'Парк'},
                {'full_name':'Антон Р.','position':'Повар холодного цеха','restaurant_name':'Парк'},
            ], 'has_more':False})
        elif command.startswith('orders/') and server.orders_enabled:
            day = datetime.datetime.now(ZoneInfo('Europe/Moscow')).date().isoformat()
            action=command.split('/')[-1]
            if action=='setup':
                assert payload=={}, payload
                result={'today':day,'restaurants':PEERS[:2]}
            elif action=='history':
                result={'orders':[{'batch':'1','restaurant':'b','restaurant_name':'Точка Б',
                        'supplier':7,'supplier_name':'Демо поставщик','date':day,'status':'submitted'}]
                        if server.orders_submitted else [], 'next_offset':None}
            else:
                assert payload.get('restaurant')=='b' and payload.get('date')==day, payload
                if action=='supplier_choices':
                    assert set(payload)=={'date','restaurant'}, payload
                    result={'available':[{'id':7,'name':'Демо поставщик'}],'locked':[]}
                elif action=='form':
                    assert payload.get('supplier')==7, payload
                    result={'catalog':[{'sku':'RICE','name':'Рис','unit':'кг'}],
                            'version':'fixture','replacement_of':None,'quantities':{},'locked':False}
                elif action=='submit':
                    assert payload=={'restaurant':'b','supplier':7,'date':day,'version':'fixture',
                                     'replacement_of':None,'quantities':{'RICE':'2'}}, payload
                    assert not server.orders_submitted, 'Duplicate client submission'
                    if server.reject_first_order:
                        server.reject_first_order=False
                        self.send(400,{'error':'fixture_validation'})
                        return
                    server.orders_submitted=True
                    result={'submitted':True}
                else:
                    self.send(404,{'error':'fixture_missing'})
                    return
            self.send(200,{'data':result})
        elif command == 'home/restaurants':
            self.send(200, {'items':[{'name':'Точка А','key':'a','address':'Демо, 1','hours':'10:00–21:00','phone':'+7 000 000-00-00'}]})
        elif command == 'home/news':
            self.send(200, {'item':{'title':'Синтетическая новость', 'published_at': '2026-12-13T10:00:00+00:00'}})
        elif command == 'sales/restaurants':
            if server.priority_test:
                server.priority_directories += 1
            if type(self).perf:
                mode = type(self).directory_mode
                type(self).directories += 1
                type(self).directory_gate.wait(15)
                type(self).directory_answers += 1
                if mode in ('401', '403'):
                    self.send(int(mode), {'error': 'unauthorized'})
                else:
                    self.send(200, {'restaurants': [] if mode == 'empty' else PEERS})
                return
            if type(self).slow_directory:
                type(self).slow_directory = False
                time.sleep(8)
            self.send(200, {'restaurants': PEERS})
        elif command == 'sales/overview':
            if server.priority_test and not (payload or {}).get('mobile_refresh'):
                server.priority_overviews += 1
                if not server.priority_gate.wait(15):
                    self.send(503, {'error': 'priority_gate_timed_out'})
                    return
                self.overview_started = time.monotonic()
            if server.layout_role and (payload or {}).get('period')=='1d' and not (payload or {}).get('mobile_refresh'):
                server.layout_reads += 1
                if not server.layout_gate.wait(15):
                    self.send(503,{'error':'fixture_gate_timed_out'})
                    return
            day = datetime.datetime.now(ZoneInfo('Europe/Moscow')).date().isoformat()
            case = server.daily_case
            if case in ('empty', 'unknown', 'stale', 'discount') and payload.get('period') == '1d':
                stamp = (datetime.date.fromisoformat(day) - datetime.timedelta(days=1)).isoformat() if case == 'stale' else day
                value = None if case == 'unknown' else 99800 if case == 'stale' else 0
                live = {'date': stamp, 'loaded_at': '00:13', 'turnover': value, 'closed_revision': case}
                if case == 'empty':
                    live['confirmed_empty'] = True
                self.send(200, {'has_data': value is not None, 'date_from': stamp, 'date_to': stamp,
                    'turnover': value, 'cutoff_hour': 0, 'live_today': live, 'discount_month': {'current': .048},
                    'metrics': {'checks': None if value is None else 1 if case == 'discount' else 0,
                        'discount_share': None if value is None else .037 if case == 'discount' else 0}})
                return
            if (payload or {}).get('mobile_refresh') is True:
                assert payload.get('period') == '1d' and payload.get('mobile_summary') is True, payload
                type(self).refresh_calls += 1
                self.send(200, {'live_today': {'turnover': 65000, 'loaded_at': '15:21', 'date': day,
                    # Update the live figure without making fixture channels disappear mid-navigation.
                    'closed_revision': 'ci-closed-v1', 'channels': [
                        {'type': 'Зал', 'sales': 52000}, {'type': 'Доставка', 'sales': 6000},
                        {'type': 'Приложение', 'sales': 5000}, {'type': 'Киоск', 'sales': 2000}]}})
                return
            type(self).overview_calls += 1
            prior = (datetime.date.fromisoformat(day) - datetime.timedelta(days=7)).isoformat()
            by_channel_checks = None if (payload or {}).get('period') == 'yesterday' else 20
            channels = ['hall', 'delivery', 'app', 'kiosk']
            points = []
            for n in range(1, 16):
                current = {'sales': 2000 + 300*n, 'checks': n, 'avg_check': 300+n, 'discount_share': n/100}
                previous = {'sales': 1900 + 290*n, 'checks': n-1, 'avg_check': 298+n, 'discount_share': max(0,n-2)/100}
                for key in channels:
                    current[key], previous[key] = 100*n, 99*n
                    current[key+'_checks'], previous[key+'_checks'] = n,n-1
                points.append({'name': f'Точка {n:02d}', 'current': current if n != 15 else {},
                               'previous': previous if n != 15 else {}})
            self.send(200, {'has_data': True, 'turnover': 62000, 'previous_turnover': 53000,
                            'cutoff_hour': 15 if (payload or {}).get('period') == '1d' else None,
                            'live_today': {'turnover': 63000, 'loaded_at': '15:20', 'date': day,
                                           'closed_revision': 'ci-closed-v1', 'channels': [{'type': 'Зал', 'sales': 50000},
                                           {'type': 'Доставка', 'sales': 6000}, {'type': 'Приложение', 'sales': 5000}, {'type': 'Киоск', 'sales': 2000}]},
                            'timeline': [{'label': f'{hour}:00', 'actual': actual, 'previous': past}
                                         for hour,actual,past in [(10,8000,6000),(11,10000,8000),(12,12000,11000),(13,16000,14000),(14,16000,14000)]],
                            'channels': [{'key': 'hall', 'turnover': 49000, 'previous': 49000, 'checks': by_channel_checks, 'previous_checks': 19}]
                                        + [{'key': key, 'turnover': sales, 'previous': 1000, 'checks': 0, 'previous_checks': 1}
                                           for key,sales in zip(channels[1:], [6000,5000,2000])],
                            'comparisons': points, 'date_from': day, 'date_to': day,
                            'previous_date_from': prior, 'previous_date_to': prior,
                            'discount_month': {'current': .043, 'previous': .021, 'matched': 14, 'total': 15, 'restaurants': points,
                                'start': day, 'end': day, 'previous_start': prior, 'previous_end': prior},
                            'previous_metrics': {'checks': 19, 'avg_check': 2789, 'discount_share': .012},
                            'metrics': {'checks': 20, 'avg_check': 3100, 'discount_share': .034}})
        elif command == 'sales/plans':
            restaurant = PEERS[0]
            if type(self).perf:
                type(self).plans += 1
                time.sleep(6)
                keys = (payload or {}).get('restaurant_keys', [])
                if keys:
                    restaurant = next(row for row in PEERS if row['key'] == keys[0])
            day = datetime.datetime.now(ZoneInfo('Europe/Moscow')).date().isoformat()
            today = (payload or {}).get('date_from') == day
            points = ([{'name': f'Точка {i:02}', 'key': f'demo{i}'} for i in range(1, 16)]
                      if self.many_restaurants else [restaurant])
            self.send(200, {'success': True, 'data': {'intraday': today, 'days': 1, 'hall_configured': True,
                            'restaurants': [{**point, 'actual': 200, 'plan': 400,
                                             'actual_days': 1, 'plan_days': 1,
                                             'pace': {'as_of': '13:20', 'history_days': 3, 'actual': 200, 'plan_to_now': 400,
                                                      'hourly_plan': [0]*12 + [200, 200] + [0]*10}} for point in points]}})
        elif command == 'sales/rating':
            if server.priority_test:
                server.priority_ratings += 1
            if type(self).rating_status != 200:
                self.send(type(self).rating_status, {'error': 'rating_denied'})
                return
            if type(self).perf:
                type(self).ratings += 1
                time.sleep(6)
            enabled = (payload or {}).get('category') != 'lemonades'
            points = ([{'name': f'Точка {i:02}', 'quantity': 20-i} for i in range(1, 16)]
                      if self.many_restaurants else [{'name': 'Точка А', 'quantity': 7},
                           {'name': 'Точка Б', 'quantity': None}, {'name': 'QA Север', 'quantity': 9}])
            self.send(200, {'configured': enabled, 'period_goal': 8 if enabled else None,
                            'rows': points if enabled else []})
        elif command == 'logout':
            type(self).enabled = False
            self.send(200, {'ok': True})
        else:
            self.send(404, {})

    def do_GET(self):
        path = urlparse(self.path).path
        if path.startswith('/__fixture_schedule_v7_'):
            mode=path.removeprefix('/__fixture_schedule_v7_')
            if mode!='state':
                assert mode in ('manager','owner','off')
                type(self).schedule_v7_role=None if mode=='off' else mode
                type(self).schedule_v7_calls=[]
            self.send(200,{'calls':type(self).schedule_v7_calls})
            return
        if path in ('/__fixture_vitrine_on','/__fixture_vitrine_off'):
            type(self).vitrine = path.endswith('_on')
            self.send(200, {'ok': True})
            return
        if path == '/api/portal/mobile/vitrine':
            start=1797714000000
            self.send(200, {'enabled':getattr(type(self),'vitrine',False),'version':1,
                'theme':'wokker-winter-2026-vitrine-v1','startsAtMs':start,'endsAtMs':None,
                'serverNowMs':start,'validUntilMs':start+60000})
            return
        if path.startswith('/__fixture_daily_'):
            case = path.removeprefix('/__fixture_daily_')
            assert case in ('normal','legacy','empty','unknown','discount','stale')
            type(self).daily_case = case
            self.send(200, {'case': case})
            return
        if path.startswith('/__fixture_rating_status_'):
            mode = int(path.removeprefix('/__fixture_rating_status_'))
            assert mode in (200,401,403)
            type(self).rating_status = mode
            self.send(200, {'status': mode})
            return
        if path.startswith('/__fixture_workspace_'):
            mode = int(path.removeprefix('/__fixture_workspace_'))
            assert mode in (200,401,403,503)
            type(self).workspace_mode = mode
            self.send(200, {'status': mode})
            return
        if path.startswith('/__fixture_session_ttl_'):
            ttl = int(path.removeprefix('/__fixture_session_ttl_'))
            assert ttl in (30,43200)
            type(self).session_ttl = ttl
            self.send(200, {'ttl': ttl})
            return
        if path.startswith('/__fixture_entry_'):
            server = type(self)
            command = path.removeprefix('/__fixture_entry_')
            if command == 'hold':
                server.entry_login_gate.clear()
                server.entry_workspace_gate.clear()
                server.entry_hold = True
            elif command == 'login':
                server.entry_login_gate.set()
            elif command == 'release':
                server.entry_hold = False
                server.entry_login_gate.set()
                server.entry_workspace_gate.set()
            else:
                raise AssertionError(command)
            self.send(200, {'ok': True})
            return
        if path == '/__fixture_cancel_shift':
            type(self).work_shift_cancelled = True
            self.send(200, {'ok': True})
            return
        if path == '/__fixture_work_notice_revoke':
            type(self).work_notice_allowed = False
            self.send(200, {'calls': type(self).work_notice_calls})
            return
        if path == '/__fixture_work_notice_state':
            self.send(200, {'calls': type(self).work_notice_calls})
            return
        if path == '/__fixture_session_state':
            self.send(200, {'workspace_calls': type(self).workspace_calls, 'login_calls': type(self).login_calls,
                            'enabled': type(self).enabled})
            return
        if path.startswith('/__fixture_sales_priority_'):
            server = type(self)
            command = path.removeprefix('/__fixture_sales_priority_')
            if command == 'hold':
                server.priority_test = True
                server.priority_overviews = server.priority_directories = server.priority_ratings = 0
                server.priority_gate.clear()
            elif command in ('release', 'off'):
                server.priority_gate.set()
                if command == 'off':
                    server.priority_test = False
            else:
                assert command == 'state', command
            self.send(200, {'overviews': server.priority_overviews,
                            'directories': server.priority_directories, 'ratings': server.priority_ratings})
            return
        if path.startswith('/__fixture_perf_on_'):
            server = type(self)
            server.perf = True
            server.directory_mode = path.removeprefix('/__fixture_perf_on_')
            server.directories = server.plans = server.ratings = server.directory_answers = 0
            server.directory_gate.clear()
            self.send(200, {'ok': True})
            return
        if path == '/__fixture_perf_release':
            type(self).directory_gate.set()
            self.send(200, {'ok': True})
            return
        if path in ('/__fixture_perf_off', '/__fixture_perf_state'):
            server = type(self)
            if path == '/__fixture_perf_off':
                server.perf = False
                server.directory_gate.set()
            self.send(200, {'directories': server.directories, 'plans': server.plans, 'ratings': server.ratings,
                            'directory_answers': server.directory_answers})
            return
        if path == '/__delay_next_directory':
            type(self).slow_directory = True
            self.send(200, {'ready': True})
            return
        if path == '/__fixture_many_restaurants':
            type(self).many_restaurants = True
            self.send(200, {'ready': True})
            return
        if path in ('/__fixture_layout_on','/__fixture_layout_off','/__fixture_layout_release',
                    '/__fixture_layout_state','/__fixture_layout_control_pages'):
            mode=path.removeprefix('/__fixture_layout_')
            if mode=='on':
                type(self).layout_role=True
                type(self).layout_reads=0
                type(self).layout_control_pages=False
                type(self).layout_control_offsets=[]
                type(self).layout_gate.clear()
            elif mode=='off':
                type(self).layout_role=False
                type(self).layout_gate.set()
            elif mode=='release':type(self).layout_gate.set()
            elif mode=='control_pages':type(self).layout_control_pages=True
            self.send(200,{'ready':True,'reads':type(self).layout_reads,
                           'control_offsets':type(self).layout_control_offsets})
            return
        if path == '/__fixture_orders':
            type(self).orders_enabled=True
            self.send(200,{'ready':True})
            return
        if path == '/__fixture_counter':
            self.send(200, {'calls': type(self).refresh_calls, 'overview_calls': type(self).overview_calls})
            return
        self.report(path.removeprefix(ROOT + '/'))

    def do_POST(self):
        path = urlparse(self.path).path.removeprefix(ROOT + '/')
        raw = self.rfile.read(int(self.headers['Content-Length']))
        payload = json.loads(raw)
        if path == 'sales/overview' and 'restaurant_key' in payload:
            assert payload['restaurant_key'] == 'a' and payload['mobile_summary'] is True and payload['channel'] == 'all', payload
            assert 'restaurant_keys' not in payload, payload
            if payload['period'] == 'custom':
                yesterday = (datetime.datetime.now(ZoneInfo('Europe/Moscow')).date() - datetime.timedelta(days=1)).isoformat()
                assert payload['date_from'] == payload['date_to'] == yesterday, payload
            else:
                assert payload['period'] == '1d' and 'date_from' not in payload and 'date_to' not in payload, payload
            self.report(path, payload)
        elif path == 'sales/overview' and payload.get('period') == 'custom':
            start, end = payload.get('date_from', ''), payload.get('date_to', '')
            assert start.endswith('-01') and end.endswith('-02') and start[:7] == end[:7], payload
            self.report(path, payload)
        elif path != 'login':
            self.report(path, payload)
        elif payload.get('login') in ('fixture12','fixture13') and payload.get('password')=='testOnly42' and set(payload)=={'login','password'}:
            server = type(self)
            server.territorial_design = payload['login']=='fixture13'
            server.login_calls += 1
            if server.entry_hold and not server.entry_login_gate.wait(15):
                self.send(503, {'error': 'fixture_gate_timed_out'})
                return
            server.enabled = True
            server.token = f'wn1.{int(time.time())}.{secrets.token_urlsafe(32)}'
            self.send(200, {'access_token': server.token, 'token_type': 'Bearer', 'expires_in': server.session_ttl})
        else:
            self.send(401, {'error': 'invalid_credentials'})

def run_ui(adb, normal_dock=False, entry_only=False, direct_update=False, tu_design=False, orders_only=False,
           vitrine_only=False, roster_v16=False, schedule_v7=False, schedule_v7_real=False, notification_version=None,
           sales_priority=None):
    viewport = 360 if tu_design or roster_v16 else (390 if normal_dock else 320)
    def shell(*args):
        return sp.check_output([adb, 'shell', *args], timeout=30)

    launcher_waited = False

    def nodes():
        nonlocal launcher_waited
        dump = '/sdcard/wokker.xml'
        for _ in range(4):
            shell('rm', '-f', dump)  # Never read an older successful snapshot.
            try:
                shell('uiautomator', 'dump', dump)
                tree = list(ET.fromstring(shell('cat', dump)).iter('node'))
                # A freshly booted API 35 emulator can put a launcher ANR over login.
                # Never acknowledge an ANR for the app under test.
                if not launcher_waited and any(n.get('package') == 'android' and
                        n.get('text') == "Quickstep isn't responding" for n in tree):
                    wait = next((n for n in tree if n.get('package') == 'android' and
                                 n.get('resource-id') == 'android:id/aerr_wait' and n.get('text') == 'Wait'), None)
                    if wait is not None:
                        launcher_waited = True
                        print('CI: waiting once for Quickstep', flush=True)
                        a,b,c,d = bounds(wait)
                        shell('input','tap',str((a+c)//2),str((b+d)//2))
                        continue
                return tree
            except (sp.CalledProcessError, ET.ParseError):
                time.sleep(.5)  # Android can have no UI root mid-transition.
        raise AssertionError('No fresh UI hierarchy after four attempts')

    def bounds(node):
        return tuple(map(int, re.findall(r'\d+', node.get('bounds', ''))))

    def lookup(label, scroll_login=False, *, wait_seconds=None):
        visible = []
        deadline = None if wait_seconds is None else time.monotonic() + wait_seconds
        attempts = 0
        while (attempts < 5 if deadline is None else attempts == 0 or time.monotonic() < deadline):
            attempts += 1
            visible = nodes()
            for n in visible:
                if label.casefold() in (n.get('text', '').casefold(), n.get('content-desc', '').casefold()):
                    a, b, c, d = bounds(n)
                    assert 0 <= a < c <= viewport and b < d, (label, (a, b, c, d))
                    return n
            if scroll_login:
                scroller = next((n for n in visible if n.get('class') == 'android.widget.ScrollView'), None)
                if scroller is not None:
                    left, top, right, bottom = bounds(scroller)
                    x = (left + right) // 2
                    # Expanded TU Home extends behind the fixed dock. Starting
                    # a gesture on the dock does not scroll the underlying page.
                    if any(n.get('text') == 'Главная' for n in visible):
                        bottom = min(bottom, top + (bottom - top) * 4 // 5)
                    shell('input', 'swipe', str(x), str(bottom - 35), str(x), str(top + 50), '350')
            time.sleep(.5)
        raise AssertionError(('Visible control missing', label, [(n.get('text'), n.get('bounds')) for n in visible if n.get('text')]))

    def tap(label, scroll_login=False):
        a,b,c,d=bounds(lookup(label, scroll_login))
        shell('input','tap',str((a+c)//2),str((b+d)//2))
        time.sleep(.35)

    shell('settings','put','system','screen_off_timeout','600000')
    real = os.getenv('NATIVE_CI_POSTGRES') == '1'

    if vitrine_only:
        assert not real
        def switch(value):
            with urlopen(f'http://127.0.0.1:{PORT}/__fixture_vitrine_{value}',timeout=5) as response:
                assert json.load(response)['ok']
        sp.check_call([adb,'logcat','-b','crash','-c'], timeout=15)
        shell('am','force-stop','ru.wokker.nativepilot')
        switch('on')
        try:
            shell('am','start','-n','ru.wokker.nativepilot/.MainActivity')
            lookup('С наступающим Новым годом!')
            lookup('Рабочий логин');lookup('Рабочий пароль')
            shell('input','keyevent','3')
            switch('off')
            shell('am','start','-n','ru.wokker.nativepilot/.MainActivity')
            lookup('Корпоративная система сети ресторанов')
            assert not any(n.get('text')=='С наступающим Новым годом!' for n in nodes())
            # The compact 320-dp scenario never mounts the gifts. Exercise the
            # wider seasonal login where resizing for IME can remove its sibling.
            shell('am','force-stop','ru.wokker.nativepilot')
            viewport = 390
            shell('wm','size','390x844')
            shell('settings','put','system','font_scale','1.0')
            switch('on')
            shell('am','start','-n','ru.wokker.nativepilot/.MainActivity')
            lookup('С наступающим Новым годом!')
            for _ in range(2):
                tap('Рабочий логин')
                shell('input','keyevent','4')
                lookup('С наступающим Новым годом!')
            shell('input','keyevent','3')
            switch('off')
            shell('am','start','-n','ru.wokker.nativepilot/.MainActivity')
            lookup('Корпоративная система сети ресторанов')
            crash=sp.check_output([adb,'logcat','-d','-b','crash'], timeout=20).decode(errors='replace')
            assert 'Process: ru.wokker.nativepilot,' not in crash, crash
            print('PASS: compact and wide native Vitrine, keyboard relayout and denied lease on resume')
        finally:
            switch('off')
            shell('wm','size','320x720')
            shell('settings','put','system','font_scale','1.5')
        return

    tu_session = False

    def home_visible():
        lookup('Wokker' if tu_session else 'Разделы')

    def sign_in(login, expected='Разделы', *, profile=False):
        nonlocal tu_session
        tu_session = login in ('dem01','fixture13')
        lookup('Вход для сотрудников')
        tap('Рабочий логин'); shell('input','text',login)
        tap('Рабочий пароль'); shell('input','text','testOnly42')
        shell('input','keyevent','4')
        if profile:
            a,b,c,d = bounds(lookup('Войти', scroll_login=True))
            started = time.monotonic()
            shell('input','tap',str((a+c)//2),str((b+d)//2))
        else:
            tap('Войти', scroll_login=True)
        if expected=='Разделы': home_visible()
        else: lookup(expected)
        if profile:
            return time.monotonic() - started

    def sign_out():
        tap('Профиль'); tap('Выйти из Wokker',scroll_login=True); tap('Выйти'); lookup('Вход для сотрудников')

    def assert_profile(position, *, territory=False, team=False):
        tap('Профиль')
        lookup(position)
        lookup('Моя территория' if territory else 'Моя работа')
        visible=nodes()
        assert any(n.get('text')=='Моя команда' or n.get('content-desc')=='Моя команда' for n in visible)==team
        lookup('Приложение',scroll_login=True)
        assert any(n.get('text','').startswith('Версия ') for n in nodes()), 'installed version missing'
        lookup('Выйти из Wokker',scroll_login=True)
        shell('input','keyevent','4')
        lookup('Разделы')

    if schedule_v7_real:
        assert real
        sign_in('dem01');tap('Wokker расписание',scroll_login=True)
        lookup('Моя территория · 1');lookup('Точка А');lookup('План: 1')
        assert not any(n.get('text')=='Точка Б' for n in nodes())
        # The real fixture retains historical source marks and deliberately
        # sets stale feature flags ON. The retired server must not advertise
        # or render the old measured attendance controls.
        tap('Точка А');lookup('Тестовый повар А',scroll_login=True)
        assert not any(n.get('text') in ('Показать явки за эту дату','Приход 00:00','Явки без привязки к смене') for n in nodes())
        shell('input','keyevent','4');lookup('Моя территория · 1')
        shell('input','keyevent','4');sign_out()
        sign_in('dem03');tap('Wokker расписание',scroll_login=True)
        lookup('Точка А');plan_start=time.monotonic();tap('Точка А');lookup('Тестовый повар А',scroll_login=True)
        print('Isolated emulator plan observed ms:', round((time.monotonic()-plan_start)*1000))
        assert not any(n.get('text') in ('Показать явки за эту дату','Приход 00:00','Явки без привязки к смене') for n in nodes())
        shell('input','keyevent','4');lookup('Точка А');shell('input','keyevent','4');sign_out()
        sign_in('dem04');tap('Wokker расписание',scroll_login=True);lookup('Мой ресторан');lookup('Ресторан Икс')
        lookup('Тестовый повар Икс',scroll_login=True)
        assert not any(n.get('text') in ('Точка Б','Показать явки за эту дату','Все рестораны') for n in nodes())
        shell('input','keyevent','4');sign_out()
        sign_in('dem02')
        assert not any(n.get('text')=='Wokker расписание' for n in nodes())
        sign_out()
        print('PASS: V7 native actual API + PostgreSQL, TU and superadmin scoped plans with retired iiko controls, own manager, employee denial')
        return
    if schedule_v7:
        assert not real
        def capture(name):
            target=os.environ.get('NATIVE_CI_VISUAL_DIR')
            if target:
                with open(os.path.join(target,name+'.png'),'wb') as output:
                    output.write(sp.check_output([adb,'exec-out','screencap','-p'],timeout=20))
        def state(mode):
            with urlopen(f'http://127.0.0.1:{PORT}/__fixture_schedule_v7_{mode}',timeout=3) as response:
                return json.load(response)['calls']
        state('owner')
        try:
            sign_in('fixture12')
            tap('Wokker расписание',scroll_login=True)
            lookup('Точка А');lookup('Точка Б',scroll_login=True);capture(f'android-{viewport}-schedule-v7-territory')
            assert len(state('state'))==1 and state('state')[0]['plan_only'] is True
            tap('Точка А',scroll_login=True);lookup('Тестовый повар А',scroll_login=True)
            assert len(state('state'))==2
            tap('Показать явки за эту дату',scroll_login=True)
            lookup('Приход 09:00',scroll_login=True)
            lookup('Вне расписания',scroll_login=True);capture(f'android-{viewport}-schedule-v7-detail')
            assert len(state('state'))==3 and 'plan_only' not in state('state')[-1]
            shell('input','keyevent','4');lookup('Точка А')
            shell('input','keyevent','4');sign_out()
            state('manager')
            sign_in('fixture12')
            tap('Wokker расписание',scroll_login=True);lookup('Мой ресторан')
            lookup('Тестовый повар А',scroll_login=True);capture(f'android-{viewport}-schedule-v7-own')
            assert len(state('state'))==1 and state('state')[0]['plan_only'] is True
            assert not any(n.get('text') in ('Все рестораны','Показать явки за эту дату','Точка Б') for n in nodes())
            shell('input','keyevent','4');sign_out()
            print('PASS: V7 native mock contract, explicit facts, scope own, one request per screen transition')
        finally:
            state('off')
        return
    if roster_v16:
        assert real
        sign_in('dem01')
        tap('Wokker Расписание', scroll_login=True)
        lookup('Тестовый повар А')
        assert not any(n.get('text') == 'Явки iiko · выбрать дату' for n in nodes())
        tap('Ресторан: Точка А')
        assert not any(n.get('text') == 'Точка Б' for n in nodes())
        tap('Отмена')
        tap('На портал')
        sign_out()

        sign_in('dem03')
        tap('Wokker Расписание', scroll_login=True)
        lookup('Тестовый повар А')
        tap('Ресторан: Точка А')
        tap('Точка Б')
        lookup('Тестовый повар Б')
        tap('Ресторан: Точка Б')
        tap('Точка А')
        lookup('Тестовый повар А')
        assert not any(n.get('text') == 'Подтверждённые отметки iiko' for n in nodes())
        assert not any(n.get('text') in ('Явки iiko · выбрать дату','Приход 00:00',
            'Тестовый повар А · отметка за день, несколько смен','Подтверждённые отметки iiko') for n in nodes())
        print('PASS: Android 1.0.5 (16), выбор ресторана, матрица ТУ/суперадмин, план PostgreSQL без устаревших явок iiko')
        return

    def home_layout(width):
        def state(mode):
            with urlopen(f'http://127.0.0.1:{PORT}/__fixture_layout_{mode}', timeout=3) as response:
                response=json.load(response);assert response['ready'];return response
        state('on')
        try:
            sign_in('fixture12');lookup('Загружаем данные Sales…')
            # Joining the pending read must not start a second request.
            tap('Sales');state('release');amount(63000)
            assert state('state')['reads']==1, state('state')
            tap('Ещё');tap('Вернуться на портал')
            lookup('Сегодня к 15:20 МСК')
            after_workspace=state('state')
            assert after_workspace['reads']==2, after_workspace
            order,control=map(lambda label: bounds(lookup(label)),('Заказы','Wokker Control'))
            team=bounds(lookup('Моя команда'))
            assert order[1]==control[1] and order[2]<control[0] and team[1]>order[1], (order,control,team)
            snapshot(f'android-{width}-wokker-layout-owner')
            tap('Рестораны');lookup('Точка А');snapshot(f'android-{width}-wokker-layout-directory')
            tap('Профиль');lookup('Руководитель проекта');snapshot(f'android-{width}-wokker-layout-profile')
            tap('Главная');lookup('Сегодня к 15:20 МСК')
            assert state('state')['reads']==after_workspace['reads'], state('state')
            print(f'PASS: Home overview {width}: cold tap joined one read; returning reverified grants; portal tabs reused it')
            a,b,c,d=bounds(lookup('Wokker Control',scroll_login=True))
            started=time.monotonic()
            shell('input','tap',str((a+c)//2),str((b+d)//2))
            lookup('Средняя оценка: 86,0%')
            elapsed_ms=round((time.monotonic()-started)*1000)
            lookup('Обзор')
            assert state('state')['control_offsets']==[0], state('state')
            print(f'PASS: Control {width}: tap to visible results {elapsed_ms} ms including ADB/UIAutomator; one loopback registry request')
            assert not any(n.get('text') in ('На портал','Начать проверку','Скачать PDF','Задачи') for n in nodes())
            snapshot(f'android-{width}-journal-overview')
            tap('+  Фильтры');tap('7 дней');lookup('Средняя оценка: 91,0%')
            tap('Аудиты');lookup('Контроль открытия')
            snapshot(f'android-{width}-journal-audits')
            tap('Контроль открытия');lookup('Итоговый отчёт');lookup('Баллы: 47 / 50')
            snapshot(f'android-{width}-journal-report')
            tap('К отчётам',scroll_login=True);lookup('Контроль открытия')
            tap('Профиль');lookup('На портал')
            snapshot(f'android-{width}-journal-profile')
            tap('На портал');lookup('Разделы')
            print(f'PASS: Control {width}: completed-only journal, unscored row, 30/7-day filters, audit, profile and portal')
            if width==320:
                state('control_pages')
                tap('Wokker Control',scroll_login=True)
                lookup('Обзор по последним 50 проверкам. Остальные в «Аудитах».')
                lookup('Средняя оценка: 86,0%')
                tap('Аудиты');lookup('Контроль открытия')
                # A legitimate 50-row first page; fling within content, above the fixed dock.
                scroller=next(n for n in nodes() if n.get('class')=='android.widget.ScrollView')
                l,t,r,b=bounds(scroller);x=str((l+r)//2)
                for _ in range(8):
                    shell('input','swipe',x,str(b-30),x,str(t+30),'120')
                    time.sleep(.28)
                tap('Следующие',scroll_login=True);lookup('Архивная проверка 51')
                tap('Предыдущие');lookup('Контроль открытия')
                assert state('state')['control_offsets'][-4:]==[0,0,50,0],state('state')
                tap('Профиль');tap('На портал');lookup('Разделы')
                print('PASS: Control 320/150%: partial overview, 51 audits, next/previous and portal')
            sign_out()
        finally:state('off')

    def amount(value):
        wanted = str(value) + '₽'
        for _ in range(5):
            if any(re.sub(r'\s+', '', n.get('text','')) == wanted for n in nodes()):
                detected = time.monotonic()
                assert all(n.get('text') != 'Товарооборот сейчас' for n in nodes())
                return detected
            time.sleep(.5)
        raise AssertionError(('Missing sales amount', wanted))

    if sales_priority:
        assert not real and sales_priority in ('baseline', 'reference', 'candidate')
        def priority(command):
            with urlopen(f'http://127.0.0.1:{PORT}/__fixture_sales_priority_{command}', timeout=3) as response:
                return json.load(response)

        full = {'overviews':1, 'directories':1, 'ratings':1}
        # Same held response, same synthetic totals and fresh process on both builds.
        # This is an ADB/UI release-to-visible timing, not a physical-phone p95.
        measurements, first, warm, switching, reentry = [], [], [], [], []
        cold, cold_login = [], []
        def timed_tap(label):
            a,b,c,d = bounds(lookup(label))
            started = time.monotonic()
            shell('input','tap',str((a+c)//2),str((b+d)//2))
            return started
        for trial in range(3):
            shell('am','force-stop','ru.wokker.nativepilot')
            shell('pm','clear','ru.wokker.nativepilot')
            shell('am','start','-n','ru.wokker.nativepilot/.MainActivity')
            priority('hold')
            try:
                sign_in('fixture12')
                tap('Sales'); lookup('Загружаем данные…', wait_seconds=6)
                before = full if sales_priority=='baseline' else {'overviews':1, 'directories':0, 'ratings':0}
                deadline = time.monotonic() + (3 if sales_priority=='baseline' else 0)
                while time.monotonic() < deadline and priority('state') != before:
                    time.sleep(.15)
                assert priority('state') == before, (sales_priority, trial, priority('state'))
                started = time.monotonic()
                priority('release')
                detected = amount(63000)
                elapsed = time.monotonic() - started
                first.append(detected - started)
                measurements.append(elapsed)
                deadline = time.monotonic() + 6
                while time.monotonic() < deadline and priority('state') != full:
                    time.sleep(.15)
                assert priority('state') == full, (sales_priority, trial, priority('state'))
                switched = timed_tap('Рейтинг')
                lookup('Цель на ресторан')
                switching.append(time.monotonic() - switched)
                assert priority('state') == full, 'First Rating must join or reuse authorized warm read'
                # Within the same authorized workspace the overview is still fresh.
                reopened = timed_tap('Сводка')
                warm.append(amount(63000) - reopened)
                assert priority('state') == full, 'Warm return duplicated a Sales read'
                # Back resets scope. The new workspace must fetch its own overview.
                shell('input','keyevent','4')
                home_visible()
                reopened = timed_tap('Sales')
                reentry.append(amount(63000) - reopened)
                # The workspace resets the overview/directory cache. Rating
                # warm-up also has an existing per-process 60-second limiter.
                deadline = time.monotonic() + 6
                reentry_state = priority('state')
                while time.monotonic() < deadline and reentry_state['directories'] < 2:
                    time.sleep(.15)
                    reentry_state = priority('state')
                assert reentry_state['overviews'] == 2, ('Expected one overview per workspace', reentry_state)
                assert all(1 <= reentry_state[key] <= 2 for key in ('directories','ratings')), (
                    'Reentry duplicated a secondary read', reentry_state)
                print(f'SALES_START {sales_priority} trial={trial+1} requests_before={sum(before.values())} '
                      f'overview=63000 release_to_visible_ms={elapsed*1000:.0f} '
                      f'first_dump_ms={first[-1]*1000:.0f} extra_check_ms={(elapsed-first[-1])*1000:.0f} '
                      f'rating_tap_to_dump_ms={switching[-1]*1000:.0f} warm_tap_to_dump_ms={warm[-1]*1000:.0f} '
                      f'reentry_tap_to_dump_ms={reentry[-1]*1000:.0f} '
                      f'reentry_reads={reentry_state["overviews"]}/{reentry_state["directories"]}/{reentry_state["ratings"]}', flush=True)
            finally:
                priority('off')
            shell('input','keyevent','4'); home_visible(); sign_out()
            # A separate clean, ordinary sign-in with an unheld fixture measures
            # the user entry itself. The legacy v19 comparison keeps its original
            # test duration; both latest-main reference and candidate run this.
            if sales_priority == 'reference' or os.getenv('NATIVE_CI_SALES_PROFILE_PAIRED') == '1':
                shell('am','force-stop','ru.wokker.nativepilot')
                shell('pm','clear','ru.wokker.nativepilot')
                shell('am','start','-n','ru.wokker.nativepilot/.MainActivity')
                priority('hold')
                priority('release')
                try:
                    cold_login.append(sign_in('fixture12', profile=True))
                    # Home legitimately prefetches the authorized overview for
                    # its Sales tile. Include this behavior, not an artificial
                    # all-zero-before-entry requirement.
                    before_cold = priority('state')
                    assert all(0 <= before_cold[key] <= 1 for key in full), ('Unexpected prefetch', before_cold)
                    started = timed_tap('Sales')
                    cold.append(amount(63000) - started)
                    deadline = time.monotonic() + 6
                    while time.monotonic() < deadline and priority('state') != full:
                        time.sleep(.15)
                    assert priority('state') == full, ('Cold entry duplicated reads', priority('state'))
                    print(f'SALES_COLD {sales_priority} trial={trial+1} submit_to_home_ms={cold_login[-1]*1000:.0f} '
                          f'cold_tap_to_dump_ms={cold[-1]*1000:.0f} overview=63000 reads=1/1/1 '
                          f'prefetch={before_cold["overviews"]}/{before_cold["directories"]}/{before_cold["ratings"]}', flush=True)
                finally:
                    priority('off')
                shell('input','keyevent','4'); home_visible(); sign_out()
        print(f'SALES_START {sales_priority} median_release_to_visible_ms={statistics.median(measurements)*1000:.0f} '
              f'median_first_dump_ms={statistics.median(first)*1000:.0f} '
              f'median_rating_ms={statistics.median(switching)*1000:.0f} '
              f'median_warm_ms={statistics.median(warm)*1000:.0f} '
              f'median_reentry_ms={statistics.median(reentry)*1000:.0f} '
              f'fixture_only=true requests_before={3 if sales_priority=="baseline" else 1}', flush=True)
        if cold:
            print(f'SALES_COLD {sales_priority} median_submit_to_home_ms={statistics.median(cold_login)*1000:.0f} '
                  f'median_cold_tap_to_dump_ms={statistics.median(cold)*1000:.0f} '
                  'fixture_only=true reads=1/1/1', flush=True)
        return

    def snapshot(name):
        folder = os.getenv('NATIVE_CI_VISUAL_DIR')
        if not folder:
            return
        assert not real, 'Only synthetic data can be captured'
        data = sp.check_output([adb, 'exec-out', 'screencap', '-p'], timeout=20)
        assert data.startswith(b'\x89PNG'), name
        with open(os.path.join(folder, name + '.png'), 'wb') as image:
            image.write(data)


    def shift_order_path():
        with urlopen(f'http://127.0.0.1:{PORT}/__fixture_orders',timeout=3) as response:
            assert json.load(response)['ready']
        sign_in('fixture12');tap('Заказы');lookup('Мои заказы');tap('Создать заказ')
        lookup('Выбрать ресторан');lookup('Точка А');tap('Точка Б')
        lookup('Новый заказ');assert lookup('Открыть бланк').get('enabled')=='false'
        tap('Изменить дату поставки');tap('Выбрать дату')
        tap('Выбрать поставщика');tap('Демо поставщик');snapshot('android-390-shift-order-01-selector');tap('Открыть бланк')
        lookup('Новый заказ');lookup('кг')
        tap('Количество: Рис');shell('input','text','2');shell('input','keyevent','4')
        assert not any(n.get('text')=='Заказ не нужен' for n in nodes())
        lookup('Позиций в заказе: 1');snapshot('android-390-shift-order-02-form')
        tap('Передать заказ');lookup('Передать заказ ТУ?');lookup('2 кг');snapshot('android-390-shift-order-03-review')
        tap('Вернуться к бланку');lookup('Позиций в заказе: 1')
        tap('Передать заказ');lookup('Передать заказ ТУ?');tap('Передать заказ')
        lookup('Проверь заполнение заказа.');lookup('Позиций в заказе: 1')
        tap('Передать заказ');lookup('Передать заказ ТУ?');lookup('2 кг');tap('Передать заказ')
        lookup('Заказ передан на согласование');lookup('Демо поставщик');lookup('На согласовании');snapshot('android-390-shift-order-04-submitted')
        tap('Назад на главную');home_visible();sign_out()
        print('PASS: fixed native Orders route, choose second assigned site, unit before quantity, confirmed submit and history')

    if orders_only:
        assert not real
        shift_order_path()
        return

    if tu_design:
        assert not real
        folder=os.environ['NATIVE_CI_VISUAL_DIR']
        sign_in('fixture13')
        lookup('Сегодня к 15:20 МСК')
        snapshot('android-360-tu-01-home')
        remote='/sdcard/tu-design.mp4'
        rec=sp.Popen([adb,'shell','screenrecord','--size','360x800','--bit-rate','4000000','--time-limit','80',remote],
                     stdout=sp.DEVNULL,stderr=sp.PIPE)
        try:
            time.sleep(.8)
            tap('Рестораны');lookup('Северный');snapshot('android-360-tu-02-restaurants')
            tap('Северный');lookup('В Яндекс Картах');lookup('Позвонить');snapshot('android-360-tu-03-restaurant')
            tap('Закрыть');tap('Главная')
            tap('Заказы');lookup('Лидер');snapshot('android-360-tu-04-orders')
            tap('Сводные по датам');lookup('Лима')
            tap('Настройки вида');snapshot('android-360-tu-05-settings');tap('На согласовании')
            assert not any(n.get('text')=='Лима' for n in nodes())
            tap('Лидер');lookup('Ожидается');snapshot('android-360-tu-06-order')
            tap('Назад к заказам');assert lookup('Сводные по датам').get('selected')=='true'
            assert not any(n.get('text')=='Лима' for n in nodes())
            tap('На портал');home_visible()
            tap('Моя команда');lookup('Анна Л.');snapshot('android-360-tu-07-team')
            tap('Профиль');lookup('Территориальный управляющий');snapshot('android-360-tu-08-profile')
            with open(os.environ['WOKKER_TEST_UPDATE_MODE'], 'w', encoding='ascii') as marker:
                marker.write('valid')
            tap('Проверить обновления');lookup('Доступно обновление',wait_seconds=15)
            snapshot('android-360-tu-09-profile-update')
        finally:
            err=rec.communicate(timeout=88)[1]
            assert rec.returncode==0, err
            sp.check_call([adb,'pull',remote,os.path.join(folder,'android-360-tu-motion.mp4')],timeout=20)
            shell('rm','-f',remote)
            with open(os.environ['WOKKER_TEST_UPDATE_MODE'], 'w', encoding='ascii') as marker:
                marker.write('stale')
        print('PASS: native territorial design from staff sign-in; cards, filters and Back; directory/map and dial affordances; team and updater')
        return
    def check_work_notice(before):
        def work_event():
            shell('am','broadcast','-n','ru.wokker.nativepilot/.SyntheticPush',
                  '-a','ru.wokker.nativepilot.CI_WORK')
            shell('cmd','statusbar','expand-notifications')
            tap('Есть рабочее уведомление')
        if notification_version=='1900001000':
            work_event()
            lookup('Изменение смены в ресторане',wait_seconds=20)
            lookup('2026-12-23\nВторая точка\n15:00 — 17:00, Горячий цех')
            tap('Открыть расписание')
            lookup('Wokker расписание',wait_seconds=20)
            lookup('Домашняя точка')
            lookup('Вторая точка')
            tap('Назад')
            with urlopen(f'http://127.0.0.1:{PORT}/__fixture_cancel_shift', timeout=5) as reply:
                assert json.load(reply)['ok']
            work_event()
            lookup('Отмена смены в ресторане',wait_seconds=20)
            lookup('2026-12-23\nВторая точка\n15:00 — 17:00, Горячий цех')
            tap('Открыть расписание')
            lookup('Домашняя точка')
            assert not any(n.get('text')=='Вторая точка' for n in nodes())
            tap('Назад')
            with urlopen(f'http://127.0.0.1:{PORT}/__fixture_work_notice_revoke', timeout=5) as reply:
                attempted = json.load(reply)['calls']
            work_event()
            deadline=time.monotonic()+15
            while time.monotonic()<deadline:
                with urlopen(f'http://127.0.0.1:{PORT}/__fixture_work_notice_state', timeout=5) as reply:
                    if json.load(reply)['calls']>attempted: break
                time.sleep(.3)
            else: raise AssertionError('Revoked V7 tap was not rechecked')
            assert not any(n.get('text')=='Отмена смены в ресторане' for n in nodes())
            assert login_calls()==before
            return
        work_event()
        lookup('Моё расписание',wait_seconds=20)
        lookup('2026-12-20\n09:00 — 17:00')
        tap('Закрыть')
        with urlopen(f'http://127.0.0.1:{PORT}/__fixture_cancel_shift', timeout=5) as reply:
            assert json.load(reply)['ok']
        work_event()
        lookup('Моё расписание',wait_seconds=20)
        lookup('2026-12-20\nУ тебя нет смен в этой публикации.')
        tap('Закрыть')
        print('PASS: personal cancellation opens an empty day')
        with urlopen(f'http://127.0.0.1:{PORT}/__fixture_work_notice_revoke', timeout=5) as reply:
            attempted = json.load(reply)['calls']
        work_event()
        lookup('Разделы',wait_seconds=20)
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            with urlopen(f'http://127.0.0.1:{PORT}/__fixture_work_notice_state', timeout=5) as reply:
                if json.load(reply)['calls']>attempted: break
            time.sleep(.3)
        else:
            raise AssertionError('Tap did not recheck the newly revoked work notice')
        assert not any(n.get('text')=='Моё расписание' for n in nodes())
        assert login_calls() == before

    if direct_update or notification_version:
        assert not real
        def login_calls():
            with urlopen(f'http://127.0.0.1:{PORT}/__fixture_session_state', timeout=5) as reply:
                return json.load(reply)['login_calls']
        def app_version():
            return re.search(rb'versionCode=(\d+) ', shell('dumpsys','package','ru.wokker.nativepilot')).group(1)
        if notification_version:
            assert notification_version in ('16','18','1900001000')
            assert app_version() == notification_version.encode()
            sign_in('fixture12')
            check_work_notice(login_calls())
            print("PASS: synthetic personal notification, cancellation and revoked tap, versionCode",notification_version)
            return
        def mode(value):
            with open(os.environ['WOKKER_TEST_UPDATE_MODE'], 'w', encoding='ascii') as marker:
                marker.write(value)
        def center(node):
            l,t,r,b=bounds(node)
            shell('input','tap',str((l+r)//2),str((t+b)//2))
        def check():
            tap('Проверить обновления', scroll_login=True)
        mode('valid')
        sign_in('fixture12')
        assert app_version() == b'1'
        before = login_calls()
        lookup('Доступно обновление Wokker',wait_seconds=15)
        tap('Доступно обновление Wokker')
        lookup('Доступно обновление',wait_seconds=15)
        tap('Не сейчас')
        assert app_version() == b'1'
        shell('am','broadcast','-n','ru.wokker.nativepilot/.SyntheticPush',
              '-a','ru.wokker.nativepilot.CI_RELEASE')
        shell('cmd','statusbar','expand-notifications')
        tap('Доступна новая версия')
        lookup('Доступно обновление',wait_seconds=20)
        tap('Не сейчас')
        assert app_version() == b'1' and login_calls() == before
        check_work_notice(before)
        mode('stale')
        tap('Профиль')
        check()
        lookup('Установлена актуальная версия.',wait_seconds=15)
        tap('Закрыть')
        mode('bad-digest')
        check()
        tap('Обновить',scroll_login=True)
        lookup('Разрешение Android')
        tap('Отмена')
        check()
        tap('Обновить',scroll_login=True)
        tap('Настройки')
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            switch=next((n for n in nodes() if n.get('package')=='com.android.settings' and n.get('checkable')=='true' and n.get('enabled')=='true'),None)
            if switch is not None:
                if switch.get('checked')!='true':
                    center(switch)
                break
        else:
            raise AssertionError('Android source permission switch not shown')
        shell('input','keyevent','4')
        check()
        tap('Обновить',scroll_login=True)
        lookup('Не удалось проверить или скачать обновление.',wait_seconds=20)
        tap('Закрыть')
        assert app_version() == b'1'
        mode('valid')
        for action in ('Cancel','Update'):
            check()
            tap('Обновить',scroll_login=True)
            lookup('Обновление скачано',wait_seconds=20)
            tap('Установить')
            control=lookup(action,wait_seconds=20)
            assert control.get('package') != 'ru.wokker.nativepilot'
            center(control)
            if action=='Cancel':
                lookup('Профиль',wait_seconds=20)
                assert app_version() == b'1'
        deadline=time.monotonic()+30
        while time.monotonic()<deadline and app_version()!=b'2':
            time.sleep(.5)
        assert app_version()==b'2'
        # Relaunch once from the launcher entry without a second sign-in.
        # am -S force-stops before launching; -W waits for ActivityManager's
        # launch result instead of racing a separate asynchronous start.
        # Keep the original retained-login and visible-workspace assertions.
        try:
            launch = shell('am','start','-S','-W','-n','ru.wokker.nativepilot/.MainActivity')
            print('Post-update ActivityManager launch:', launch.decode(errors='replace'))
            assert b'status: ok' in launch.lower(), launch
            lookup('Разделы',wait_seconds=25)
            assert login_calls()==before
        except (AssertionError, sp.CalledProcessError, sp.TimeoutExpired):
            # Diagnostics on the disposable emulator only. Never relaunch,
            # reauthenticate or discard an actual UI/installer failure.
            try:
                activities = shell('dumpsys','activity','activities').decode(errors='replace')
                print('Post-update foreground:', [line.strip() for line in activities.splitlines()
                       if 'ResumedActivity' in line or 'topResumedActivity' in line])
                print('Post-update crash buffer:', shell('logcat','-b','crash','-d','-t','80').decode(errors='replace'))
            except (sp.CalledProcessError, sp.TimeoutExpired):
                print('Post-update diagnostics unavailable')
            raise
        print('PASS: stale and bad digest rejected; actual Android installer cancel/retry and update; existing login restored')
        return
    if entry_only:
        assert not real, 'Only the disposable mock API provides deliberate waiting states'
        prefix = f'entry-{viewport}'
        def fixture(path):
            with urlopen(f'http://127.0.0.1:{PORT}/__fixture_{path}', timeout=5) as response:
                return json.load(response)
        def wait_for_call(field, count):
            until = time.monotonic() + 6
            while time.monotonic() < until:
                if fixture('session_state')[field] == count:
                    return
                time.sleep(.15)
            raise AssertionError((field, count, fixture('session_state')))
        def check_locked():
            waiting = lookup('Проверяем вход…')
            visible = nodes()
            assert not any(n.get('class') == 'android.widget.EditText' for n in visible)
            assert all(n.get('text') not in ('Входим…','Проверяем сохранённый вход…','Проверяем доступ…',
                                           'Разделы','Рестораны','Профиль','Демо') for n in visible)
            return bounds(waiting)

        lookup('Вход для сотрудников')
        brand = bounds(lookup('Wokker'))
        assert bounds(lookup('Логин'))[3] - bounds(lookup('Логин'))[1] >= 48
        assert lookup('Пароль').get('password') == 'true'
        snapshot(prefix + '-form')

        tap('Войти', scroll_login=True)
        lookup('Укажите рабочий логин и пароль.', scroll_login=True)
        tap('Рабочий логин'); shell('input','text','fixture12')
        tap('Рабочий пароль'); shell('input','text','invalidFixture')
        shell('input','keyevent','4')
        tap('Войти', scroll_login=True)
        lookup('Проверьте рабочий логин и пароль.', scroll_login=True)
        assert lookup('Пароль').get('password') == 'true'
        snapshot(prefix + '-invalid')

        # One visible, stable waiting screen spans both existing requests.
        before = fixture('session_state')
        fixture('entry_hold')
        try:
            tap('Рабочий логин'); shell('input','text','fixture12')
            tap('Рабочий пароль'); shell('input','text','testOnly42')
            shell('input','keyevent','4')
            a,b,c,d=bounds(lookup('Войти', scroll_login=True))
            shell('input','tap',str((a+c)//2),str((b+d)//2))
            wait_for_call('login_calls',before['login_calls']+1)
            shell('input','tap',str((a+c)//2),str((b+d)//2))  # Rapid repeat must not issue another login.
            waiting = check_locked()
            assert bounds(lookup('Wokker')) == brand
            snapshot(prefix + '-checking')
            fixture('entry_login')
            wait_for_call('workspace_calls',before['workspace_calls']+1)
            assert check_locked() == waiting
            assert fixture('session_state')['login_calls'] == before['login_calls']+1
        finally:
            fixture('entry_release')
        home_visible()

        # Relaunch from a valid stored session, with Android Remove animations enabled.
        shell('settings','put','global','animator_duration_scale','0')
        before = fixture('session_state')
        fixture('workspace_503')
        fixture('entry_hold')
        try:
            shell('am','force-stop','ru.wokker.nativepilot')
            shell('am','start','-n','ru.wokker.nativepilot/.MainActivity')
            wait_for_call('workspace_calls',before['workspace_calls']+1)
            assert check_locked() == waiting
            assert bounds(lookup('Wokker')) == brand
            snapshot(prefix + '-restore-reduced')
        finally:
            fixture('entry_release')
            shell('settings','put','global','animator_duration_scale','1')
        lookup('Не удалось проверить сохранённый вход. Проверьте подключение и повторите.')
        for text in ('Повторить проверку','Войти заново'):
            a,b,c,d = bounds(lookup(text))
            assert d-b >= 48 and c-a >= 48, (text,a,b,c,d)
        snapshot(prefix + '-offline')
        fixture('workspace_200')
        tap('Повторить проверку')
        home_visible()
        assert fixture('session_state')['login_calls'] == before['login_calls']
        sign_out()
        print(f'PASS: native login at {viewport}: validation, masked fields, single login, stable workspace, restored session, reduced motion and same-account retry')
        return

    def compact_directory():
        actions = [bounds(lookup(item)) for item in ('Выбрать все','Снять все')]
        assert actions[0][1] == actions[1][1] and actions[0][3] == actions[1][3], actions
        assert bounds(lookup('Применить'))[1] - bounds(lookup('QA Север'))[3] < 30, 'Unused space under restaurant list'

    def record_selection(from_label,to_label,pill):
        # Record the rendered native surface (synthetic build only), not Accessibility's already final selected flag.
        before, after = [bounds(lookup(item)) for item in (from_label,to_label)]
        target_x, target_y = (after[0]+after[2])//2,(after[1]+after[3])//2
        y = before[1]+(10 if pill=='mix' else 7)
        remote='/data/local/tmp/wokker-animation-fixture.mp4'
        shell('rm','-f',remote)
        rec=sp.Popen([adb,'shell','screenrecord','--time-limit','2',remote],stdout=sp.DEVNULL,stderr=sp.PIPE)
        try:
            time.sleep(.65)
            shell('input','tap',str(target_x),str(target_y))
            _, errors=rec.communicate(timeout=10)
            assert rec.returncode==0,errors
            movie=sp.check_output([adb,'exec-out','cat',remote],timeout=10)
        finally:
            if rec.poll() is None: rec.kill()
            shell('rm','-f',remote)
        width=max(before[2],after[2]); left=min(before[0],after[0])
        # Screenrecord rotation/resizing and codec color ranges are observed rather than assumed.
        import tempfile
        with tempfile.NamedTemporaryFile(suffix='.mp4') as file:
            file.write(movie);file.flush()
            frames=sp.check_output(['ffmpeg','-v','error','-i',file.name,'-vf',f'format=rgb24,crop={width-left}:1:{left}:{y}',
                '-pix_fmt','rgb24','-f','rawvideo','-'],timeout=20)
        stride=(width-left)*3
        def match(r,g,b):
            return min(r,g,b)>248 if pill in ('period','mix','rating') else 240<=r<=255 and 221<=g<=244 and 226<=b<=248 and r-g>=6
        series=[]
        for i in range(0,len(frames)-stride+1,stride):
            row=frames[i:i+stride]
            hits=[left+x for x in range(width-left) if match(*row[3*x:3*x+3])]
            if len(hits)>=20:series.append(sum(hits)/len(hits))
        # Android's variable-rate recorder emits only changed frames on a static screen.
        assert len(series)>=2,(from_label,'no readable endpoints',len(series))
        start,finish=series[0],series[-1]
        assert abs(start-(before[0]+before[2])/2)<13,(from_label,start,before)
        assert abs(finish-target_x)<13,(to_label,finish,after)
        low,high=sorted([start,finish])
        middle={round(x) for x in series if low+10<x<high-10}
        print(f'MOTION {pill}: {from_label} → {to_label}, {len(series)} readable frames, intermediate x={sorted(middle)}')
        return middle

    def record_dialog_motion():
        folder = os.getenv('NATIVE_CI_VISUAL_DIR')
        if not folder:
            return
        assert not real, 'Only synthetic data can be captured'
        a,b,c,d=bounds(lookup('Чеки'))
        remote='/data/local/tmp/wokker-modal-fixture.mp4'
        shell('rm','-f',remote)
        window_scale=shell('settings','get','global','window_animation_scale').decode().strip()
        animator_scale=shell('settings','get','global','animator_duration_scale').decode().strip()
        rec=None
        try:
            shell('settings','put','global','window_animation_scale','1')
            # Slow this test's rendered capture via Android's animator scale;
            # the app and pixel thresholds are unchanged, including both intermediate phases.
            shell('settings','put','global','animator_duration_scale','3')
            time.sleep(.35)
            rec=sp.Popen([adb,'shell','screenrecord','--time-limit','4',remote],stdout=sp.DEVNULL,stderr=sp.PIPE)
            time.sleep(.65)
            shell('input','tap',str((a+c)//2),str((b+d)//2))
            time.sleep(1.2)
            open_png=sp.check_output([adb,'exec-out','screencap','-p'],timeout=5)
            shell('input','keyevent','4')
            _,errors=rec.communicate(timeout=10)
            assert rec.returncode==0,errors
            movie=sp.check_output([adb,'exec-out','cat',remote],timeout=10)
            assert b'ftyp' in movie[:20] and len(movie)>1000
            evidence=os.path.join(folder, 'android-390-checks-dialog-motion.mp4')
            with open(evidence, 'wb') as output:
                output.write(movie)
            # Measure rendered transitions between the settled closed/open poses, not just
            # accessibility flags or codec frame count. Exclude OS bars and dock.
            frame_filter='crop=300:620:45:112,scale=90:186,format=gray'
            command=['ffmpeg','-v','error']
            output_args=['-pix_fmt','gray','-f','rawvideo','-']
            opened=sp.check_output(command+['-i','pipe:0','-vf',frame_filter]+output_args,
                                   input=open_png,timeout=10)
            # screenrecord is variable-rate. Sampling at 30 Hz can remove BOTH real
            # 60 Hz entrance frames or duplicate a single settled frame. Keep each
            # recorded frame exactly once; retain all pixel and motion thresholds.
            raw=sp.check_output(command+['-i',evidence,'-vf',frame_filter,'-fps_mode','passthrough',
                                         '-enc_time_base','1:1000000']+output_args,timeout=20)
            stride=90*186
            frames=[raw[i:i+stride] for i in range(0,len(raw)-stride+1,stride)]
            assert len(frames)>=8 and len(opened)==stride, 'No readable Checks dialog video'
            closed=frames[0]
            changed=[(i,opened[i]-closed[i]) for i in range(stride) if abs(opened[i]-closed[i])>=32]
            assert len(changed)>=500, 'No visible open Checks dialog'
            span=sum(diff**2 for _,diff in changed)
            phases=[sum((frame[i]-closed[i])*diff for i,diff in changed)/span for frame in frames]
            # Aggregate only: never print or attach device contents on failure.
            pts=sp.check_output(['ffprobe','-v','error','-select_streams','v:0',
                                 '-show_entries','frame=best_effort_timestamp_time','-of','json',evidence],timeout=10)
            stamps=[round(float(f['best_effort_timestamp_time'])*1000) for f in json.loads(pts)['frames']]
            assert len(stamps)==len(phases), ('Checks frame count mismatch',len(stamps),len(phases))
            print('Checks sampled (ms, projection):',[(t,round(p,3)) for t,p in zip(stamps,phases)])
            settled=[i for i,value in enumerate(phases) if value>=.90]
            assert len(settled)>=3, ('Checks dialog did not settle',max(phases))
            enter=sum(.12<v<.88 for v in phases[:settled[0]])
            leave=sum(.12<v<.88 for v in phases[settled[-1]+1:])
            assert phases[-1]<.14 and enter and leave, ('Checks dialog motion', enter, leave, phases[-1])
            dock('Сводка')
            print(f'PASS: Checks opens and fades on system Back; intermediate frames (open={enter}, close={leave})')
            # Interrupt a deliberately slowed entrance and verify the next Back
            # is not needed to release the dialog or recover the summary.
            shell('settings','put','global','animator_duration_scale','3')
            time.sleep(.35)
            shell('input','tap',str((a+c)//2),str((b+d)//2))
            time.sleep(.18)
            shell('input','keyevent','4')
            lookup('Чеки'); dock('Сводка')
            shell('settings','put','global','animator_duration_scale','0')
            time.sleep(.35)
            tap('Чеки'); lookup('Чеки по ресторанам'); tap('Закрыть')
            dock('Сводка')
            print('PASS: Checks Back interruption and reduced-motion reopen keep the original summary')
        finally:
            if rec is not None and rec.poll() is None:rec.kill()
            shell('rm','-f',remote)
            for name,value in [('window_animation_scale',window_scale),('animator_duration_scale',animator_scale)]:
                if value == 'null':
                    shell('settings','delete','global',name)
                else:
                    shell('settings','put','global',name,value)

    def assert_today_snapshot():
        # A slow synthetic run can see either the initial payload or its live refresh.
        observed=set()
        deadline=time.monotonic()+25
        copy=set()
        while not copy or time.monotonic()<deadline:
            copy={n.get('text','') for n in nodes()}
            values={re.sub(r'\s+', '', item) for item in copy}
            for minute, value in ((20,'63000₽'),(21,'65000₽')):
                if value in values and f'Последнее обновление: 15:{minute} МСК' in copy:
                    return
            observed.update(item for item in copy if 'МСК' in item or '₽' in item)
            time.sleep(.5)
        raise AssertionError(('Missing consistent live Today snapshot', sorted(observed), sorted(copy)))

    def motion_fixture():
        shell('settings','put','global','animator_duration_scale','1')
        try:
            assert len(record_selection('Сегодня','Вчера','period'))>=2, 'No intermediate preset frames'
            assert len(record_selection('Сводка','План','dock'))>=2, 'No intermediate dock frames'
            shell('settings','put','global','animator_duration_scale','0')
            time.sleep(.4)
            assert not record_selection('План','Сводка','dock'), 'Dock moved under reduced motion'
            assert not record_selection('Вчера','Сегодня','period'), 'Preset moved under reduced motion'
            assert_today_snapshot()
            shell('settings','put','global','animator_duration_scale','1')
            time.sleep(.4)
            assert len(record_selection('Показать товарооборот по каналам','Показать чеки по каналам','mix'))>=2
            tap('Касса'); lookup('Касса по ресторанам')
            assert len(record_selection('Сравнить чеки канала','Сравнить товарооборот канала','mix'))>=2
            shell('settings','put','global','animator_duration_scale','0')
            time.sleep(.4)
            assert not record_selection('Сравнить товарооборот канала','Сравнить чеки канала','mix')
            tap('Закрыть')
            assert not record_selection('Показать чеки по каналам','Показать товарооборот по каналам','mix')
            tap('Рейтинг'); lookup('Цель на ресторан')
            tap('Закуски')
            shell('settings','put','global','animator_duration_scale','1')
            time.sleep(.4)
            assert len(record_selection('Закуски','Допы','rating'))>=2
            assert len(record_selection('Допы','Топпинг','rating'))>=2
            shell('settings','put','global','animator_duration_scale','0')
            time.sleep(.4)
            assert not record_selection('Топпинг','Допы','rating')
            tap('Сводка'); assert_today_snapshot()
        finally:
            shell('settings','put','global','animator_duration_scale','0')
        print('PASS: intermediate rendered movement in period and dock; zero intermediate frames with reduced motion')

    def sales_filters(active):
        labels = ('Сегодня','Вчера','7 дней','30 дней')
        segments = [lookup(label) for label in labels]
        measured = [bounds(view) for view in segments]
        assert len({rect[1] for rect in measured}) == 1, measured
        assert all(rect[3]-rect[1] >= 44 for rect in measured), measured
        assert all(measured[i+1][0]-measured[i][2] == 2 for i in range(3)), measured
        assert all(view.get('selected') == str(label==active).lower() for view,label in zip(segments,labels))
        restaurants, dates = [bounds(lookup(item)) for item in ('Все рестораны', 'Свои даты')]
        if not normal_dock:
            assert all(rect[3]-rect[1]>=48 for rect in (restaurants, dates))
        assert restaurants[1] == dates[1] and dates[0]-restaurants[2] == 8
        assert 1.27 <= (restaurants[2]-restaurants[0])/(dates[2]-dates[0]) <= 1.33

    def check_reads():
        with urlopen(f'http://127.0.0.1:{PORT}/__fixture_counter', timeout=3) as response:
            return json.load(response)['overview_calls']

    def dock(active):
        controls = ('Сводка','План','Рейтинг','Ещё')
        state = {n.get('content-desc'): n for n in nodes() if n.get('content-desc') in controls}
        assert set(state)==set(controls), list(state)
        slots=[bounds(state[label]) for label in controls]
        widths=[right-left for left,_,right,_ in slots]
        assert max(widths)-min(widths)<=1, slots
        assert all(bottom-top>=51 for _,top,_,bottom in slots), slots
        assert slots[0][0]==17 and slots[-1][2]==viewport-17, slots
        assert all(slots[i+1][0]-slots[i][2]==2 for i in range(3)), slots
        assert all(state[label].get('selected') == str(label==active).lower() for label in controls), {label: state[label].get('selected') for label in controls}
        assert all(state[label].get('class') == 'android.widget.Button' and state[label].get('clickable') == 'true' for label in controls)

    def daily(case):
        assert not real
        with urlopen(f'http://127.0.0.1:{PORT}/__fixture_daily_{case}', timeout=2) as response:
            assert json.load(response)['case'] == case

    def compact_summary(case):
        # mdpi fixtures: compare actual clickable card bounds, not glyph heights.
        tree=nodes()
        boxes={n.get('content-desc'):bounds(n) for n in tree if n.get('clickable')=='true'}
        kpis=[boxes[label] for label in ('Чеки','Средний чек','Скидки')]
        mix=next(bounds(n) for n in tree if n.get('text')=='Структура продаж')
        cap=135 if viewport==320 else 110
        assert all(48<=d-b<=cap and c-a>=48 for a,b,c,d in kpis), (case,kpis)
        assert all(kpis[i][2]<=kpis[i+1][0] for i in range(2)), (case,kpis)
        assert 0<=mix[1]-max(box[3] for box in kpis)<=65, (case,mix,kpis)
        print('PASS: compact overview',viewport,case,kpis,'next block',mix)

    if normal_dock:
        def fixture(path):
            with urlopen(f'http://127.0.0.1:{PORT}/__fixture_perf_{path}', timeout=2) as response:
                return json.load(response)

        def until_after_tap(control, visible, placeholder=False):
            left, top, right, bottom = bounds(lookup(control))
            start = time.monotonic()
            shell('input', 'tap', str((left + right) // 2), str((top + bottom) // 2))
            if placeholder:
                lookup('Загружаем данные…')
                assert not any(n.get('class') == 'android.widget.ProgressBar' for n in nodes())
                snapshot('android-390-plan-placeholder')
            lookup(visible)
            return time.monotonic() - start

        def overview_reads():
            with urlopen(f'http://127.0.0.1:{PORT}/__fixture_counter', timeout=2) as response:
                return json.load(response)['overview_calls']

        def wait_fixture(name, expected):
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if fixture('state')[name] == expected:
                    return
                time.sleep(.15)
            raise AssertionError((name, expected, fixture('state')))

        sign_in('fixture12')
        lookup('Синтетическая новость')
        lookup('Корпоративная система сети ресторанов')
        assert all(n.get('text') not in ('Демо','HR','Админ-панель','Выйти из Wokker') for n in nodes())
        for tile in ('Заказы','Wokker Control','Расписание','Библиотека стандартов','Моя команда','Табель','Академия'):
            assert lookup(tile).get('clickable')=='false'
        tap('Wokker Control'); home_visible()
        tap('Моя команда'); home_visible()
        tap('Библиотека стандартов'); home_visible()
        snapshot('android-390-wokker-home')
        tap('Рестораны'); lookup('Демо, 1'); lookup('10:00–21:00'); snapshot('android-390-wokker-directory')
        tap('Точка А')
        assert lookup('В Яндекс Картах',scroll_login=True).get('enabled')=='true'
        assert lookup('Позвонить',scroll_login=True).get('enabled')=='true'
        tap('Закрыть')
        tap('Профиль'); lookup('Демо'); lookup('HR'); lookup('Моя работа'); lookup('Приложение'); lookup('Выйти из Wokker',scroll_login=True)
        snapshot('android-390-wokker-profile'); tap('Главная'); home_visible()
        print('PASS: native Home entitlement tiles, no name until Profile, business Restaurants, one News preview and exit in Profile')
        sign_out()
        daily('legacy'); sign_in('fixture12'); lookup('Sales')
        lookup('Сервер пока не передал полный список разделов.')
        assert not any(n.get(key) in ('Рестораны','Заказы','Моя команда','Админ-панель')
                       for n in nodes() for key in ('text','content-desc'))
        snapshot('android-390-legacy-owner'); sign_out()
        print('PASS: legacy owner with Sales only has no invented directory or Admin route')
        for case in ('empty','unknown','stale','discount'):
            daily(case); sign_in('fixture12'); tap('Sales'); lookup('Сегодня')
            if case == 'empty':
                lookup('0,00 ₽'); lookup('0'); lookup('0%')
            elif case == 'discount':
                lookup('3,7%')
            else:
                # The period controls are already visible while the initial overview loads.
                # Require the actual server-driven empty state, not the loading placeholder.
                lookup('Нет данных', wait_seconds=25)
            visible = {re.sub(r'\s+', '', n.get('text','')) for n in nodes()}
            assert not {'4,8%', '99800₽'} & visible, (case, visible)
            if case in ('unknown','stale'):
                assert not {'0,00₽', '0%', '0₽'} & visible, (case, visible)
            if case in ('empty','discount'):
                compact_summary(case)
            snapshot('android-390-today-' + case)
            if case == 'empty':
                tap('Вчера'); amount(62000); lookup('4,3%')
                tap('Сегодня'); lookup('0,00 ₽')
            shell('input','keyevent','4'); home_visible(); sign_out()
            print('PASS: native Today KPI', case)
        daily('normal')

        assert fixture('on_full') == {'ok': True}
        sign_in('fixture12')
        # Only the one default Rating and restaurant-directory read start on the authorized portal.
        wait_fixture('directories', 1)
        wait_fixture('ratings', 1)
        assert fixture('state')['directory_answers'] == 0
        tap('Sales'); amount(63000)
        tap('Все рестораны')
        lookup('Загружаем рестораны…')
        assert fixture('state')['directories'] == 1
        start = time.monotonic()
        fixture('release')
        lookup('Снять все')
        joined_directory = time.monotonic() - start
        # Reopen immediately: running unrelated UI checks first can exceed the intentional
        # 30-second directory cache lifetime on a slower emulator.
        tap('Отмена')
        repeat_directory = until_after_tap('Все рестораны', 'Снять все')
        assert fixture('state')['directories'] == 1, 'Reopening a fresh directory made a duplicate read'
        compact_directory(); snapshot('android-390-restaurants')
        tap('Отмена'); dock('Сводка'); sales_filters('Сегодня'); snapshot('android-390-overview')
        warm_rating = until_after_tap('Рейтинг', 'Цель на ресторан')
        assert fixture('state')['ratings'] == 1, 'Default Rating did not join the authorized read'
        tap('Сводка'); lookup('К прошлой неделе')
        # This functional selection may legitimately refresh after cache expiry.
        tap('Все рестораны'); tap('Снять все'); tap('QA Север'); tap('Применить'); lookup('QA Север')
        amount(63000)
        before_overview = overview_reads()
        cold_plan = until_after_tap('План', 'По выбранным ресторанам', placeholder=True)
        repeat_overview = until_after_tap('Сводка', 'К прошлой неделе')
        assert overview_reads() == before_overview, 'Fresh Overview was fetched again on tab return'
        repeat_plan = until_after_tap('План', 'По выбранным ресторанам')
        dock('План')
        cold_rating = until_after_tap('Рейтинг', 'Цель на ресторан')
        dock('Рейтинг'); snapshot('android-390-rating')
        counts = fixture('off')
        assert counts['plans'] == 1 and counts['ratings'] == 2, counts
        assert joined_directory < 5.8 and repeat_directory < 5.8, (joined_directory, repeat_directory)
        assert cold_plan >= 5.8 and repeat_plan < 5.8 and repeat_overview < 5.8 and cold_rating >= 5.8 and warm_rating < 5.8, (cold_plan, repeat_plan, repeat_overview, cold_rating, warm_rating)
        print(f'PASS: one in-flight prefetched directory; render after release={joined_directory:.2f}s, '
              f'repeat={repeat_directory:.2f}s; 6s delayed plan cold/repeat={cold_plan:.2f}/{repeat_plan:.2f}s; '
              f'overview return={repeat_overview:.2f}s; rating default/other scope={warm_rating:.2f}/{cold_rating:.2f}s; no duplicate default read')
        tap('План'); lookup('По выбранным ресторанам')
        dock('План'); snapshot('android-390-plan')
        tap('Свои даты'); tap('Предыдущий месяц'); tap('1')
        assert lookup('Применить').get('enabled') == 'false'
        tap('3'); assert lookup('Применить').get('enabled') == 'true'
        snapshot('android-390-calendar'); tap('Отмена')
        tap('Сводка'); amount(63000)
        tap('QA Север'); tap('Выбрать все'); tap('Применить'); lookup('Все рестораны')
        lookup('График по завершённым часам до 15:00 МСК')
        tap('Открыть график товарооборота'); lookup('К 15:00 МСК')
        graph_amounts = {re.sub(r'\s+', '', n.get('text','')) for n in nodes()}
        assert {'62000₽','53000₽'} <= graph_amounts and '63000₽' not in graph_amounts, graph_amounts
        assert any(t.startswith('+9000₽') for t in graph_amounts), graph_amounts
        tap('14:00'); lookup('К 14:00 МСК')
        earlier = {re.sub(r'\s+', '', n.get('text','')) for n in nodes()}
        assert {'46000₽','39000₽'} <= earlier, earlier
        tap('11:00'); lookup('К 11:00 МСК'); assert lookup('11:00').get('selected') == 'true'
        start = {re.sub(r'\s+', '', n.get('text','')) for n in nodes()}
        assert {'8000₽','6000₽'} <= start, start
        print('PASS: closed-hour chart accumulates the same amounts as weekly comparison, separately from live hero')
        snapshot('android-390-turnover'); tap('Закрыть')
        tap('К прошлой неделе'); lookup('Сравнение по ресторанам')
        table_amounts = {re.sub(r'\s+', '', n.get('text','')) for n in nodes()}
        assert {'62000₽','53000₽','+9000₽'} <= table_amounts, table_amounts
        snapshot('android-390-comparison'); tap('Закрыть')
        compact_summary('normal')
        record_dialog_motion()
        for metric in ('Чеки','Средний чек','Скидки'):
            tap(metric); lookup(metric+' по ресторанам'); lookup('Ресторан')
            if metric == 'Чеки':
                snapshot('android-390-checks')
            if metric == 'Средний чек':
                snapshot('android-390-average-check')
            if metric == 'Скидки':
                assert any('п. п.' in n.get('text','') for n in nodes())
                snapshot('android-390-discounts')
            tap('Закрыть')
        shell('input','swipe','190','690','190','330','350')
        snapshot('android-390-reference-channels')
        for channel in ('Касса','Доставка','Приложение','Киоск'):
            tap(channel); lookup(channel+' по ресторанам'); lookup('Ресторан'); tap('Закрыть')
        tap('Рейтинг'); lookup('Цель на ресторан'); dock('Рейтинг'); snapshot('android-390-rating')
        tap('Ещё'); lookup('Аккаунт'); dock('Ещё'); snapshot(f'android-{viewport}-more')
        assert all(n.get('text') != 'Выйти из Sales' for n in nodes())
        tap('Вернуться на портал'); home_visible()
        tap('Sales'); dock('Сводка')
        shell('input','keyevent','4'); home_visible(); sign_out()

        fixture('on_empty'); fixture('release')
        sign_in('fixture12'); wait_fixture('directory_answers', 1)
        tap('Sales'); assert_today_snapshot()
        ready_directory = until_after_tap('Все рестораны', 'Нет доступных ресторанов.')
        assert ready_directory < 5.8 and fixture('off')['directories'] == 1
        assert lookup('Применить').get('enabled') == 'false'
        tap('Отмена'); shell('input','keyevent','4'); sign_out()
        print(f'PASS: first tap on completed prefetch opens empty dialog in {ready_directory:.2f}s')

        fixture('on_403'); sign_in('fixture12'); wait_fixture('directories', 1); fixture('release')
        lookup('Доступ к Sales больше не предоставлен.')
        assert all(n.get('text') != 'Sales' for n in nodes())
        fixture('off'); sign_out()
        fixture('on_401'); sign_in('fixture12'); wait_fixture('directories', 1); fixture('release')
        lookup('Вход для сотрудников'); fixture('off')
        fixture('on_full'); sign_in('fixture12'); wait_fixture('directories', 1); sign_out()
        fixture('release'); wait_fixture('directory_answers', 1)
        lookup('Вход для сотрудников'); fixture('off')
        print('PASS: warming applies 401/403; logout discards a late directory response')

        def rating_status(status):
            with urlopen(f'http://127.0.0.1:{PORT}/__fixture_rating_status_{status}', timeout=2) as response:
                assert json.load(response)['status'] == status

        rating_status(403); sign_in('fixture12', 'Доступ к Sales больше не предоставлен.')
        lookup('Доступ к Sales больше не предоставлен.')
        assert all(n.get('text') not in ('Sales','Цель на ресторан') for n in nodes())
        rating_status(200); sign_out()
        rating_status(401); sign_in('fixture12', 'Сессия истекла. Войдите снова.')
        lookup('Сессия истекла. Войдите снова.')
        assert all(n.get('text') != 'Цель на ресторан' for n in nodes())
        rating_status(200)
        print('PASS: prefetch revocation clears access on Rating 401 and 403')
        # Activity is interrupted by launcher Home, not signed out by a network callback.
        sign_in('fixture12'); tap('Sales'); dock('Сводка')
        motion_fixture()
        tap('Открыть график товарооборота'); lookup('Оборот нарастающим итогом')
        shell('input','keyevent','4'); dock('Сводка')
        shell('input','keyevent','3'); shell('am','start','-n','ru.wokker.nativepilot/.MainActivity')
        lookup('W | Sales'); dock('Сводка')

        # No privileged view may be shown until a fresh workspace reply after process death.
        package = 'ru.wokker.nativepilot'
        component = package + '/.MainActivity'

        def session_fixture(path):
            with urlopen(f'http://127.0.0.1:{PORT}/__fixture_{path}', timeout=3) as response:
                return json.load(response)

        def stop():
            shell('am','force-stop',package)

        def launch():
            shell('am','start','-a','android.intent.action.MAIN','-c','android.intent.category.LAUNCHER',
                  '-f','0x10200000','-n',component)

        vault_path = 'no_backup/native-session-v1.bin'
        def vault_bytes():
            return sp.check_output([adb,'exec-out','run-as',package,'cat',vault_path],timeout=15)

        def vault_empty():
            result = sp.run([adb,'shell','run-as',package,'sh','-c',f"'test ! -e {vault_path}'"],timeout=15)
            assert result.returncode == 0, 'Encrypted token file should be absent'

        blob = vault_bytes()
        assert len(blob)==91 and blob[:1]==b'\x01' and b'wn1.' not in blob and b'testOnly42' not in blob
        old_calls = session_fixture('session_state')['workspace_calls']
        sp.check_call([adb,'logcat','-c'], timeout=15)
        # Directory is still delayed when the previous task is replaced.
        time.sleep(31)
        with urlopen(f'http://127.0.0.1:{PORT}/__delay_next_directory', timeout=3) as response:
            assert json.load(response)['ready']
        tap('Все рестораны')
        shell('input','keyevent','3')
        shell('am','start','-f','0x10008000','-n',component)
        home_visible(); lookup('Sales')
        assert session_fixture('session_state')['workspace_calls'] > old_calls
        time.sleep(9)
        home_visible(); assert all(n.get('text') != 'Снять все' for n in nodes())

        # Force-stop revalidates the workspace before rewarming the default Rating.
        old_calls = session_fixture('session_state')['workspace_calls']
        fixture('on_full'); fixture('release')
        stop(); launch(); home_visible(); lookup('Sales')
        assert session_fixture('session_state')['workspace_calls'] > old_calls
        wait_fixture('ratings', 1)
        tap('Sales'); tap('Рейтинг'); lookup('Цель на ресторан')
        assert fixture('off')['ratings'] == 1, 'Rating upon process restart started a duplicate read'
        shell('input','keyevent','4'); home_visible()

        # No connection: the locked recovery screen only offers retry or forget.
        stop()
        sp.check_call([adb,'reverse','--remove',f'tcp:{PORT}'],timeout=15)
        try:
            launch(); lookup('Повторить проверку')
            assert all(n.get('text') not in ('Sales','Товарооборот','Вход для сотрудников') for n in nodes())
        finally:
            sp.check_call([adb,'reverse',f'tcp:{PORT}',f'tcp:{PORT}'],timeout=15)
        tap('Повторить проверку'); home_visible(); lookup('Sales')
        print('PASS: encrypted restart, fresh workspace and locked offline retry')

        for denied in (401,403):
            assert session_fixture(f'workspace_{denied}')['status'] == denied
            stop(); launch(); lookup('Вход для сотрудников')
            vault_empty()
            session_fixture('workspace_200')
            sign_in('fixture12'); lookup('Sales')
        print('PASS: restore denial 401/403 wipes saved access')

        # GCM authentication fails on a size-preserving edited record before the server sees it.
        old_calls = session_fixture('session_state')['workspace_calls']
        blob = vault_bytes()
        changed = base64.b64encode(blob[:-1]+bytes([blob[-1]^1])).decode('ascii')
        stop()
        shell('run-as',package,'sh','-c',f"'printf %s {changed} | base64 -d > {vault_path}'")
        launch(); lookup('Вход для сотрудников')
        vault_empty()
        assert session_fixture('session_state')['workspace_calls'] == old_calls

        session_fixture('session_ttl_30')
        sign_in('fixture12'); lookup('Sales'); stop()
        old_calls = session_fixture('session_state')['workspace_calls']
        time.sleep(31)
        launch(); lookup('Вход для сотрудников'); vault_empty()
        assert session_fixture('session_state')['workspace_calls'] == old_calls
        session_fixture('session_ttl_43200')
        sign_in('fixture12'); lookup('Sales')
        sign_out(); vault_empty()
        assert session_fixture('session_state')['enabled'] is False
        stop(); launch(); lookup('Вход для сотрудников')
        logs = sp.check_output([adb,'logcat','-d','-b','main','-b','crash','AndroidRuntime:E','*:S'], timeout=20).decode(errors='replace')
        assert 'FATAL EXCEPTION' not in logs and 'WindowLeaked' not in logs, logs
        print('PASS: authenticated encryption, expiry without contacting server and logout revocation')

        with urlopen(f'http://127.0.0.1:{PORT}/__fixture_many_restaurants', timeout=3) as response:
            assert json.load(response)['ready']
        sign_in('fixture12'); tap('Sales'); tap('План'); lookup('По компании')
        lookup('Точка 01'); snapshot('android-390-plan-15')
        tap('По компании'); lookup('Сравнение: 15 из 15 ресторанов'); tap('Закрыть')
        tap('Рейтинг'); lookup('Точка 01'); snapshot('android-390-rating-15')
        tap('Продано, от большего к меньшему'); lookup('Точка 15')
        tap('Ещё'); tap('Вернуться на портал'); sign_out()
        print('PASS: 15 synthetic restaurants, plan coverage and rating sort')
        home_layout(390)
        shift_order_path()

        print('PASS: Back from graph/Sales/Wokker, Home, Activity destruction during delayed response and relaunch')
        print('PASS: 390 dp / 100% font dock geometry, tab states, accessibility and navigation')
        return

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
    assert all(n.get('text') not in ('Админ-панель','Личный кабинет','Выйти из Wokker') for n in nodes())
    if real:
        tap('Рестораны'); lookup('Точка А'); lookup('Точка Б')
        assert all(n.get('text') not in ('Точка закрыта', 'Офис') for n in nodes())
        tap('Главная'); lookup('Новости Wokker',scroll_login=True); lookup('Только для точки А',scroll_login=True)
        tap('Профиль'); tap('Главная')
    tap('Sales'); dock('Сводка'); sales_filters('Сегодня')
    if real:
        tap('Вчера')
        amount(71000)
        tap('Все рестораны'); lookup('Точка А'); lookup('Точка Б')
        assert all(n.get('text') not in ('Точка закрыта','Офис') for n in nodes())
        tap('Снять все'); tap('Точка Б'); tap('Применить'); amount(9000)
        tap('Точка Б'); tap('Снять все'); tap('Точка А'); tap('Применить'); amount(62000)
    else:
        amount(63000); snapshot('android-320-overview')
        for period in ('Вчера', '7 дней', '30 дней', 'Сегодня'):
            tap(period); sales_filters(period); amount(63000 if period == 'Сегодня' else 62000)
        tap('Открыть график товарооборота'); lookup('Оборот нарастающим итогом')
        lookup('К 15:00 МСК'); tap('14:00'); lookup('К 14:00 МСК')
        assert lookup('14:00').get('selected') == 'true'
        snapshot('android-320-turnover'); tap('Закрыть')
        tap('К прошлой неделе'); lookup('Сравнение по ресторанам'); lookup('Ресторан')
        lookup('Точка 14'); snapshot('android-320-comparison')
        tap('Сейчас, по убыванию'); lookup('Сейчас, по возрастанию')
        assert bounds(lookup('Точка 01'))[1] < bounds(lookup('Точка 02'))[1]
        tap('Разница, сортировать'); lookup('Разница, по возрастанию')
        tap('Разница, по возрастанию'); lookup('Разница, по убыванию')
        assert bounds(lookup('Точка 14'))[1] < bounds(lookup('Точка 13'))[1]
        for _ in range(4):
            shell('input','swipe','155','599','155','225','300')
        lookup('Точка 15'); lookup('—'); tap('Закрыть')
        # Hosted emulator gestures do not always move a fixed number of pixels.
        # Keep the actual accessibility assertion: bounded, small scrolls inside
        # the vertical content, never tap the fixed dock or accept a clipped node.
        def sales_reveal(label):
            visible=[]
            for attempt in range(7):
                visible=nodes()
                scrollers=[bounds(n) for n in visible if n.get('class')=='android.widget.ScrollView']
                assert scrollers, ('Sales vertical scroll container missing',label)
                left,top,right,bottom=max(scrollers,key=lambda box:(box[2]-box[0])*(box[3]-box[1]))
                dock=[bounds(n)[1] for n in visible if n.get('text') in ('Сводка','Рейтинг','Ещё')
                      and bounds(n)[1]>top+2*(bottom-top)//3]
                if dock:bottom=min(bottom,min(dock))
                assert bottom-top>=120, ('Sales scroll viewport too small', (left,top,right,bottom))
                clipped_above=False
                for n in visible:
                    if label.casefold() in (n.get('text','').casefold(),n.get('content-desc','').casefold()):
                        a,b,c,d=bounds(n)
                        if 0<=a<c<=viewport and top<=b<d<=bottom:
                            return n
                        clipped_above|=b<top
                if attempt==6:break
                x=(left+right)//2
                start=bottom-35
                end=max(top+35,start-120)
                if clipped_above:start,end=end,start
                shell('input','swipe',str(x),str(start),str(x),str(end),'400')
                time.sleep(.5)
            raise AssertionError(('Sales control not fully visible after bounded scroll',label,
                [(n.get('text'),n.get('bounds')) for n in visible if n.get('text')]))

        def sales_tap(label):
            a,b,c,d=bounds(sales_reveal(label))
            shell('input','tap',str((a+c)//2),str((b+d)//2))
            time.sleep(.35)

        title=sales_reveal('Структура продаж')
        compact_summary('normal')
        snapshot('android-320-today-kpis')
        assert title.get('clickable') == 'false', title.attrib
        before_checks = check_reads()
        snapshot('android-320-reference-channels'); sales_tap('Показать чеки по каналам')
        sales_reveal('Касса'); sales_reveal('20 шт.'); sales_reveal('100%')
        assert check_reads() == before_checks, 'Switching to known counts caused a full report request'
        sales_tap('Касса'); lookup('Касса по ресторанам')
        tap('Сравнить товарооборот канала'); lookup('Касса по ресторанам')
        tap('Сравнить чеки канала'); lookup('Касса по ресторанам'); lookup('Ресторан'); snapshot('android-320-channel'); tap('Закрыть')
        tap('Ещё'); lookup('Аккаунт'); tap('Сводка'); tap('Вчера'); amount(62000)
        before_checks = check_reads()
        sales_tap('Показать товарооборот по каналам')
        sales_tap('Показать чеки по каналам')
        sales_reveal('Нет данных о числе чеков по каналам.')
        sales_reveal('20 шт.')
        assert not any(n.get('text') == '0 шт.' for n in nodes()), 'Missing channel counts became zero'
        assert check_reads() == before_checks, 'Switching missing counts caused a full report request'
        print('PASS: channel toggle uses current snapshot; missing breakdown retains known total without zero')
        tap('Ещё'); lookup('Аккаунт'); tap('Сводка')
        tap('Свои даты'); tap('Предыдущий месяц'); tap('2')
        assert lookup('Применить').get('enabled') == 'false'
        tap('1')
        assert lookup('Применить').get('enabled') == 'true'
        tap('Применить')
        amount(62000)
        assert any(re.match(r'01\.\d{2}\.\d{4} — 02\.\d{2}\.\d{4}', n.get('text','')) for n in nodes())
        tap('Все рестораны'); lookup('Рестораны'); compact_directory(); snapshot('android-320-restaurants'); tap('Снять все')
        assert lookup('Применить').get('enabled') == 'false'
        tap('Поиск ресторана'); shell('input','text','QA'); shell('input','keyevent','4')
        lookup('QA Север'); assert all(n.get('text') != 'Точка А' for n in nodes())
        tap('QA Север'); tap('Применить'); lookup('QA Север')
        tap('QA Север'); lookup('1 из 3'); tap('Выбрать все'); tap('Отмена')
        lookup('QA Север')
        tap('Рейтинг'); lookup('QA Север'); tap('Сводка')
        tap('QA Север'); tap('Выбрать все'); tap('Применить'); lookup('Все рестораны')
    tap('Рейтинг'); lookup('Цель на ресторан'); dock('Рейтинг')
    if real:
        lookup('8 шт.')
    else:
        snapshot('android-320-rating')
        lookup('Данные за выбранный период ещё не полные.')
        lookup('Нет данных')
        def top(label):
            return bounds(lookup(label))[1]
        assert top('QA Север') < top('Точка А') < top('Точка Б')
        tap('Продано, от большего к меньшему')
        assert top('Точка А') < top('QA Север') < top('Точка Б')
        tap('Лимонады'); lookup('Категория не настроена в Sales.')
        assert lookup('Продано, от меньшего к большему').get('enabled') == 'false'
    tap('Допы'); lookup('Цель на ресторан')
    if real:
        lookup('6 шт.')
    tap('Сводка'); tap('Точка А' if real else 'Все рестораны'); lookup('Точка А')
    if real:
        lookup('Точка Б')
        print('PASS: native TU Sales network total, other-restaurant selection, keeps Sales filter on tab return')
    tap('Отмена')
    tap('План')
    if real:
        tap('Вчера')
        lookup('77,5% плана')
    tap('По выбранным ресторанам' if real else 'По компании')
    lookup('Сравнение: 1 из 1 ресторанов'); tap('Закрыть')
    if not real: snapshot('android-320-plan')
    if not real:
        tap('Точка А'); lookup('Распределение плана по часам'); tap('Закрыть')
        tap('Вчера')
    if real:
        # The filter and the plan card now have the same restaurant label.
        filter_bottom=bounds(lookup('Точка А'))[3]
        card=next(n for n in nodes() if n.get('content-desc')=='Точка А'
                  and n.get('clickable')=='true' and bounds(n)[1]>filter_bottom)
        left,top,right,bottom=bounds(card)
        shell('input','tap',str((left+right)//2),str((top+bottom)//2))
    else: tap('Точка А')
    lookup('Каналы продаж'); tap('Закрыть')
    assert all(n.get('text') != 'Вернуться на портал' for n in nodes())
    tap('Ещё'); lookup('Аккаунт'); dock('Ещё')
    assert all(n.get('text') != 'Выйти из Sales' for n in nodes())
    tap('Вернуться на портал'); home_visible()
    tap('Профиль'); lookup('Выйти из Wokker'); tap('Главная')
    tap('Sales'); lookup('W | Sales')
    tap('Свои даты'); lookup('Предыдущий месяц')
    if not real: snapshot('android-320-calendar')
    shell('input','keyevent','4'); lookup('W | Sales')
    assert all(n.get('content-desc') != 'Предыдущий месяц' for n in nodes())
    shell('input','keyevent','4'); home_visible()
    tap('Sales'); lookup('W | Sales')
    if not real:
        tap('Сегодня'); lookup('Последнее обновление: 15:20 МСК', wait_seconds=25)
        tap('Свои даты'); lookup('Предыдущий месяц')
        def count_refresh():
            with urlopen(f'http://127.0.0.1:{PORT}/__fixture_counter', timeout=3) as response:
                return json.load(response)['calls']
        before = count_refresh()
        time.sleep(65)
        assert count_refresh() == before, 'Background refresh must not run while the calendar is open'
        tap('Отмена')
        for _ in range(75):
            if count_refresh() > before:
                break
            time.sleep(1)
        assert count_refresh() > before, 'Expected one mobile_refresh while the report is available'
        lookup('Последнее обновление: 15:21 МСК')
        assert any(re.sub(r'\s+', '', n.get('text','')) == '65000₽' for n in nodes())
        lookup('Открыть график товарооборота')
    tap('Ещё'); tap('Вернуться на портал'); sign_out()
    if not real:
        daily('empty')
        sign_in('fixture12'); tap('Sales')
        # Cold overview may still show loading while cached/default reads settle.
        # Keep the exact zero-data assertions; wait for the real snapshot.
        lookup('0,00 ₽', wait_seconds=25); lookup('0'); lookup('0%')
        compact_summary('empty')
        snapshot('android-320-today-empty')
        shell('input','keyevent','4'); home_visible(); sign_out()
        daily('normal')
        home_layout(320)
    if real:
        # A non-owner TU uses one native session for all three adapters.
        sign_in('dem01')
        tap('Заказы',scroll_login=True); lookup('Мои рестораны'); lookup('Поставщик ТУ')
        assert not any(n.get('text') in ('Чужая партия ТУ','Передать заказ','Создать заказ') for n in nodes())
        tap('Сводные по датам'); tap('Настройки вида'); tap('На согласовании')
        tap('Поставщик ТУ'); lookup('Получено'); lookup('Ожидается')
        shell('input','keyevent','4')
        assert lookup('Сводные по датам').get('selected')=='true'; lookup('Поставщик ТУ')
        tap('На портал'); home_visible()
        tap('Рестораны');lookup('Точка А');lookup('Точка Б')
        assert not any(n.get('text') in ('Точка закрыта','Офис') for n in nodes())
        tap('Точка А');assert lookup('В Яндекс Картах',scroll_login=True).get('enabled')=='true'
        assert lookup('Позвонить',scroll_login=True).get('enabled')=='true'
        tap('Закрыть');tap('Главная')
        tap('Моя команда',scroll_login=True); lookup('ALPHAMED',scroll_login=True)
        assert not any(n.get(key) in ('BETAMED','Админ-панель')
                       for n in nodes() for key in ('text','content-desc'))
        tap('Главная'); home_visible()
        tap('Wokker Control',scroll_login=True); lookup('Профиль')
        lookup('Обзор'); lookup('Результаты')
        tap('Аудиты'); lookup('Тестовое качество',scroll_login=True)
        lookup('Проверка другой территории',scroll_login=True); tap('Проверка другой территории')
        lookup('Итоговый отчёт'); lookup('Баллы: 0 / 0')
        assert not any(n.get(key) in ('Скрытый гостевой аудит','Непубличный ответ','Скачать PDF','Начать проверку',
                                    'Рабочий пароль','На портал','Задачи','Демо владелец','Проверяющий')
                       for n in nodes() for key in ('text','content-desc'))
        tap('Профиль'); lookup('Территориальный управляющий'); tap('На портал')
        home_visible(); sign_out()
        print('PASS: TU single session, assigned Orders + Team and Control')
        sign_in('dem02')
        assert_profile('Сотрудник')
        lookup('Библиотека стандартов')
        assert all(n.get('text') not in ('Sales','Админ-панель','Моя команда','Заказы','Только для точки А') for n in nodes())
        lookup('Общая опубликованная новость',scroll_login=True)
        sign_out()
        sign_in('dem03'); assert_profile('Администратор',team=True); lookup('Sales'); lookup('Рестораны')
        assert not any(n.get(key) in ('Админ-панель','Администрирование') for n in nodes()
                       for key in ('text','content-desc'))
        tap('Заказы'); lookup('Сводка заказов'); lookup('Только просмотр · закреплённые рестораны')
        lookup('Заказов пока нет')
        assert not any(n.get(key) in ('Создать заказ','Передать заказ','Согласовать','Удалить заказ')
                       for n in nodes() for key in ('text','content-desc'))
        tap('На портал'); home_visible()
        tap('Рестораны'); lookup('Точка А'); lookup('Точка Б')
        assert not any(n.get('text') in ('Офис','Точка закрыта') for n in nodes())
        tap('Главная'); lookup('Sales')
        lookup('Моя команда',scroll_login=True); tap('Моя команда')
        lookup('ALPHAMED',scroll_login=True)
        assert not any(n.get(key) in ('Демо владелец','Админ-панель','Медкнижка')
                       for n in nodes() for key in ('text','content-desc'))
        tap('На главную'); lookup('Sales')
        tap('Wokker Control',scroll_login=True); lookup('Обзор'); lookup('Результаты')
        tap('Аудиты'); lookup('Тестовое качество'); lookup('80,0%'); lookup('15.12.2026')
        tap('Тестовое качество'); lookup('Итоговый отчёт')
        lookup('Баллы: 0 / 0')
        assert not any(n.get(key) in ('Скрытый гостевой аудит','Непубличный ответ','Скачать PDF','Начать проверку',
                                    'Рабочий пароль','На портал','Задачи')
                       for n in nodes() for key in ('text','content-desc'))
        shell('input','keyevent','4'); lookup('Тестовое качество')
        tap('Профиль'); lookup('На портал'); tap('Профиль Wokker',scroll_login=True)
        lookup('Выйти из Wokker'); tap('Главная'); lookup('Разделы'); sign_out()
        print('PASS: owner login with native Orders, Team and Control, plus scoped directory')
        print('PASS: native owner Control, redacted completed report from PostgreSQL, back and Profile')
        # The existing application theme is fixed light; system dark must not
        # obscure the common profile or break navigation/session handling.
        shell('cmd','uimode','night','yes')
        try:
            sign_in('dem04')
            assert_profile('Управляющий сменой')
        finally:
            shell('cmd','uimode','night','no')
        home_visible()
        tap('Заказы'); lookup('Пока нет заказов'); tap('Создать заказ')
        lookup('Выбрать ресторан'); lookup('Ресторан Икс'); lookup('Ресторан Игрек')
        assert not any(n.get('text') in ('Точка Б','Точка закрыта','Офис') for n in nodes())
        tap('Ресторан Игрек'); tap('Изменить дату поставки'); tap('Выбрать дату')
        tap('Выбрать поставщика'); tap('Демо поставщик'); tap('Открыть бланк')
        lookup('кг',scroll_login=True); tap('Количество: Рис',scroll_login=True)
        shell('input','text','2'); shell('input','keyevent','4')
        tap('Передать заказ'); lookup('Передать заказ ТУ?'); tap('Передать заказ')
        lookup('Заказ передан на согласование'); lookup('Демо поставщик',scroll_login=True)
        lookup('На согласовании',scroll_login=True)
        tap('Назад на главную'); home_visible(); sign_out()
        print('PASS: native manager, two assigned sites, real PostgreSQL catalog, date, kg, submit and history')
        # Enable only after the existing real-API UI scenarios have completed.
        import urllib.request
        request=urllib.request.Request('http://127.0.0.1:39147/api/wokker/native/v1/__fixture_medbooks_on',
                                      data=b'',method='POST')
        with urllib.request.urlopen(request,timeout=5) as response:
            assert json.load(response)=={"ok":True}

        def med_visible(*words):
            return any(term in n.get(field,'') for n in nodes()
                       for field in ('text','content-desc') for term in words)

        def med_open():
            assert not med_visible("ALPHAMED","BETAMED","Синтетический осмотр")
            button=lookup("Медкнижки",scroll_login=True)
            if tu_session:
                dock=lookup("Главная")
                assert bounds(button)[3]<bounds(dock)[1], "The floating navigation catches taps intended for Medbooks"
            tap("Медкнижки",scroll_login=True)
            lookup("Поиск сотрудника")
            lookup("Сотрудники и сроки медкнижек")

        def med_search(keyword):
            tap("Поиск сотрудника")
            shell('input','text',keyword)
            shell('input','keyevent','4')
            tap("Найти")

        def med_no_files():
            lookup("Здесь показываются даты, без сканов",scroll_login=True)
            assert not med_visible("Выбрать файл","Загрузить скан","Скачать скан","Открыть файл")

        sign_in('dem01'); med_open()
        tap("Ресторан: Все доступные  ⌄")
        lookup("Точка А")
        assert not med_visible("Точка Б","Точка закрыта","Офис")
        shell('input','keyevent','4')
        med_search("BETAMED")
        lookup("По выбранным условиям ничего не найдено.")
        tap("Сбросить",scroll_login=True)
        med_search("ALPHAMED")
        alpha="ALPHAMED, Точка А, Нужно обновить"
        assert lookup(alpha,scroll_login=True).get('clickable')=='true'
        tap(alpha,scroll_login=True)
        lookup("• Нужно обновить медкнижку")
        lookup("Даты прохождения",scroll_login=True)
        lookup("Синтетический осмотр",scroll_login=True)
        lookup("Дата не внесена",scroll_login=True)
        lookup("Только просмотр",scroll_login=True)
        med_no_files()
        assert not med_visible("Внести дату")
        shell('input','keyevent','4'); lookup("Поиск сотрудника")
        shell('input','keyevent','4'); home_visible(); sign_out()
        print("PASS: real native medbooks territory search cannot find staff or filter restaurant outside territory; read-only card and no files")

        sign_in('dem05'); med_open()
        tap("Ресторан: Все доступные  ⌄")
        lookup("Точка А"); lookup("Точка Б")
        assert not med_visible("Точка закрыта","Офис")
        tap("Точка А")
        med_search("BETAMED")
        lookup("По выбранным условиям ничего не найдено.")
        tap("Сбросить",scroll_login=True)
        med_search("BETAMED")
        beta="BETAMED, Точка Б, Нужно обновить"
        assert lookup(beta,scroll_login=True).get('clickable')=='true'
        tap(beta,scroll_login=True)
        med_no_files()
        tap("Внести дату",scroll_login=True)
        for _ in range(5):
            calendar=nodes()
            actions={n.get('resource-id') for n in calendar if n.get('clickable')=='true'}
            labels=[n.get('text','') for n in calendar]
            days={int(label) for label in labels if label.isdecimal() and 1<=int(label)<=31}
            if {'android:id/button1','android:id/button2'}<=actions and len(days)>=28:
                break
            time.sleep(.5)
        else:
            raise AssertionError(('Visible date picker missing',sorted(days),sorted(str(x) for x in actions)))
        cancel=next(n for n in calendar if n.get('resource-id')=='android:id/button2')
        l,t,r,b=bounds(cancel)
        shell('input','tap',str((l+r)//2),str((t+b)//2))
        lookup("←  К списку"); tap("←  К списку"); lookup("Поиск сотрудника")
        shell('input','keyevent','4'); home_visible(); sign_out()
        print("PASS: real native specialist sees network, combines filters and search, reaches date editing, no file affordances")

        sign_in('dem02')
        assert not med_visible("Медкнижки","ALPHAMED","BETAMED")
        sign_out()
        print("PASS: real native ordinary employee has no medbook tile even with pilot flag on")
    print('PASS: Android 35, 320dp / 150% font scale:', 'real API + PostgreSQL' if real else 'mock API')

if __name__ == '__main__':
    if sys.argv[1] == 'server':
        ThreadingHTTPServer(('127.0.0.1', PORT), Fixture).serve_forever()
    else:
        mode=sys.argv[1]
        run_ui(sys.argv[2], normal_dock=mode in ('dock','entry390','direct-update','work-16','work-18','work-1900001000','tu-design','orders-shift','schedule-v7-390','sales-priority-baseline','sales-priority-reference','sales-priority-candidate'),
               notification_version=mode[5:] if mode in ('work-16','work-18','work-1900001000') else None,
               entry_only=mode in ('entry320','entry390'), direct_update=mode=='direct-update',
               tu_design=mode=='tu-design', orders_only=mode=='orders-shift', vitrine_only=mode=='vitrine',
               roster_v16=mode=='roster-v16',schedule_v7=mode in ('schedule-v7-320','schedule-v7-390'),schedule_v7_real=mode=='schedule-v7-real',
               sales_priority=mode.removeprefix('sales-priority-') if mode.startswith('sales-priority-') else None)
