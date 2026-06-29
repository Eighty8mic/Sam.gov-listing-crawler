import os, requests, re, html
from dotenv import load_dotenv
load_dotenv()
key=os.getenv("SAM_API_KEY","").strip()
NID="4e923b7f80fc4652a57083b68b25704a"
u=f"https://api.sam.gov/prod/opportunities/v1/noticedesc?noticeid={NID}"
r=requests.get(u,params={"api_key":key},timeout=30)
try: d=r.json().get("description","")
except: d=r.text
d=re.sub("<[^>]+>"," ",d); d=html.unescape(d); d=re.sub(r"[ \t]+"," ",d); d=re.sub(r"\n\s*\n+","\n\n",d)
open("data/success_lake/description.txt","w",encoding="utf-8").write(d.strip())
print(d.strip()[:3000])
