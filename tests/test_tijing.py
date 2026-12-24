import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app
from cpc_integration import Integration, TIJING_ORIGIN, handle


class Request:
    path = '/api/integration/v1/me/tijing'

    def __init__(self, body, origin):
        raw = json.dumps(body).encode()
        self.headers = {'Origin': origin, 'Content-Length': str(len(raw))}
        self.rfile = io.BytesIO(raw)

    def send_json(self, status, body, headers=()):
        self.status, self.body, self.response = status, body, dict(headers)

    def send_error_json(self, status, message):
        self.send_json(status, {'error': message})


class TijingTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        paths = patch.multiple(app, DATA_DIR=root, DB_PATH=root/'test.sqlite',
                               CACHE_DIR=root/'cache', HTTP_CACHE_DIR=root/'cache/http')
        paths.start()
        self.addCleanup(paths.stop)
        app.init_db()
        self.service = Integration(app)
        self.user = {'type': 'user', 'id': '1', 'username': 'fixture'}

    def query(self, keys, origin=TIJING_ORIGIN, **extra):
        request = Request({'keys': keys, **extra}, origin)
        with patch.object(app, 'get_current_principal', return_value=self.user):
            self.assertTrue(handle(request, self.service, post=True))
        return request

    def test_login_and_origin(self):
        r = self.query([], 'https://example.org')
        self.assertEqual(r.status, 403)
        self.assertNotIn('Access-Control-Allow-Origin', r.response)
        for self.user in [None, {'type': 'guest'}]:
            r = self.query([])
            self.assertEqual(r.status, 401)
            self.assertEqual(r.response['Access-Control-Allow-Origin'], TIJING_ORIGIN)
            self.assertEqual(r.response['Access-Control-Allow-Credentials'], 'true')

    def test_no_target_account_or_cross_account_refresh(self):
        self.assertEqual(self.query([], owner='2').status, 400)
        self.assertEqual(self.query(['invalid']).status, 400)
        self.assertEqual(self.query(['qoj:1']*1501).status, 400)
        subject = self.query([]).body['subject']
        self.user['id'] = '2'
        changed = self.query([], subject=subject)
        self.assertEqual(changed.status, 409)
        self.assertNotIn('solved', changed.body)

    def test_only_personal_accepted_and_requested_matches(self):
        with self.service.db() as db:
            for owner, handle, platform, pid, verdict, active in [
                    ('1','one','codeforces','2302D1','AC',1),
                    ('1','one','codeforces','2302D2','WA',1),
                    ('1','one','codeforces','999A','AC',1),
                    ('1','one','atcoder','arc217_b','OK',1),
                    ('1','one','luogu','CF2268C','Accepted',1),
                    ('1','one','vjudge','Gym-105657A','AC',1),
                    ('1','ucup-team123','qoj','6789','AC',1),
                    ('1','disabled','luogu','P13552','AC',0),
                    ('2','other','codeforces','2302D2','AC',1)]:
                db.execute("insert or ignore into handles(owner_type,owner_id,platform,handle,active,created_at) values('user',?,?,?,?,1)",
                           (owner, platform, handle, active))
                db.execute("insert into submissions(owner_type,owner_id,platform,handle,remote_id,problem_id,problem_name,verdict,submitted_at,created_at) values('user',?,?,?,?,?,'fixture',?,1,1)",
                           (owner, platform, handle, owner+pid, pid, verdict))
            db.execute("update handles set stats_json=? where handle='one' and platform='luogu'",
                       (json.dumps({'solvedProblems':[{'problemId':'P18144'}]}),))
        r = self.query(['codeforces:2302D1','codeforces:2302D2','qoj:6789','luogu:P13552',
                        'codeforces:2268C','luogu:P18144','atcoder:arc217_b','qoj:9726','qoj:9726'])
        self.assertEqual(r.status, 200)
        self.assertEqual(set(r.body), {'ok','subject','username','solved'})
        self.assertEqual(r.body['solved'], ['atcoder:arc217_b','codeforces:2268C','codeforces:2302D1',
                                           'luogu:P18144','qoj:9726'])


if __name__ == '__main__':
    unittest.main()
