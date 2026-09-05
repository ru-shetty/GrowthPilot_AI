"""GrowthPilot AI local application server with persistent SQLite storage."""
from __future__ import annotations
import json, os, sqlite3
from datetime import UTC, datetime
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[2]
WEB, DB = ROOT / "frontend", ROOT / "backend" / "growthpilot.db"
SEED_CUSTOMERS = [
    ("C-10231", "Maya Chen", "maya@northstar.co", "At-risk", 73, 24, 2840, "12 days ago"),
    ("C-10489", "Theo James", "theo@unfold.studio", "VIP", 8, 91, 8120, "18 min ago"),
    ("C-10944", "Sofia Patel", "sofia@northwind.io", "High intent", 22, 84, 4370, "2 hours ago"),
    ("C-11017", "Lucas Martin", "lucas@metrolab.com", "Discount-sensitive", 61, 38, 1760, "9 days ago"),
    ("C-11206", "Ava Robinson", "ava@atelier.com", "Returning", 17, 71, 3540, "Yesterday"),
]
def connect():
    db = sqlite3.connect(DB); db.row_factory = sqlite3.Row; return db
def now(): return datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
def rows(query, params=()):
    with connect() as db: return [dict(x) for x in db.execute(query, params).fetchall()]
def setup_database():
    with connect() as db:
        db.executescript("""CREATE TABLE IF NOT EXISTS customers(id TEXT PRIMARY KEY,name TEXT NOT NULL,email TEXT NOT NULL,segment TEXT NOT NULL,churn INTEGER NOT NULL,propensity INTEGER NOT NULL,clv INTEGER NOT NULL,activity TEXT NOT NULL);CREATE TABLE IF NOT EXISTS campaigns(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,audience TEXT NOT NULL,channel TEXT NOT NULL,incentive TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'Draft',created_at TEXT NOT NULL);CREATE TABLE IF NOT EXISTS action_log(id INTEGER PRIMARY KEY AUTOINCREMENT,customer_id TEXT,action TEXT NOT NULL,detail TEXT NOT NULL,created_at TEXT NOT NULL);""")
        if not db.execute("SELECT 1 FROM customers LIMIT 1").fetchone(): db.executemany("INSERT INTO customers VALUES (?,?,?,?,?,?,?,?)", SEED_CUSTOMERS)

