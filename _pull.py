import os, json, requests
from dotenv import load_dotenv
from datetime import datetime, timedelta
load_dotenv()
key=os.getenv("SAM_API_KEY","").strip()
NID="4e923b7f80fc4652a57083b68b25704a"
url="https://api.sam.gov/prod/opportunities/v2/search"
today=datetime.now(); frm=today-timedelta(days=14)
p={"api_key":key,"postedFrom":frm.strftime("%m/%d/%Y"),"postedTo":today.strftime("%m/%d/%Y"),
   "limit":1000,"offset":0,"active":"Yes","ncode":"561720"}
r=requests.get(url,params=p,timeout=30); r.raise_for_status()
rec=next((o for o in r.json().get("opportunitiesData",[]) if o.get("noticeId")==NID),None)
if not rec:
    print("NOT FOUND in current window"); raise SystemExit
os.makedirs("data/success_lake",exist_ok=True)
json.dump(rec,open("data/success_lake/record.json","w",encoding="utf-8"),indent=2)
print("=== CORE FIELDS ===")
for k in ["title","solicitationNumber","type","baseType","postedDate","responseDeadLine",
          "naicsCode","classificationCode","typeOfSetAsideDescription","typeOfSetAside",
          "archiveDate","fullParentPathName","officeAddress","uiLink"]:
    print(f"  {k}: {rec.get(k)}")
pop=rec.get("placeOfPerformance") or {}
print("  placeOfPerformance:", json.dumps(pop))
poc=rec.get("pointOfContact") or []
print("  contacts:", [{ 'type':c.get('type'),'name':c.get('fullName'),'email':c.get('email'),'phone':c.get('phone')} for c in poc])
print("\n=== DESCRIPTION LINK ===\n ", rec.get("description"))
rl=rec.get("resourceLinks") or []
print(f"\n=== RESOURCE LINKS ({len(rl)}) ===")
for i,l in enumerate(rl): print(f"  [{i}] {l}")
ai=rec.get("additionalInfoLink"); print("\nadditionalInfoLink:", ai)
