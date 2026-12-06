"""Webhook API, one durable worker and three local dashboard pages."""
import asyncio, html, os, json
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from agent import Engine

engine=Engine(os.getenv('AGENT_DB','agent.db'))
async def worker():
    while True:
        await asyncio.to_thread(engine.tick)
        await asyncio.sleep(1)
@asynccontextmanager
async def lifespan(app):
    task=asyncio.create_task(worker())
    app.state.worker = task
    try: yield
    finally:
        task.cancel(); await asyncio.gather(task,return_exceptions=True)
app=FastAPI(lifespan=lifespan)
@app.get('/healthz')
def healthz(request: Request):
    if request.app.state.worker.done():
        raise HTTPException(503, 'Worker stopped')
    with engine.db() as connection:
        connection.execute('SELECT id FROM incidents LIMIT 1').fetchone()
    return {'status': 'ok'}


class Event(BaseModel):
    id:str
    type:str
@app.post('/api/service/events')
def event(e:Event):
    engine.event(e.model_dump()); return {'ok':True}
class Answer(BaseModel):
    answer:str
    version:int
@app.post('/api/incidents/{iid}/answer')
def answer(iid:str,a:Answer):
    if not a.answer.strip(): raise HTTPException(400,'Empty answer')
    if not engine.answer(iid,a.answer,a.version): raise HTTPException(409,'Question is no longer current')
    return {'ok':True}

def page(title,body):
    return HTMLResponse('''<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><style>body{font:16px system-ui;max-width:950px;margin:40px auto;padding:16px;background:#f4f6fa;color:#17233b}nav a{margin-right:20px}article{background:white;padding:18px;margin:14px 0;border-radius:10px;overflow-wrap:anywhere}button,input{padding:9px;margin:5px}small{color:#555}</style><nav><a href="/">Inbox</a><a href="/activity">Activity</a><a href="/events">Events</a></nav><h1>'''+title+'</h1>'+body+'''<script>async function reply(id,v,a){let r=await fetch('/api/incidents/'+id+'/answer',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({answer:a,version:v})});if(!r.ok)alert(await r.text());location.reload()}</script>''')

def rows(table):
    with engine.db() as c: return [dict(r) for r in c.execute('SELECT * FROM '+table+' ORDER BY rowid DESC LIMIT 100')]
def esc(x): return html.escape(str(x))
@app.get('/',response_class=HTMLResponse)
def inbox():
    body=''
    for r in rows('incidents'):
        iid=r['id']; v=r['version']; body+=f"<article><b>{esc(r['status'])}</b> · attempts {r['attempts']}<p>{esc(iid)}</p>"
        if r['status']=='waiting':
            body+=f"<p>{esc(r['question'])}</p>"
            if r['question']=='Approve rollback?':
                for a in ('approve','reject'): body+=f'<button onclick="reply(\'{iid}\',{v},\'{a}\')">{a}</button>'
            else: body+=f'<input id="a{iid}" placeholder="Your response"><button onclick="reply(\'{iid}\',{v},document.getElementById(\'a{iid}\').value)">Send</button>'
        body+='</article>'
    return page('Incident inbox',body or '<p>No incidents yet.</p>')
@app.get('/activity',response_class=HTMLResponse)
def activity(): return page('Activity',''.join('<article>'+esc(r['message'])+'<br><small>'+esc(r['incident'])+'</small></article>' for r in rows('activity')))
@app.get('/events',response_class=HTMLResponse)
def events():
    try: health=esc(engine.get('/state'))
    except Exception: health='Unavailable'
    return page('Events','<article>Current state: '+health+'</article>'+''.join('<article>'+esc(r['type'])+' · '+esc(r['id'])+'</article>' for r in rows('events')))
