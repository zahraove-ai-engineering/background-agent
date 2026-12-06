import json, tempfile, unittest
from pathlib import Path
import httpx
from agent import Engine

class Service:
    def __init__(self, fault):
        self.fault=fault; self.version=1; self.receipts={}; self.calls=[]; self.lose_reply=False; self.stale=False
    def __call__(self, req):
        path=req.url.path
        if path=='/state': return httpx.Response(200,json={'healthy':self.fault=='healthy','version':self.version})
        if path=='/logs': return httpx.Response(200,json=[{'code':{'feature':'feature_error','release':'release_error','payment':'payment_down'}[self.fault]}] if self.fault!='healthy' else [])
        if path=='/changes': return httpx.Response(200,json=[{'kind':self.fault}])
        p=json.loads(req.content); self.calls.append(p)
        if p['actionId'] in self.receipts:
            assert self.receipts[p['actionId']]==p
            return httpx.Response(200,json={'status':'ok'})
        if self.stale:
            self.stale=False; self.version+=1
        if p['expectedVersion']!=self.version: return httpx.Response(409,json={'status':'stale'})
        assert (self.fault,p['name']) in [('feature','disable_feature'),('release','rollback_release')]
        self.receipts[p['actionId']]=p; self.version+=1; self.fault='healthy'
        if self.lose_reply:
            self.lose_reply=False; raise httpx.ReadTimeout('lost reply',request=req)
        return httpx.Response(200,json={'status':'ok'})

class Tests(unittest.TestCase):
    def setup_case(self,fault):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.path=str(Path(tmp.name)/'agent.db'); self.s=Service(fault)
        self.client=httpx.Client(base_url='http://test',transport=httpx.MockTransport(self.s)); self.addCleanup(self.client.close)
        self.e=Engine(self.path,self.client); self.e.event({'id':'alert','type':'health.alert'})
    def row(self):
        with self.e.db() as c: return dict(c.execute('SELECT * FROM incidents').fetchone())
    def test_feature_and_verify(self):
        self.setup_case('feature'); self.e.tick(); self.assertEqual(self.row()['status'],'running'); self.e.tick(); self.assertEqual(self.row()['status'],'fixed'); self.assertEqual(len(self.s.receipts),1)
    def test_approval_and_restart(self):
        self.setup_case('release'); self.e.tick(); r=self.row(); self.assertEqual(r['status'],'waiting'); self.assertFalse(self.s.calls)
        self.e=Engine(self.path,self.client); self.assertTrue(self.e.answer(r['id'],'approve',1)); self.e.tick(); self.e.tick(); self.assertEqual(self.row()['status'],'fixed')
    def test_reject(self):
        self.setup_case('release'); self.e.tick(); r=self.row(); self.e.answer(r['id'],'reject',1); self.e.tick(); self.assertFalse(self.s.calls); self.assertEqual(self.row()['status'],'waiting')
    def test_payment(self):
        self.setup_case('payment'); self.e.tick(); self.e.tick(); self.assertEqual(self.row()['status'],'waiting'); self.assertFalse(self.s.calls); self.s.fault='healthy'; self.s.version+=1; self.e.tick(); self.assertEqual(self.row()['status'],'fixed')
    def test_lost_reply(self):
        self.setup_case('feature'); self.s.lose_reply=True; self.e.tick(); self.assertTrue(self.row()['pending']); self.e=Engine(self.path,self.client); self.e.tick(); self.e.tick(); self.assertEqual(self.row()['status'],'fixed'); self.assertEqual(self.s.calls[0],self.s.calls[1]); self.assertEqual(len(self.s.receipts),1)
    def test_stale_requires_new_approval(self):
        self.setup_case('release'); self.e.tick(); r=self.row(); self.e.answer(r['id'],'approve',1); self.s.stale=True; self.e.tick(); self.e.tick(); self.assertEqual(self.row()['status'],'waiting'); self.assertEqual(self.row()['version'],2); self.assertFalse(self.s.receipts)
    def test_duplicate_event(self):
        self.setup_case('feature'); self.e.tick(); self.e.tick(); self.e.event({'id':'alert','type':'health.alert'});
        with self.e.db() as c: self.assertEqual(c.execute('SELECT count(*) FROM incidents').fetchone()[0],1)
    def test_budget(self):
        self.setup_case('feature'); self.e.max_attempts=1; self.s.lose_reply=True; self.e.tick(); self.assertEqual(self.row()['status'],'stopped'); self.assertTrue(self.row()['pending'])
if __name__=='__main__': unittest.main()
