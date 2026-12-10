"""Firestore repositories. All private writes and claims use server-side access."""
import base64
import json
import os
import secrets
from datetime import datetime, timezone
from functools import lru_cache
from threading import Lock
from matching import evaluate
from workflow import report_data, identifier, clean_text, digest, decision
import visual_review

PROJECT = "my-project-new-ai-project"
_INIT_LOCK = Lock()

@lru_cache(maxsize=1)
def firebase():
    import firebase_admin
    from firebase_admin import credentials
    raw = os.environ.get("FIREBASE_SERVICE_ACCOUNT")
    cred = credentials.Certificate(json.loads(raw)) if raw else None
    if cred and cred.project_id != PROJECT:
        raise RuntimeError("Firebase project mismatch.")
    with _INIT_LOCK:
        try:
            return firebase_admin.get_app()
        except ValueError:
            return firebase_admin.initialize_app(cred, {"projectId":PROJECT})

def identity(token):
    from firebase_admin import auth
    return auth.verify_id_token(token, app=firebase(), check_revoked=True)["uid"]

@lru_cache(maxsize=1)
def cloud():
    from firebase_admin import firestore
    return Store(firestore.client(app=firebase()), firestore)

def public_report(r):
    return {k:r[k] for k in ("id","kind","description","place","moment","state")}

