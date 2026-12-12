import json, urllib.request
UA={"User-Agent":"Mozilla/5.0"}
def get(u):
    try:
        r=urllib.request.urlopen(urllib.request.Request(u,headers=UA),timeout=30).read(); print("OK",u,len(r)); return json.loads(r)
    except Exception as e:
        print("KO",u,e); return {}
def show(evs,tag):
    for e in evs:
        n=e.get("name") or e.get("shortName"); 
        if "France" not in json.dumps(e.get("competitions",[{}])[0].get("competitors",""))+str(n): continue
        c=e["competitions"][0]; st=c.get("status",e.get("status",{})).get("type",{}).get("description")
        sc=[(x["team"]["displayName"],x.get("score")) for x in c["competitors"]]
        bc=[b.get("names") for b in c.get("broadcasts",[])]
        print(tag,e["date"],n,st,sc,bc,c.get("venue",{}).get("fullName"))
for lg,ds in [("180659",""),("180659","?dates=2027"),("180659","?dates=20270201-20270321"),("289234",""),("289234","?dates=20261101-20261130"),("289234","?dates=2026"),("289234","?dates=2027")]:
    j=get("https://site.api.espn.com/apis/site/v2/sports/rugby/%s/scoreboard%s"%(lg,ds)); print("N",len(j.get("events",[]))); show(j.get("events",[]),"SB"+lg+ds)
