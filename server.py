#!/usr/bin/env python3
import json
import sqlite3
import os
from http.server import HTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'theater.db')

ACTOR_TYPES = ('正剧', '喜剧', '儿童剧', '悬疑')
ACTOR_STATUS = ('在团', '客串', '离团')
SCRIPT_TYPES = ('正剧', '喜剧', '儿童剧', '悬疑')
SCRIPT_STATUS = ('排练中', '公演', '封箱')


def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS actors (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nickname TEXT NOT NULL,
        phone TEXT,
        specialty TEXT NOT NULL CHECK(specialty IN ('正剧','喜剧','儿童剧','悬疑')),
        status TEXT NOT NULL CHECK(status IN ('在团','客串','离团'))
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS scripts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        type TEXT NOT NULL CHECK(type IN ('正剧','喜剧','儿童剧','悬疑')),
        duration INTEGER NOT NULL CHECK(duration > 0),
        status TEXT NOT NULL CHECK(status IN ('排练中','公演','封箱'))
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS rehearsals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        script_id INTEGER NOT NULL,
        rehearsal_date TEXT NOT NULL,
        start_time TEXT NOT NULL,
        end_time TEXT NOT NULL,
        venue TEXT NOT NULL,
        FOREIGN KEY(script_id) REFERENCES scripts(id)
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS performances (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        rehearsal_id INTEGER NOT NULL,
        actor_id INTEGER NOT NULL,
        FOREIGN KEY(rehearsal_id) REFERENCES rehearsals(id),
        FOREIGN KEY(actor_id) REFERENCES actors(id),
        UNIQUE(rehearsal_id, actor_id)
    )''')
    conn.commit()
    conn.close()


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys = ON')
    return conn


def dict_row(row):
    if row is None:
        return None
    return dict(row)


def dict_rows(rows):
    return [dict(r) for r in rows]


def check_venue_conflict(conn, venue, rehearsal_date, start_time, end_time, exclude_id=None):
    sql = '''SELECT id FROM rehearsals 
             WHERE venue = ? AND rehearsal_date = ? 
             AND NOT (end_time <= ? OR start_time >= ?)'''
    params = [venue, rehearsal_date, start_time, end_time]
    if exclude_id:
        sql += ' AND id != ?'
        params.append(exclude_id)
    c = conn.cursor()
    c.execute(sql, params)
    return c.fetchone() is not None


class TheaterHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=os.path.dirname(os.path.abspath(__file__)), **kwargs)

    def _send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-cache')
        self.end_headers()
        self.wfile.write(body)

    def _error(self, msg, status=400):
        self._send_json({'error': msg}, status)

    def _get_json_body(self):
        length = int(self.headers.get('Content-Length', 0))
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode('utf-8'))
        except json.JSONDecodeError:
            return None

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == '/' or path == '/index.html':
            return super().do_GET()
        if path == '/style.css':
            return super().do_GET()

        if path == '/api/actors':
            return self._list_actors()
        if path.startswith('/api/actors/'):
            aid = path.split('/')[-1]
            return self._get_actor(aid)

        if path == '/api/scripts':
            return self._list_scripts()
        if path.startswith('/api/scripts/'):
            sid = path.split('/')[-1]
            return self._get_script(sid)

        if path == '/api/rehearsals':
            return self._list_rehearsals()
        if path.startswith('/api/rehearsals/'):
            rid = path.split('/')[-1]
            return self._get_rehearsal(rid)

        if path == '/api/performances':
            return self._list_performances()

        if path == '/api/stats/script-rehearsals':
            sid = qs.get('script_id', [None])[0]
            return self._stats_script_rehearsals(sid)
        if path == '/api/stats/monthly-types':
            return self._stats_monthly_types()

        self._error('Not Found', 404)

    def do_POST(self):
        path = urlparse(self.path).path
        body = self._get_json_body()
        if body is None:
            return self._error('Invalid JSON')

        if path == '/api/actors':
            return self._create_actor(body)
        if path == '/api/scripts':
            return self._create_script(body)
        if path == '/api/rehearsals':
            return self._create_rehearsal(body)
        if path == '/api/performances':
            return self._create_performance(body)

        self._error('Not Found', 404)

    def do_PUT(self):
        path = urlparse(self.path).path
        body = self._get_json_body()
        if body is None:
            return self._error('Invalid JSON')

        if path.startswith('/api/actors/'):
            aid = path.split('/')[-1]
            return self._update_actor(aid, body)
        if path.startswith('/api/scripts/'):
            sid = path.split('/')[-1]
            return self._update_script(sid, body)
        if path.startswith('/api/rehearsals/'):
            rid = path.split('/')[-1]
            return self._update_rehearsal(rid, body)

        self._error('Not Found', 404)

    def do_DELETE(self):
        path = urlparse(self.path).path

        if path.startswith('/api/actors/'):
            aid = path.split('/')[-1]
            return self._delete_actor(aid)
        if path.startswith('/api/scripts/'):
            sid = path.split('/')[-1]
            return self._delete_script(sid)
        if path.startswith('/api/rehearsals/'):
            rid = path.split('/')[-1]
            return self._delete_rehearsal(rid)
        if path.startswith('/api/performances/'):
            pid = path.split('/')[-1]
            return self._delete_performance(pid)

        self._error('Not Found', 404)

    # ---- Actors ----
    def _list_actors(self):
        conn = get_db()
        rows = conn.execute('SELECT * FROM actors ORDER BY id DESC').fetchall()
        conn.close()
        self._send_json(dict_rows(rows))

    def _get_actor(self, aid):
        conn = get_db()
        row = conn.execute('SELECT * FROM actors WHERE id = ?', (aid,)).fetchone()
        conn.close()
        if not row:
            return self._error('演员不存在', 404)
        self._send_json(dict_row(row))

    def _create_actor(self, body):
        nickname = body.get('nickname', '').strip()
        phone = body.get('phone', '').strip()
        specialty = body.get('specialty', '')
        status = body.get('status', '')
        if not nickname:
            return self._error('昵称不能为空')
        if specialty not in ACTOR_TYPES:
            return self._error('擅长角色类型无效')
        if status not in ACTOR_STATUS:
            return self._error('演员状态无效')
        conn = get_db()
        cur = conn.execute(
            'INSERT INTO actors (nickname, phone, specialty, status) VALUES (?,?,?,?)',
            (nickname, phone, specialty, status)
        )
        conn.commit()
        new_id = cur.lastrowid
        row = conn.execute('SELECT * FROM actors WHERE id = ?', (new_id,)).fetchone()
        conn.close()
        self._send_json(dict_row(row), 201)

    def _update_actor(self, aid, body):
        nickname = body.get('nickname', '').strip()
        phone = body.get('phone', '').strip()
        specialty = body.get('specialty', '')
        status = body.get('status', '')
        if not nickname:
            return self._error('昵称不能为空')
        if specialty not in ACTOR_TYPES:
            return self._error('擅长角色类型无效')
        if status not in ACTOR_STATUS:
            return self._error('演员状态无效')
        conn = get_db()
        cur = conn.execute(
            'UPDATE actors SET nickname=?, phone=?, specialty=?, status=? WHERE id=?',
            (nickname, phone, specialty, status, aid)
        )
        conn.commit()
        if cur.rowcount == 0:
            conn.close()
            return self._error('演员不存在', 404)
        row = conn.execute('SELECT * FROM actors WHERE id = ?', (aid,)).fetchone()
        conn.close()
        self._send_json(dict_row(row))

    def _delete_actor(self, aid):
        conn = get_db()
        try:
            cur = conn.execute('DELETE FROM actors WHERE id = ?', (aid,))
            conn.commit()
        except sqlite3.IntegrityError:
            conn.close()
            return self._error('该演员有参演记录，无法删除')
        conn.close()
        if cur.rowcount == 0:
            return self._error('演员不存在', 404)
        self._send_json({'deleted': True})

    # ---- Scripts ----
    def _list_scripts(self):
        conn = get_db()
        rows = conn.execute('SELECT * FROM scripts ORDER BY id DESC').fetchall()
        conn.close()
        self._send_json(dict_rows(rows))

    def _get_script(self, sid):
        conn = get_db()
        row = conn.execute('SELECT * FROM scripts WHERE id = ?', (sid,)).fetchone()
        conn.close()
        if not row:
            return self._error('剧本不存在', 404)
        self._send_json(dict_row(row))

    def _create_script(self, body):
        name = body.get('name', '').strip()
        stype = body.get('type', '')
        duration = body.get('duration')
        status = body.get('status', '')
        if not name:
            return self._error('剧本名不能为空')
        if stype not in SCRIPT_TYPES:
            return self._error('剧本类型无效')
        try:
            duration = int(duration)
            if duration <= 0:
                raise ValueError()
        except (TypeError, ValueError):
            return self._error('时长必须为正整数')
        if status not in SCRIPT_STATUS:
            return self._error('剧本状态无效')
        conn = get_db()
        cur = conn.execute(
            'INSERT INTO scripts (name, type, duration, status) VALUES (?,?,?,?)',
            (name, stype, duration, status)
        )
        conn.commit()
        new_id = cur.lastrowid
        row = conn.execute('SELECT * FROM scripts WHERE id = ?', (new_id,)).fetchone()
        conn.close()
        self._send_json(dict_row(row), 201)

    def _update_script(self, sid, body):
        name = body.get('name', '').strip()
        stype = body.get('type', '')
        duration = body.get('duration')
        status = body.get('status', '')
        if not name:
            return self._error('剧本名不能为空')
        if stype not in SCRIPT_TYPES:
            return self._error('剧本类型无效')
        try:
            duration = int(duration)
            if duration <= 0:
                raise ValueError()
        except (TypeError, ValueError):
            return self._error('时长必须为正整数')
        if status not in SCRIPT_STATUS:
            return self._error('剧本状态无效')
        conn = get_db()
        cur = conn.execute(
            'UPDATE scripts SET name=?, type=?, duration=?, status=? WHERE id=?',
            (name, stype, duration, status, sid)
        )
        conn.commit()
        if cur.rowcount == 0:
            conn.close()
            return self._error('剧本不存在', 404)
        row = conn.execute('SELECT * FROM scripts WHERE id = ?', (sid,)).fetchone()
        conn.close()
        self._send_json(dict_row(row))

    def _delete_script(self, sid):
        conn = get_db()
        try:
            cur = conn.execute('DELETE FROM scripts WHERE id = ?', (sid,))
            conn.commit()
        except sqlite3.IntegrityError:
            conn.close()
            return self._error('该剧本有排练计划，无法删除')
        conn.close()
        if cur.rowcount == 0:
            return self._error('剧本不存在', 404)
        self._send_json({'deleted': True})

    # ---- Rehearsals ----
    def _list_rehearsals(self):
        conn = get_db()
        rows = conn.execute('''
            SELECT r.*, s.name AS script_name, s.type AS script_type, s.duration AS script_duration
            FROM rehearsals r
            JOIN scripts s ON r.script_id = s.id
            ORDER BY r.rehearsal_date DESC, r.start_time DESC
        ''').fetchall()
        conn.close()
        self._send_json(dict_rows(rows))

    def _get_rehearsal(self, rid):
        conn = get_db()
        row = conn.execute('SELECT * FROM rehearsals WHERE id = ?', (rid,)).fetchone()
        conn.close()
        if not row:
            return self._error('排练计划不存在', 404)
        self._send_json(dict_row(row))

    def _create_rehearsal(self, body):
        script_id = body.get('script_id')
        rehearsal_date = body.get('rehearsal_date', '').strip()
        start_time = body.get('start_time', '').strip()
        end_time = body.get('end_time', '').strip()
        venue = body.get('venue', '').strip()
        if not script_id:
            return self._error('请选择剧本')
        if not rehearsal_date:
            return self._error('请选择排练日期')
        if not start_time or not end_time:
            return self._error('请填写开始和结束时间')
        if start_time >= end_time:
            return self._error('结束时间必须晚于开始时间')
        if not venue:
            return self._error('请填写场地')
        conn = get_db()
        script = conn.execute('SELECT id FROM scripts WHERE id = ?', (script_id,)).fetchone()
        if not script:
            conn.close()
            return self._error('剧本不存在')
        try:
            conn.execute('BEGIN')
            if check_venue_conflict(conn, venue, rehearsal_date, start_time, end_time):
                conn.execute('ROLLBACK')
                conn.close()
                return self._error('该场地在此时段已被占用')
            cur = conn.execute(
                'INSERT INTO rehearsals (script_id, rehearsal_date, start_time, end_time, venue) VALUES (?,?,?,?,?)',
                (script_id, rehearsal_date, start_time, end_time, venue)
            )
            conn.execute('COMMIT')
            new_id = cur.lastrowid
            row = conn.execute('''
                SELECT r.*, s.name AS script_name, s.type AS script_type, s.duration AS script_duration
                FROM rehearsals r JOIN scripts s ON r.script_id = s.id WHERE r.id = ?
            ''', (new_id,)).fetchone()
            conn.close()
            self._send_json(dict_row(row), 201)
        except Exception as e:
            try:
                conn.execute('ROLLBACK')
            except:
                pass
            conn.close()
            self._error(f'创建失败: {str(e)}', 500)

    def _update_rehearsal(self, rid, body):
        script_id = body.get('script_id')
        rehearsal_date = body.get('rehearsal_date', '').strip()
        start_time = body.get('start_time', '').strip()
        end_time = body.get('end_time', '').strip()
        venue = body.get('venue', '').strip()
        if not script_id:
            return self._error('请选择剧本')
        if not rehearsal_date:
            return self._error('请选择排练日期')
        if not start_time or not end_time:
            return self._error('请填写开始和结束时间')
        if start_time >= end_time:
            return self._error('结束时间必须晚于开始时间')
        if not venue:
            return self._error('请填写场地')
        conn = get_db()
        script = conn.execute('SELECT id FROM scripts WHERE id = ?', (script_id,)).fetchone()
        if not script:
            conn.close()
            return self._error('剧本不存在')
        exist = conn.execute('SELECT id FROM rehearsals WHERE id = ?', (rid,)).fetchone()
        if not exist:
            conn.close()
            return self._error('排练计划不存在', 404)
        try:
            conn.execute('BEGIN')
            if check_venue_conflict(conn, venue, rehearsal_date, start_time, end_time, exclude_id=int(rid)):
                conn.execute('ROLLBACK')
                conn.close()
                return self._error('该场地在此时段已被占用')
            conn.execute(
                'UPDATE rehearsals SET script_id=?, rehearsal_date=?, start_time=?, end_time=?, venue=? WHERE id=?',
                (script_id, rehearsal_date, start_time, end_time, venue, rid)
            )
            conn.execute('COMMIT')
            row = conn.execute('''
                SELECT r.*, s.name AS script_name, s.type AS script_type, s.duration AS script_duration
                FROM rehearsals r JOIN scripts s ON r.script_id = s.id WHERE r.id = ?
            ''', (rid,)).fetchone()
            conn.close()
            self._send_json(dict_row(row))
        except Exception as e:
            try:
                conn.execute('ROLLBACK')
            except:
                pass
            conn.close()
            self._error(f'更新失败: {str(e)}', 500)

    def _delete_rehearsal(self, rid):
        conn = get_db()
        cur = conn.execute('DELETE FROM rehearsals WHERE id = ?', (rid,))
        conn.commit()
        conn.close()
        if cur.rowcount == 0:
            return self._error('排练计划不存在', 404)
        self._send_json({'deleted': True})

    # ---- Performances ----
    def _list_performances(self):
        conn = get_db()
        rows = conn.execute('''
            SELECT p.*, r.rehearsal_date, r.start_time, r.end_time, r.venue,
                   s.name AS script_name, a.nickname, a.specialty AS actor_specialty, a.status AS actor_status
            FROM performances p
            JOIN rehearsals r ON p.rehearsal_id = r.id
            JOIN scripts s ON r.script_id = s.id
            JOIN actors a ON p.actor_id = a.id
            ORDER BY p.id DESC
        ''').fetchall()
        conn.close()
        self._send_json(dict_rows(rows))

    def _create_performance(self, body):
        rehearsal_id = body.get('rehearsal_id')
        actor_id = body.get('actor_id')
        if not rehearsal_id or not actor_id:
            return self._error('请选择排练和演员')
        conn = get_db()
        try:
            actor = conn.execute('SELECT status FROM actors WHERE id = ?', (actor_id,)).fetchone()
            if not actor:
                conn.close()
                return self._error('演员不存在')
            if actor['status'] != '在团':
                conn.close()
                return self._error('只有"在团"状态的演员才能参演')
            rehearsal = conn.execute('SELECT id FROM rehearsals WHERE id = ?', (rehearsal_id,)).fetchone()
            if not rehearsal:
                conn.close()
                return self._error('排练计划不存在')
            cur = conn.execute(
                'INSERT INTO performances (rehearsal_id, actor_id) VALUES (?,?)',
                (rehearsal_id, actor_id)
            )
            conn.commit()
            new_id = cur.lastrowid
            row = conn.execute('''
                SELECT p.*, r.rehearsal_date, r.start_time, r.end_time, r.venue,
                       s.name AS script_name, a.nickname, a.specialty AS actor_specialty, a.status AS actor_status
                FROM performances p
                JOIN rehearsals r ON p.rehearsal_id = r.id
                JOIN scripts s ON r.script_id = s.id
                JOIN actors a ON p.actor_id = a.id
                WHERE p.id = ?
            ''', (new_id,)).fetchone()
            conn.close()
            self._send_json(dict_row(row), 201)
        except sqlite3.IntegrityError:
            conn.close()
            return self._error('该演员已安排在此次排练中，不能重复安排')
        except Exception as e:
            conn.close()
            self._error(f'创建失败: {str(e)}', 500)

    def _delete_performance(self, pid):
        conn = get_db()
        cur = conn.execute('DELETE FROM performances WHERE id = ?', (pid,))
        conn.commit()
        conn.close()
        if cur.rowcount == 0:
            return self._error('参演记录不存在', 404)
        self._send_json({'deleted': True})

    # ---- Stats ----
    def _stats_script_rehearsals(self, script_id):
        if not script_id:
            return self._error('请提供 script_id 参数')
        conn = get_db()
        script = conn.execute('SELECT * FROM scripts WHERE id = ?', (script_id,)).fetchone()
        if not script:
            conn.close()
            return self._error('剧本不存在', 404)
        row = conn.execute('''
            SELECT COUNT(*) AS rehearsal_count,
                   COALESCE(SUM(s.duration), 0) AS total_duration
            FROM rehearsals r
            JOIN scripts s ON r.script_id = s.id
            WHERE r.script_id = ?
        ''', (script_id,)).fetchone()
        conn.close()
        result = dict_row(row)
        result['script_name'] = script['name']
        result['script_type'] = script['type']
        result['script_duration'] = script['duration']
        self._send_json(result)

    def _stats_monthly_types(self):
        now = datetime.now()
        year = now.year
        month = now.month
        month_start = f'{year}-{month:02d}-01'
        if month == 12:
            next_month_start = f'{year+1}-01-01'
        else:
            next_month_start = f'{year}-{month+1:02d}-01'
        conn = get_db()
        rows = conn.execute('''
            SELECT s.type AS script_type, COUNT(*) AS count
            FROM rehearsals r
            JOIN scripts s ON r.script_id = s.id
            WHERE r.rehearsal_date >= ? AND r.rehearsal_date < ?
            GROUP BY s.type
            ORDER BY count DESC
        ''', (month_start, next_month_start)).fetchall()
        conn.close()
        result = {
            'year': year,
            'month': month,
            'types': dict_rows(rows)
        }
        for t in SCRIPT_TYPES:
            if not any(x['script_type'] == t for x in result['types']):
                result['types'].append({'script_type': t, 'count': 0})
        self._send_json(result)

    def log_message(self, format, *args):
        return


def main():
    init_db()
    host = 'localhost'
    port = 6284
    print(f'话剧社管理系统启动中...')
    print(f'访问地址: http://{host}:{port}')
    server = HTTPServer((host, port), TheaterHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\n服务器已停止')
        server.server_close()


if __name__ == '__main__':
    main()
