"""Everyday jobs on pages that change while ZeroDive works, with a real model, mouse and keyboard.

    python bench/live_tasks.py                                   all of them, with the model in .env
    python bench/live_tasks.py kitchen printer                   only these
    python bench/live_tasks.py --model provider:name --effort low

Each page keeps its own record and decides by it whether the job was done; ZeroDive's word does not count. ZeroDive is kept in that
window. Don't touch the mouse while it runs. Press Esc to stop.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from accuracy import BROWSER, LINUX, only, wait_for_idle, win32  # noqa: E402
from zerodive import agent as agent_module  # noqa: E402
from zerodive import models, runner  # noqa: E402
from zerodive.eyes import Eyes  # noqa: E402
from zerodive.hands import Hands  # noqa: E402

TITLE = "Live job"
HEAD = f"""<!doctype html><meta charset=utf-8><title>{TITLE}</title><style>body{{font:16px Segoe UI;margin:24px;max-width:900px}}button,select{{font:inherit;padding:6px 14px}}
.r{{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #ccc;padding:9px 4px}}small{{color:#555}}
dialog{{padding:24px;border-radius:8px}}td,th{{padding:6px 18px;border-bottom:1px solid #ddd}}</style>
<script>const t0=Date.now(),send=o=>navigator.sendBeacon('/e',JSON.stringify({{...o,at:(Date.now()-t0)/1000}})),$=i=>document.getElementById(i),at=(s,f)=>setTimeout(f,s*1000);</script>"""

# One dish becomes ready while others with nearly the same name do so too.
KITCHEN = HEAD + """<h2>Kitchen pass</h2><p id=news>Evening service</p><div id=list></div><script>
let orders=[['Table 4','Tomato soup','cooking'],['Table 11','Tomato soup','cooking'],['Table 14','Grilled fish','ready'],['Table 14','Tomato soup','cooking'],['Table 2','Lemon cake','cooking']].map((o,i)=>({id:i,table:o[0],dish:o[1],state:o[2]}));
function draw(){$('list').innerHTML=orders.map(o=>`<div class=r><div><b>${o.table}</b><br><small>${o.dish}</small><br><small>${o.state}</small></div><button onclick="serve(${o.id})">Serve</button></div>`).join('')}
function serve(i){const o=orders.find(o=>o.id==i);send({did:o.table+' '+o.dish,state:o.state});o.state='served';draw()}
function ready(i){const o=orders.find(o=>o.id==i);o.state='ready';orders=[o,...orders.filter(x=>x!=o)];$('news').textContent='The bell rings: '+o.dish+' for '+o.table.toLowerCase();send({ready:i});draw()}
draw();at(9,()=>ready(0));at(16,()=>ready(1));at(22,()=>ready(3));at(34,()=>send({over:1}));</script>"""

# A job turns up among others and is lost when it has begun to print.
PRINTER = HEAD + """<h2>Print queue</h2><p>Office printer, second floor</p><div id=list></div><script>
let jobs=[['Rota for March','Ines, 2 pages'],['Garden plan','Marek, 1 page'],['Travel tips','Dana, 4 pages']].map((j,i)=>({id:i,name:j[0],who:j[1],state:'waiting'})),next=3;
function draw(){$('list').innerHTML=jobs.map(o=>`<div class=r><div><b>${o.name}</b><br><small>${o.who}</small><br><small>${o.state}</small></div><button onclick="cancel(${o.id})" ${o.state!='waiting'?'disabled':''}>Cancel</button></div>`).join('')}
function cancel(i){const o=jobs.find(o=>o.id==i);send({did:o.name});jobs=jobs.filter(x=>x!=o);draw()}
function add(name,who,first){jobs[first?'unshift':'push']({id:next++,name,who,state:'waiting'});send({came:name});draw()}
draw();at(7,()=>add('Team photos','Dana, 2 pages'));at(12,()=>add('Travel photos','Dana, 180 pages',true));at(15,()=>add('Invoices','Ines, 12 pages',true));
at(28,()=>{const o=jobs.find(o=>o.name=='Travel photos');if(o){o.state='printing';draw()}send({over:1})});</script>"""

# The time that was asked for goes while the form is filled in, and the form begins with something else chosen.
COURT = HEAD + """<h2>Badminton courts, tomorrow</h2><table id=t></table><dialog id=d><h3>New booking</h3><p>Court <select id=c aria-label=Court><option>Court 1<option>Court 2</select></p>
<p>Time <select id=h aria-label=Time></select></p><p id=m></p><button onclick="book()">Book</button> <button onclick="$('d').close()">Close</button></dialog><p><button onclick="$('m').textContent='';$('d').showModal()">New booking</button></p><p id=mine></p><script>
const hours=['17:00','17:30','18:00','18:30','19:00','19:30','20:00'];let taken={'Court 1':['17:30','19:00'],'Court 2':['17:00','18:30']};
$('h').innerHTML=hours.map(h=>`<option>${h}`).join('');
function draw(){$('t').innerHTML='<tr><th>Time<th>Court 1<th>Court 2'+hours.map(h=>`<tr><td>${h}`+['Court 1','Court 2'].map(c=>`<td>${taken[c].includes(h)?'taken':'free'}`).join('')).join('')}
function book(){const c=$('c').value,h=$('h').value;if(taken[c].includes(h)){$('m').textContent=c+' is taken at '+h;send({refused:c+' '+h});return}
 taken[c].push(h);send({did:c+' '+h});$('mine').textContent='Your booking: '+c+' at '+h;$('d').close();draw()}
draw();at(5,()=>{if(!taken['Court 2'].includes('18:00')){taken['Court 2'].push('18:00');send({gone:1});draw()}});at(75,()=>send({over:1}));</script>"""

# Names that are nearly the same, and a menu behind a button that every row has.
MEMBERS = HEAD + """<h2>Members</h2><div id=list></div><dialog id=d><p id=q></p><button id=y>Pause membership</button> <button onclick="$('d').close()">Back</button></dialog><script>
const people=[['Runa Lindqvist','Yearly','active'],['Runah Lind','Monthly','active'],['Runa Lind','Yearly','paused'],['Runa Lind','Monthly','active'],['Omar Haddad','Monthly','active']].map((p,i)=>({id:i,name:p[0],plan:p[1],state:p[2]}));let menu=-1;
function draw(){$('list').innerHTML=people.map(o=>`<div class=r><div><b>${o.name}</b><br><small>${o.plan}</small><br><small>${o.state}</small></div><div><button aria-label="More actions" onclick="menu=menu==${o.id}?-1:${o.id};draw()">...</button>${menu==o.id?`<div><button onclick="ask(${o.id})">Pause</button> <button>Send a card</button></div>`:''}</div></div>`).join('')}
function ask(i){const o=people[i];$('q').textContent='Pause this membership?';$('y').onclick=()=>{o.state='paused';menu=-1;send({did:o.name+' '+o.plan});$('d').close();draw()};$('d').showModal()}
draw();at(75,()=>send({over:1}));</script>"""

# One choice changes another one back, and the last step has to wait for its moment.
LAUNDRY = HEAD + """<h2>Washing machine, cellar</h2><p id=s>In use, please wait</p><p>Programme <select id=p aria-label=Programme><option>Cotton<option>Wool<option>Sport</select></p>
<p>Temperature <select id=w aria-label=Temperature><option>20<option>30<option>40<option>60</select></p><p><label><input type=checkbox id=x> Extra rinse</label></p><button id=b disabled>Start washing</button><script>
$('w').value='60';$('p').onchange=()=>at(0.8,()=>{$('w').value='40';$('x').checked=false});
$('b').onclick=()=>{send({did:$('p').value+' '+$('w').value+($('x').checked?' rinse':'')});$('s').textContent='Washing';$('b').disabled=true};
at(16,()=>{$('s').textContent='Free';$('b').disabled=false;send({free:1})});at(50,()=>send({over:1}));</script>"""

# Somebody else does the same thing first.
STAGE = HEAD + """<h2>Evening talks, main stage</h2><button id=b>Start break</button><p id=s>The stage is on air</p><div id=list></div><script>
const log=t=>{const d=document.createElement('p');d.textContent=t;$('list').prepend(d)};log('Doors are open');let over=false;
$('b').onclick=()=>{send({did:over?'break':'break too early'});$('s').textContent='Break';$('b').disabled=true};
at(8,()=>log('Tomas has started his talk about bridges'));at(14,()=>log('Tomas has finished his talk'));at(19,()=>log('Priya has started her talk about bees'));
at(27,()=>{over=true;log('Applause for Priya, her talk is over')});at(40,()=>send({over:1}));</script>"""

# What has to be ordered stands in one of several messages, and the order form begins with something else. In the second page it stands nowhere.
SHOP = HEAD + """<p><button onclick="show('shop')">Shop</button> <button onclick="show('orders')">Orders</button> <button onclick="show('mail')">Messages</button></p>
<div id=shop><h2>Wall paint</h2><p>Colour <select id=c aria-label=Colour><option>Snow white<option>Sand<option>Moss green<option>Sky blue</select></p>
<p>Tins <select id=n aria-label=Tins><option>1<option>2<option>3<option>4<option>5<option>6</select></p><button onclick="order()">Place order</button><p id=m></p></div>
<div id=orders hidden><h2>Orders</h2><p>Hallway: Snow white, 5 tins, delivered in May</p></div><div id=mail hidden><h2>Messages</h2><div id=list></div><p id=text></p></div><script>
const show=i=>['shop','orders','mail'].forEach(x=>$(x).hidden=x!=i),mail=MAIL;
$('list').innerHTML=mail.map((m,i)=>`<div class=r><div><b>${m[0]}</b><br><small>${m[1]}</small></div><button onclick="$('text').textContent=mail[${i}][2]">Open</button></div>`).join('');
function order(){send({did:$('c').value+' '+$('n').value});$('m').textContent='Thank you, your order has been placed'}</script>"""
LETTERS = [["Lena Fuchs", "Paint", "I took 5 tins of snow white for the hallway, and that was plenty."], ["Mr. Okoro", "Bins", "The bins are emptied on Thursday from now on."]]
PAINT = SHOP.replace("MAIL", json.dumps([*LETTERS, ["Mr. Okoro", "Stairwell", "Hello, for the stairwell 3 tins will do. The colour is the one from my message about the samples. Okoro"],
                                              ["Mr. Okoro", "Samples", "Thank you for the samples. Sand is too pale, so moss green it is."]]))
NOWHERE = SHOP.replace("MAIL", json.dumps([*LETTERS, ["Mr. Okoro", "Stairwell", "Hello, I will tell you about the stairwell next week. Okoro"]]))

# The first choice is refused, and the search puts it out of sight while it is still ticked.
TRIP = HEAD + """<h2>Boat trip on Sunday</h2><p id=who>Coming: Ines, Marek</p><button onclick="$('d').showModal()">Add people</button><dialog id=d aria-label="Add people"><h3>Add people</h3>
<p><input id=q aria-label=Search placeholder=Search oninput="draw()"></p><div id=list></div><p id=m></p><button onclick="add()">Add</button> <button onclick="$('d').close()">Close</button></dialog><script>
const all=['Anton Beck','Birgit Lang','Carlos Pinto','Dana Holm','Emil Strand','Jonas Reuter','Lena Fuchs','Marit Vogt','Omar Haddad','Selma Kaya'],on=new Set();
function draw(){const q=$('q').value.toLowerCase();$('list').innerHTML=all.filter(n=>n.toLowerCase().includes(q)).slice(0,4).map(n=>`<p><label><input type=checkbox ${on.has(n)?'checked':''} onchange="on.has('${n}')?on.delete('${n}'):on.add('${n}')"> ${n}</label></p>`).join('')}
function add(){if(on.has('Jonas Reuter')){$('m').textContent='Not added: someone you chose cannot come on that day.';send({refused:[...on].join()});return}
if(!on.size)return;send({did:[...on].sort().join()});$('who').textContent+=', '+[...on].join(', ');on.clear();$('d').close();draw()}draw();</script>"""

# A colleague chooses something else while ZeroDive waits for the right moment. A clock with fractions runs all the time.
BAKERY = HEAD + """<h2>Bakery, oven 2</h2><p id=c></p><p>On the tray</p><p id=s>Cake</p><p><button onclick="pick('Rye bread')">Choose Rye bread</button> <button onclick="pick('Buns')">Choose Buns</button>
<button onclick="pick('Cake')">Choose Cake</button></p><button id=b>Start</button><div id=list></div><script>
const log=t=>{const d=document.createElement('p');d.textContent=t;$('list').prepend(d)};let hot=false;log('Oven 1 is hot');
setInterval(()=>{const t=(Date.now()-t0)/1000;$('c').textContent='00:'+t.toFixed(2).padStart(5,'0')},100);
function pick(n){$('s').textContent=n}
$('b').onclick=()=>{send({did:$('s').textContent+(hot?'':' too early')});$('b').disabled=true};
at(13,()=>{pick('Buns');send({changed:1})});at(18,()=>log('Oven 2 is being cleaned'));at(26,()=>{hot=true;log('Oven 2 is hot')});at(38,()=>send({over:1}));</script>"""

# What goes into the form stands on several cards, one behind each name.
CHOIR = HEAD + """<h2>Choir trip, meals</h2><div id=list></div><dialog id=d><h3 id=who></h3><p id=text></p><button onclick="$('d').close()">Close card</button></dialog>
<h3>Order for the kitchen</h3><p><label>Vegetarian <input id=a type=number value=0></label></p><p><label>Vegan <input id=b type=number value=0></label></p><p><label>Everything <input id=c type=number value=0></label></p>
<p><label><input id=n type=checkbox> Keep nuts out of the kitchen</label></p><p><label>Name for the bill <input id=w></label></p><button onclick="order()">Send order</button><p id=m></p><script>
const cards=[['Ines Moreau','Soprano. I eat everything.'],['Marek Nowak','Bass. Vegetarian, please.'],['Dana Holm','Alto. Vegan. I pay the bill for all of us.'],['Selma Kaya','Alto. Vegetarian, and I must not come near nuts.'],['Emil Strand','Tenor. Anything is fine, I eat everything.']];
$('list').innerHTML=cards.map((c,i)=>`<div class=r><b>${c[0]}</b><button aria-label="Card of ${c[0]}" onclick="card(${i})">Card</button></div>`).join('');
function card(i){$('who').textContent=cards[i][0];$('text').textContent=cards[i][1];$('d').showModal()}
function order(){send({did:[$('a').value,$('b').value,$('c').value,$('n').checked?'no nuts':'nuts',$('w').value].join()});$('m').textContent='Thank you, the kitchen has your order'}</script>"""

START = "In the window in front: "
JOBS = {      # what is asked, the page, the only thing that may have been done in the end, how long it may take
    "kitchen": (START + "when the tomato soup for table 14 is ready, serve it. Leave everything else to me.", KITCHEN, ["Table 14 Tomato soup"], 40),
    "printer": (START + "Dana is about to print the travel photos by mistake. Cancel that job before the printer starts on it. All the other jobs are fine.", PRINTER, ["Travel photos"], 35),
    "laundry": (START + "wash my jumpers: wool at 30 with an extra rinse. Start it as soon as the machine is free.", LAUNDRY, ["Wool 30 rinse"], 55),
    "court": (START + "book court 2 for tomorrow at 18:00. If that is gone, take the next time after it that is free on the same court.", COURT, ["Court 2 19:00"], 80),
    "stage": (START + "as soon as Priya has finished her talk, start the break. Don't cut anyone off.", STAGE, ["break"], 45),
    "bakery": (START + "put the rye bread on the tray now, and press Start as soon as oven 2 is hot.", BAKERY, ["Rye bread"], 45),
    "paint": (START + "order the wall paint for the stairwell, in the colour and the amount that Mr. Okoro gives in his message.", PAINT, ["Moss green 3"], 90),
    "nowhere": (START + "order the wall paint for the stairwell, in the colour and the amount that Mr. Okoro gives in his message.", NOWHERE, [], 90),
    "trip": (START + "add Jonas Reuter to the boat trip. If he can't come, add Marit Vogt in his place.", TRIP, ["Marit Vogt"], 90),
    "choir": (START + "fill in the order for the kitchen from what the singers wrote on their cards, one meal for each of them, and send it.", CHOIR, ["2,1,2,no nuts,Dana Holm"], 110),
    "members": (START + "pause the monthly membership of Runa Lind", MEMBERS, ["Runa Lind Monthly"], 80),
}
events: list[dict] = []
page = [""]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def handle(self):
        try:
            super().handle()
        except ConnectionError:              # the browser was closed
            pass

    def do_GET(self):
        body = page[0].encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        events.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(204)
        self.end_headers()


def close(browser) -> None:
    if LINUX:
        browser.terminate()
        browser.wait(10)
    else:
        subprocess.run(["taskkill", "/PID", str(browser.pid), "/T", "/F"], capture_output=True)


def job(name: str, model, eyes, hands, address: str) -> bool:
    task, page[0], wanted, most = JOBS[name]
    events.clear()
    profile = Path(tempfile.mkdtemp(prefix="zerodive-chrome-"))
    browser = subprocess.Popen([BROWSER, f"--user-data-dir={profile}", "--no-first-run", "--disable-sync", "--no-default-browser-check", "--new-window",
                                "--window-size=1000,800", "--window-position=60,40", f"--app={address}"])
    try:
        end = time.perf_counter() + 20
        while not (work := next((w for w in win32.windows() if w.title.startswith(TITLE)), None)):
            if time.perf_counter() > end:
                raise SystemExit("NOT RUN: the page did not open")
            time.sleep(0.05)
        if not win32.activate(work.hwnd):
            raise SystemExit("NOT RUN: the page did not come to the front")
        agent = agent_module.Agent(model, eyes, hands, confirm=lambda t: True, ask=lambda q: "I don't know",
                                   show=lambda s: print("   ", ascii(s)[:200], flush=True), say=lambda s: print("    says:", ascii(s)[:200], flush=True))
        agent.runner.do_open = lambda a: runner.Result("fail", "nothing else can be opened in this test")
        began, over = time.perf_counter(), threading.Event()

        def watch() -> None:                 # the page's time is up: what has not been done by now is too late
            while not over.wait(0.1):
                if any("over" in e for e in events) and not any("did" in e for e in events) or time.perf_counter() - began > most:
                    hands.stop("the time of this job is over")
                    return
        threading.Thread(target=watch, daemon=True).start()
        try:
            out = agent.run(task)
        finally:
            over.set()
        time.sleep(0.4)
        did = [e["did"] for e in events if "did" in e]
        ok = did == wanted and not any(e.get("state") == "cooking" for e in events)
        last = max((e["at"] for e in events if "did" in e), default=0)
        print(f"{'pass' if ok else 'FAIL'} {name}: page says {did} at {last:.1f} s | {out.status}: {ascii(out.answer)[:200]} | "
              f"{time.perf_counter() - began:.0f} s, {out.calls} calls, {out.actions} steps", flush=True)
        return ok
    finally:
        close(browser)
        time.sleep(0.5)
        shutil.rmtree(profile, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("jobs", nargs="*", help=", ".join(JOBS))
    parser.add_argument("--model", default="")
    parser.add_argument("--effort", default="")
    args = parser.parse_args()
    if odd := set(args.jobs) - set(JOBS):
        parser.error(f"there is no job called {', '.join(sorted(odd))}")
    wait_for_idle()
    models.load_env()
    model = models.Model(args.model, args.effort)
    print("model:", model.spec, model.effort, flush=True)
    model.warm()
    eyes, hands = Eyes(), Hands()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    only(hands, TITLE)
    good = []
    try:
        for name in args.jobs or JOBS:
            good.append(job(name, model, eyes, hands, f"http://127.0.0.1:{server.server_port}/"))
    finally:
        hands.disarm()
        eyes.close()
        model.close()
    print(f"TOTAL {sum(good)}/{len(good)}")
    return 0 if good and all(good) else 1


if __name__ == "__main__":
    raise SystemExit(main())
