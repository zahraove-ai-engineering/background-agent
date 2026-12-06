"""Local practice service with durable idempotency receipts and webhook outbox."""
import json, os, sqlite3, uuid, asyncio
from contextlib import asynccontextmanager, contextmanager
import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

DB=os.getenv('SERVICE_DB','service.db')
@contextmanager
def db():
    c=sqlite3.connect(DB,timeout=10); c.row_factory=sqlite3.Row
    try:
        with c: yield c
    finally: c.close()

def emit(c,kind):
    eid=str(uuid.uuid4()); c.execute('INSERT INTO outbox VALUES (?,?)',(eid,kind))

def init():
    with db() as c:
        c.executescript('''CREATE TABLE IF NOT EXISTS state(id INTEGER PRIMARY KEY, version INTEGER, fault TEXT); INSERT OR IGNORE INTO state VALUES(1,1,'healthy'); CREATE TABLE IF NOT EXISTS receipts(id TEXT PRIMARY KEY, payload TEXT); CREATE TABLE IF NOT EXISTS outbox(id TEXT PRIMARY KEY,type TEXT);''')
        emit(c,'service.started')

async def deliver():
    async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
        while True:
            with db() as c: rows=c.execute('SELECT * FROM outbox ORDER BY rowid').fetchall()
            for row in rows:
                try:
                    res=await client.post(os.getenv('AGENT_WEBHOOK','http://127.0.0.1:3001/api/service/events'),json=dict(row))
                    if res.status_code==200:
                        with db() as c: c.execute('DELETE FROM outbox WHERE id=?',(row['id'],))
                    else: break
                except httpx.HTTPError: break
            await asyncio.sleep(1)

@asynccontextmanager
async def lifespan(app):
    init(); task=asyncio.create_task(deliver())
    try: yield
    finally:
        task.cancel(); await asyncio.gather(task,return_exceptions=True)
app=FastAPI(lifespan=lifespan)

def snapshot():
    with db() as c: return dict(c.execute('SELECT * FROM state').fetchone())
@app.get('/state')
def state():
    s=snapshot(); return {'version':s['version'],'healthy':s['fault']=='healthy'}
@app.get('/logs')
def logs():
    fault=snapshot()['fault']; return [] if fault=='healthy' else [{'code':{'feature':'feature_error','release':'release_error','payment':'payment_down'}[fault]}]
@app.get('/changes')
def changes():
    fault=snapshot()['fault']; return [{'kind':fault}] if fault in ('feature','release') else []
class Operation(BaseModel):
    actionId:str
    name:str
    expectedVersion:int
@app.post('/operations')
def operate(op:Operation):
    payload=json.dumps(op.model_dump(),sort_keys=True)
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        receipt=c.execute('SELECT payload FROM receipts WHERE id=?',(op.actionId,)).fetchone()
        if receipt:
            if receipt['payload']!=payload: raise HTTPException(422,'actionId payload mismatch')
            return {'status':'ok','replayed':True}
        s=c.execute('SELECT * FROM state').fetchone()
        if s['version']!=op.expectedVersion:
            from fastapi.responses import JSONResponse
            return JSONResponse({'status':'stale'},status_code=409)
        if (s['fault'],op.name) not in [('feature','disable_feature'),('release','rollback_release')]: raise HTTPException(422,'Invalid operation for state')
        c.execute("UPDATE state SET fault='healthy',version=version+1")
        c.execute('INSERT INTO receipts VALUES (?,?)',(op.actionId,payload)); emit(c,'health.recovered')
        return {'status':'ok'}
@app.post('/demo/{fault}')
def inject(fault:str):
    if fault not in ('feature','release','payment','healthy'): raise HTTPException(400,'Unknown scenario')
    with db() as c:
        c.execute('UPDATE state SET fault=?,version=version+1',(fault,)); emit(c,'health.recovered' if fault=='healthy' else 'health.alert')
    return state()
