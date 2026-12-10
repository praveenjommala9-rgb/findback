"""Unit and HTTP integration tests; a test-only Firestore double, no live credentials."""
import base64
import io
import os
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from PIL import Image
from app import app
from store import Store
from workflow import report_data
from matching import evaluate

class Snapshot:
    def __init__(self,data):
        self.exists=data is not None
        self.data=data
    def to_dict(self):return dict(self.data)

class Ref:
    def __init__(self,db,path):self.db,self.path=db,path
    def get(self,transaction=None):return Snapshot(self.db.data.get(self.path))

class Query:
    def __init__(self,db,name,filter_=None,limit_=100,order=None):
        self.db,self.name,self.filter,self.n,self.order=db,name,filter_,limit_,order
    def document(self,key):return Ref(self.db,(self.name,key))
    def where(self,field,op,value):
        assert op=="=="
        return Query(self.db,self.name,(field,value),self.n,self.order)
    def order_by(self,key,direction):
        return Query(self.db,self.name,self.filter,self.n,key)
    def limit(self,n):return Query(self.db,self.name,self.filter,n,self.order)
    def stream(self,transaction=None):
        rows=[v for (name,_),v in self.db.data.items() if name==self.name]
        if self.filter:
            k,v=self.filter;rows=[row for row in rows if row.get(k)==v]
        if self.order:rows.sort(key=lambda r:r[self.order],reverse=True)
        return [Snapshot(row) for row in rows[:self.n]]

class Transaction:
    def __init__(self,db):self.db=db;self.ops=[]
    def set(self,ref,data):self.ops.append(("set",ref,data))
    def create(self,ref,data):self.ops.append(("create",ref,data))
    def update(self,ref,data):self.ops.append(("update",ref,data))
    def commit(self):
        for op,ref,data in self.ops:
            if op=="create":assert ref.path not in self.db.data
            if op=="update":self.db.data[ref.path].update(data)
            else:self.db.data[ref.path]=dict(data)
class DB:
    def __init__(self):self.data={}
    def collection(self,name):return Query(self,name)
    def transaction(self):return Transaction(self)
    def batch(self):return Transaction(self)
class FS:
    @staticmethod
    def transactional(fn):
        def run(tx):
            result=fn(tx);tx.commit();return result
        return run

def sample(kind="Lost",date="2026-12-10T10:00",consent=True):
    buffer=io.BytesIO();Image.new("RGB",(64,64),(20,70,130)).save(buffer,"JPEG")
    return dict(kind=kind,description="Blue water bottle",place="Library",when=date,
                photo=base64.b64encode(buffer.getvalue()).decode(),ai_consent=consent)

