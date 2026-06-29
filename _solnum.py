import os, json, requests
from dotenv import load_dotenv
from datetime import datetime, timedelta
load_dotenv()
key=os.getenv("SAM_API_KEY","").strip()
url="https://api.sam.gov/prod/opportunities/v2/search"
today=datetime.now(); frm=today-timedelta(days=30)
# search by solicitation number across last 30 days, any type/status
p={"api_key":key,"postedFrom":frm.strftime("%m/%d/%Y"),"postedTo":today.strftime("%m/%d/%Y"),
   "limit":50,"offset":0,"solnum":"W9123826QA017"}
r=requests.get(url,params=p,timeout=30); r.raise_for_status()
data=r.json().get("opportunitiesData",[])
print(f"Notices matching solnum W9123826QA017: {len(data)}\n")
for o in data:
    print(f"- type={o.get('type')} | posted={o.get('postedDate')} | active={o.get('active')}")
    print(f"  title={o.get('title')}")
    print(f"  noticeId={o.get('noticeId')}  due={o.get('responseDeadLine')}")
    rl=o.get('resourceLinks') or []
    print(f"  resourceLinks={len(rl)}  uiLink={o.get('uiLink')}")
    print()