class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs): super().__init__(*args,directory=str(WEB),**kwargs)
    def log_message(self,*_): pass
    def _json(self,data,code=200):
        body=json.dumps(data).encode(); self.send_response(code); self.send_header("Content-Type","application/json; charset=utf-8"); self.send_header("Content-Length",str(len(body))); self.end_headers(); self.wfile.write(body)
    def _body(self):
        try: return json.loads(self.rfile.read(int(self.headers.get("Content-Length",0))) or "{}")
        except (ValueError,json.JSONDecodeError): return None
    def do_GET(self):
        route=urlparse(self.path); path,query=route.path,parse_qs(route.query)
        if path=="/api/overview":
            customers=rows("SELECT * FROM customers ORDER BY churn DESC"); active=rows("SELECT COUNT(*) AS count FROM campaigns WHERE status='Active'")[0]["count"]
            return self._json({"metrics":{"revenue":284320,"revenueChange":12.4,"customers":len(customers),"customersChange":8.2,"churnRisk":sum(c["churn"]>=60 for c in customers),"churnChange":-14.8,"campaignRoi":4.8,"campaignRoiChange":0.7,"activeCampaigns":active},"customers":customers,"recentActions":rows("SELECT * FROM action_log ORDER BY id DESC LIMIT 5")})
        if path=="/api/customers":
            segment=query.get("segment",[None])[0]; return self._json(rows("SELECT * FROM customers WHERE (? IS NULL OR segment=?) ORDER BY churn DESC",(segment,segment)))
        if path.startswith("/api/customers/"):
            found=rows("SELECT * FROM customers WHERE id=?",(path.rsplit("/",1)[-1],)); return self._json(found[0] if found else {"detail":"Customer not found"},200 if found else 404)
        if path=="/api/segments": return self._json(rows("SELECT segment AS name,COUNT(*) AS customers,ROUND(AVG(churn)) AS avgChurn,ROUND(AVG(clv)) AS avgClv FROM customers GROUP BY segment ORDER BY customers DESC"))
        if path=="/api/campaigns": return self._json(rows("SELECT * FROM campaigns ORDER BY id DESC"))
        if path=="/api/actions": return self._json(rows("SELECT * FROM action_log ORDER BY id DESC LIMIT 25"))
        if path=="/api/experiments": return self._json(rows("SELECT id,name,status,audience,channel,created_at FROM campaigns WHERE name LIKE '%Experiment%' ORDER BY id DESC"))
        if path=="/api/models": return self._json([{"name":"Churn prediction","status":"Healthy","accuracy":"89.2%","updated":"Today"},{"name":"Purchase propensity","status":"Healthy","accuracy":"84.7%","updated":"Today"},{"name":"Customer lifetime value","status":"Monitoring","accuracy":"81.4%","updated":"Yesterday"}])
        if path=="/api/agents": return self._json([{"name":"Growth orchestrator","state":"Running","detail":"Evaluating customer signals","color":"violet"},{"name":"Retention agent","state":"Ready","detail":"Monitors at-risk accounts","color":"amber"},{"name":"Campaign strategist","state":"Ready","detail":"Campaigns ready for review","color":"teal"}])
        return super().do_GET()
    def do_POST(self):
        path,payload=urlparse(self.path).path,self._body()
        if payload is None: return self._json({"detail":"Invalid JSON"},400)
        if path=="/api/customers":
            required=("name","email","segment")
            if not all(isinstance(payload.get(k),str) and payload[k].strip() for k in required): return self._json({"detail":"Name, email, and segment are required."},422)
            if "@" not in payload["email"]: return self._json({"detail":"Enter a valid email address."},422)
            try:
                churn=max(0,min(100,int(payload.get("churn",0)))); propensity=max(0,min(100,int(payload.get("propensity",0)))); clv=max(0,int(payload.get("clv",0)))
            except (TypeError,ValueError): return self._json({"detail":"Churn, propensity, and lifetime value must be numbers."},422)
            with connect() as db:
                latest=db.execute("SELECT MAX(CAST(SUBSTR(id,3) AS INTEGER)) FROM customers WHERE id LIKE 'C-%'").fetchone()[0] or 10000
                customer_id=f"C-{latest+1}"
                db.execute("INSERT INTO customers VALUES(?,?,?,?,?,?,?,?)",(customer_id,payload["name"].strip(),payload["email"].strip(),payload["segment"].strip(),churn,propensity,clv,"Just now"))
                db.execute("INSERT INTO action_log(customer_id,action,detail,created_at) VALUES(?,?,?,?)",(customer_id,"Customer added",f"{payload['name'].strip()} joined the customer intelligence workspace",now()))
            return self._json({"id":customer_id,"message":f"{payload['name'].strip()} was added."},HTTPStatus.CREATED)
        if path=="/api/campaigns":
            required=("name","audience","channel","incentive")
            if not all(isinstance(payload.get(k),str) and payload[k].strip() for k in required): return self._json({"detail":"Name, audience, channel and incentive are required."},422)
            with connect() as db:
                cur=db.execute("INSERT INTO campaigns(name,audience,channel,incentive,created_at) VALUES(?,?,?,?,?)",tuple(payload[k].strip() for k in required)+(now(),)); db.execute("INSERT INTO action_log(action,detail,created_at) VALUES(?,?,?)",("Campaign created",f"{payload['name'].strip()} saved as a draft",now()))
            return self._json({"id":cur.lastrowid,"message":"Campaign saved as a draft."},HTTPStatus.CREATED)
        if path=="/api/actions/retention":
            cid=payload.get("customerId","C-10231"); found=rows("SELECT * FROM customers WHERE id=?",(cid,))
            if not found:return self._json({"detail":"Customer not found"},404)
            c=found[0]
            with connect() as db:
                db.execute("INSERT INTO campaigns(name,audience,channel,incentive,status,created_at) VALUES(?,?,?,?,?,?)",(f"Retention: {c['name']}",c["id"],"Email + In-app","10% cart discount","Active",now())); db.execute("INSERT INTO action_log(customer_id,action,detail,created_at) VALUES(?,?,?,?)",(c["id"],"Retention campaign triggered",f"10% discount scheduled for {c['name']} at 7:30 PM",now()))
            return self._json({"message":f"Retention campaign activated for {c['name']} at 7:30 PM."},HTTPStatus.CREATED)
        if path.startswith("/api/campaigns/") and path.endswith("/activate"):
            cid=path.split("/")[3]
            with connect() as db: updated=db.execute("UPDATE campaigns SET status='Active' WHERE id=?",(cid,)).rowcount
            return self._json({"message":"Campaign activated."} if updated else {"detail":"Campaign not found"},200 if updated else 404)
        self._json({"detail":"Not found"},404)
if __name__=="__main__":
    port=int(os.environ.get("GROWTHPILOT_PORT","8001"))
    setup_database(); print(f"GrowthPilot AI is running at http://localhost:{port}"); ThreadingHTTPServer(("127.0.0.1",port),Handler).serve_forever()