class CloudTests(unittest.TestCase):
    def setUp(self):
        self.db=DB();self.store=Store(self.db,FS);self.client=TestClient(app)
        self.patch1=patch("store.cloud",return_value=self.store);self.patch1.start();self.addCleanup(self.patch1.stop)
        self.patch2=patch("store.identity",side_effect=lambda token:token if token in ("owner","finder","admin","stranger") else (_ for _ in ()).throw(ValueError()))
        self.patch2.start();self.addCleanup(self.patch2.stop)
        self.env=patch.dict(os.environ,{"ADMIN_UID":"admin","GEMINI_API_KEY":"fake"});self.env.start();self.addCleanup(self.env.stop)
    def req(self,method,path,uid="owner",data=None):
        return self.client.request(method,path,headers={"Authorization":"Bearer "+uid},json=data)
    def pair(self,consent=True):
        with patch("visual_review.compare",return_value=("test-model",["likely"])) as compare:
            lost=self.req("POST","/reports",data=sample(consent=consent))
            found=self.req("POST","/reports","finder",sample("Found","2026-12-10T10:15"))
        self.assertEqual(lost.status_code,201);self.assertEqual(found.status_code,201)
        self.assertEqual(compare.call_count,int(consent))
        return lost.json()["id"],found.json()["id"]
    def test_auth(self):
        self.assertEqual(self.client.get("/").status_code,200)
        self.assertEqual(self.client.get("/reports").status_code,401)
        self.assertEqual(self.req("GET","/reports","invalid").status_code,401)
        self.assertEqual(self.req("GET","/desk","finder").status_code,403)
    def test_match_and_privacy(self):
        l,f=self.pair()
        pairs=self.req("GET","/matches").json()
        self.assertEqual(pairs[0]["visual"],"likely")
        self.assertEqual(self.req("GET","/matches","stranger").json(),[])
        self.assertEqual(self.req("GET","/reports","finder").json()[0]["id"],f)
        self.assertEqual(self.req("GET","/photo/"+l,"finder").status_code,403)
        self.assertEqual(self.req("GET","/photo/"+l,"admin").status_code,200)
        self.assertEqual(self.req("POST","/claim","stranger",dict(lost=l,found=f,detail="Hidden mark")).status_code,403)
    def test_consent(self):
        l,f=self.pair(False)
        self.assertIsNone(self.req("GET","/matches").json()[0]["visual"])
        self.assertEqual(self.req("POST","/visual-review",data={"id":l}).status_code,400)
    def test_claim_recovery(self):
        l,f=self.pair()
        claim=dict(lost=l,found=f,detail="Hidden engraved initials")
        result=self.req("POST","/claim",data=claim)
        self.assertEqual(result.status_code,201)
        c=result.json();cid=c["id"]
        self.assertEqual(self.req("POST","/claim",data=claim).status_code,400)
        self.assertNotIn("detail",self.req("GET","/claims").json()[0])
        self.assertEqual(self.req("POST","/decision","finder",dict(id=cid,action="Approve",verified=True)).status_code,403)
        self.assertEqual(self.req("POST","/decision","admin",dict(id=cid,action="Approve")).status_code,400)
        self.assertEqual(self.req("POST","/decision","admin",dict(id=cid,action="Approve",verified=True)).json()["state"],"Approved")
        self.assertEqual(self.req("GET","/matches").json(),[])
        self.assertEqual(self.req("POST","/decision","admin",dict(id=cid,action="Handover",code="wrong",verified=True)).status_code,400)
        self.assertEqual(self.req("POST","/decision","admin",dict(id=cid,action="Handover",code=c["code"],verified=True)).json()["state"],"Recovered")
        self.assertEqual(self.req("GET","/reports").json()[0]["state"],"Recovered")
        self.assertEqual(self.req("GET","/reports","finder").json()[0]["state"],"Recovered")
    def test_competing_claims(self):
        l,f=self.pair()
        with patch("visual_review.compare",return_value=("test",["likely"])):
            second=self.req("POST","/reports",uid="stranger",data=sample()).json()["id"]
        a=self.req("POST","/claim",data={"lost":l,"found":f,"detail":"mark"}).json()["id"]
        b=self.req("POST","/claim","stranger",{"lost":second,"found":f,"detail":"mark"}).json()["id"]
        self.assertEqual(self.req("POST","/decision","admin",{"id":a,"action":"Approve","verified":True}).status_code,200)
        self.assertEqual(self.req("POST","/decision","admin",{"id":b,"action":"Approve","verified":True}).status_code,400)
    def test_validation(self):
        self.assertEqual(self.req("POST","/reports",data={**sample(),"photo":"invalid"}).status_code,400)
        self.assertEqual(self.req("POST","/reports",data={**sample(),"when":"10:00"}).status_code,400)
        self.assertEqual(self.req("POST","/reports",data={**sample(),"description":" "}).status_code,400)
    def test_ai_retry(self):
        with patch("visual_review.compare",side_effect=ValueError("unavailable")):
            l=self.req("POST","/reports",data=sample()).json()["id"]
            self.req("POST","/reports","finder",sample("Found","2026-12-10T10:15"))
        with patch("visual_review.compare",return_value=("test",["uncertain"])):
            self.assertEqual(self.req("POST","/visual-review",data={"id":l}).status_code,200)
        self.assertEqual(self.req("GET","/matches").json()[0]["visual"],"uncertain")
    def test_timestamp_and_matching(self):
        a,_=report_data(sample());b,_=report_data(sample("Found","2026-12-10T10:15"))
        a["id"]="a";b["id"]="b"
        self.assertIn("Found 15 minutes after loss",evaluate(a,b)["reasons"])
        b["description"]="unrelated pencil";b["place"]="Hostel"
        self.assertIsNone(evaluate(a,b))

if __name__=="__main__":unittest.main()