class Store:
    def __init__(self, db, fs):
        self.db, self.fs = db, fs
    def ref(self, name, key):
        return self.db.collection(name).document(key)
    def get(self, ref, tx=None):
        doc = ref.get(transaction=tx) if tx else ref.get()
        if not doc.exists:
            raise ValueError("Record not found.")
        return doc.to_dict()
    def query(self, name, field, value, limit=100):
        return [d.to_dict() for d in self.db.collection(name).where(field,"==",value).limit(limit).stream()]
    def transaction(self, fn):
        return self.fs.transactional(fn)(self.db.transaction())
    def reports(self, uid):
        return sorted([public_report(r) for r in self.query("reports","uid",uid)],key=lambda r:r["moment"],reverse=True)
    def create(self, uid, data):
        row, photo = report_data(data)
        rid = secrets.token_hex(8)
        row.update(id=rid, uid=uid, created=datetime.now(timezone.utc))
        day= datetime.now(timezone.utc).strftime("%Y%m%d")
        coordinator=self.ref("system","report_sequence")
        quota=self.ref("quotas",digest(uid)+day)
        def write(tx):
            # A shared revision ensures concurrent opposite reports cannot miss each other.
            seq=coordinator.get(transaction=tx)
            count=quota.get(transaction=tx)
            used=count.to_dict().get("count",0) if count.exists else 0
            if used>=15:
                raise ValueError("Daily report limit reached (15).")
            recent=self.db.collection("reports").order_by("created",direction="DESCENDING").limit(100)
            others=[d.to_dict() for d in recent.stream(transaction=tx)]
            pairs=[]
            for other in others:
                if other["kind"]==row["kind"] or other["state"]!="Open":
                    continue
                lost,found=(row,other) if row["kind"]=="Lost" else (other,row)
                pair=evaluate(lost,found)
                if pair:
                    pair.update(id=lost["id"]+"_"+found["id"], lost_uid=lost["uid"],
                                found_uid=found["uid"], place=found["place"],
                                ai_allowed=lost["consent"] and found["consent"])
                    pairs.append(pair)
            pairs=sorted(pairs,key=lambda p:p["rank"],reverse=True)[:12]
            tx.set(coordinator,{"revision":(seq.to_dict().get("revision",0) if seq.exists else 0)+1})
            tx.set(quota,{"count":used+1})
            tx.create(self.ref("reports",rid),row)
            tx.create(self.ref("photos",rid),{"jpeg":photo})
            for p in pairs:
                tx.set(self.ref("matches",p["id"]),p)
            return pairs
        pairs=self.transaction(write)
        ai_status=self.review(rid, pairs)
        return {"id":rid,"matches":len(pairs),"ai":ai_status}
    def review(self, reference, pairs):
        eligible=[p for p in pairs if p["ai_allowed"]][:4]
        if not eligible:
            return "No consenting candidate pairs."
        if not os.environ.get("GEMINI_API_KEY"):
            return "Local matches saved; Gemini is not configured."
        try:
            ids=[reference]+[p["found"] if p["lost"]==reference else p["lost"] for p in eligible]
            images=[base64.b64encode(self.get(self.ref("photos",i))["jpeg"]).decode() for i in ids]
            model,labels=visual_review.compare(images)
            batch=self.db.batch()
            for p,label in zip(eligible,labels):
                batch.update(self.ref("matches",p["id"]),{"visual":label,"model":model})
            batch.commit()
            return f"Gemini reviewed {len(labels)} candidate(s)."
        except ValueError:
            return "Local matches saved; Gemini review unavailable."
        except Exception:
            # Report creation is already committed; don't invite duplicate submissions.
            return "Local matches saved; visual review could not be stored."
    def retry_review(self, uid, rid):
        rid=identifier(rid)
        row=self.get(self.ref("reports",rid))
        if row["uid"]!=uid:
            raise PermissionError("Only the report owner can request a visual review.")
        if row["state"]!="Open":
            raise ValueError("Report is not open.")
        field="lost" if row["kind"]=="Lost" else "found"
        pairs=self.query("matches",field,rid,12)
        eligible=[]
        for p in pairs:
            if not p["ai_allowed"] or p.get("visual"):
                continue
            other=p["found"] if field=="lost" else p["lost"]
            if self.get(self.ref("reports",other))["state"]=="Open":
                eligible.append(p)
        if not eligible:
            raise ValueError("No unreviewed, consenting candidate pairs.")
        quota=self.ref("quotas","review_"+rid+datetime.now(timezone.utc).strftime("%Y%m%d"))
        def reserve(tx):
            old=quota.get(transaction=tx)
            count=old.to_dict().get("count",0) if old.exists else 0
            if count>=3:
                raise ValueError("Daily review retry limit reached.")
            tx.set(quota,{"count":count+1})
        self.transaction(reserve)
        return {"ai":self.review(rid,eligible)}
    def matches(self, uid):
        pairs={p["id"]:p for p in self.query("matches","lost_uid",uid)+self.query("matches","found_uid",uid)}
        result=[]
        cache={}
        for p in pairs.values():
            for key in ("lost","found"):
                rid=p[key]
                if rid not in cache:
                    cache[rid]=self.get(self.ref("reports",rid))
            if any(cache[p[k]]["state"]!="Open" for k in ("lost","found")):
                continue
            result.append({**{k:p[k] for k in ("lost","found","item","found_item","place","reasons","rank")},
                           "visual":p.get("visual"),"model":p.get("model"),
                           "can_claim":p["lost_uid"]==uid, "ai_allowed":p["ai_allowed"]})
        return sorted(result,key=lambda p:p["rank"],reverse=True)[:30]
    def claims(self, uid):
        rows=self.query("claims","uid",uid)
        result=[]
        for r in rows:
            item={k:r[k] for k in ("id","lost","found","state")}
            if r["state"]=="Pending":
                for key in ("lost","found"):
                    report=self.get(self.ref("reports",r[key]))
                    if report["state"]!="Open":
                        item["state"]="Unavailable"
                        break
            result.append(item)
        return result
    def claim(self, uid, data):
        lost,found=identifier(data.get("lost")),identifier(data.get("found"))
        detail=clean_text(data.get("detail"),300,4)
        cid=secrets.token_hex(8)
        code=secrets.token_hex(8)
        lock=self.ref("claim_pairs",lost+"_"+found)
        def write(tx):
            a=self.get(self.ref("reports",lost),tx)
            b=self.get(self.ref("reports",found),tx)
            pair=self.get(self.ref("matches",lost+"_"+found),tx)
            existing=lock.get(transaction=tx)
            if a["uid"]!=uid or pair["lost_uid"]!=uid:
                raise PermissionError("Only the lost report owner can claim this item.")
            if a["kind"]!="Lost" or b["kind"]!="Found" or any(r["state"]!="Open" for r in (a,b)):
                raise ValueError("Pair no longer available.")
            if existing.exists:
                old=self.get(self.ref("claims",existing.to_dict()["claim"]),tx)
                if old["state"]!="Rejected":
                    raise ValueError("A claim for this pair already exists.")
            tx.create(self.ref("claims",cid),{"id":cid,"lost":lost,"found":found,
                      "uid":uid,"detail":detail,"receipt":digest(code),"state":"Pending"})
            tx.set(lock,{"claim":cid})
        self.transaction(write)
        return {"code":code,"id":cid}
    def desk(self):
        rows=self.query("claims","state","Pending",50)+self.query("claims","state","Approved",50)
        output=[]
        for r in rows:
            a=self.get(self.ref("reports",r["lost"]))
            b=self.get(self.ref("reports",r["found"]))
            output.append({**{k:r[k] for k in ("id","lost","found","detail","state")},
                           "lost_item":a["description"],"found_item":b["description"],"place":b["place"]})
        return output
    def decide(self, data):
        ref=self.ref("claims",identifier(data.get("id")))
        def write(tx):
            c=self.get(ref,tx)
            lr,fr=self.ref("reports",c["lost"]),self.ref("reports",c["found"])
            lost,found=self.get(lr,tx),self.get(fr,tx)
            state=decision(c,lost,found,data)
            tx.update(ref,{"state":state})
            if state in ("Approved","Recovered"):
                update={"state":"Reserved" if state=="Approved" else "Recovered","reservation":c["id"]}
                tx.update(lr,update)
                tx.update(fr,update)
            return {"state":state}
        return self.transaction(write)
    def photo(self, uid, rid, admin):
        rid=identifier(rid)
        row=self.get(self.ref("reports",rid))
        if row["uid"]!=uid and not admin:
            raise PermissionError("Photo is private.")
        return self.get(self.ref("photos",rid))["jpeg"]
