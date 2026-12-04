#!/usr/bin/env python3
"""Vultr helper for OnionSoC batch runs. Never prints secrets.
  vt.py osinfo                         object storage status
  vt.py mkbucket                       create bucket
  vt.py upload <key> <file>
  vt.py launch <name> <design> <period> <plan>   create a server running one LibreLane job
                                       (TMPL=job_sta.sh.tmpl: pre-layout STA of several variants)
  vt.py status                         list instances + job rc/tail summaries
  vt.py get <key> <file>
  vt.py tail <name>
  vt.py kill <name|all>
"""
import os, sys, json, base64, urllib.request, boto3
from botocore.config import Config
S = os.path.dirname(os.path.abspath(__file__))
KEY = os.environ["VULTR_API_KEY"]
OSID = "d8c10979-7c25-4307-8221-9614b78204e0"
BUCKET = "onion-v2-batch"
def api(method, path, body=None):
    req = urllib.request.Request("https://api.vultr.com/v2" + path, method=method,
        headers={"Authorization": "Bearer " + KEY, "Content-Type": "application/json"},
        data=json.dumps(body).encode() if body is not None else None)
    try:
        r0 = urllib.request.urlopen(req)
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Vultr API {e.code}: {e.read().decode()[:300]}")
    with r0 as r:
        t = r.read()
        return json.loads(t) if t else {}
def s3():
    o = api("GET", f"/object-storage/{OSID}")["object_storage"]
    return boto3.client("s3", endpoint_url="https://" + o["s3_hostname"], aws_access_key_id=o["s3_access_key"],
                        aws_secret_access_key=o["s3_secret_key"], config=Config(signature_version="s3v4"), region_name="us-east-1")
def url(c, op, key, exp=6 * 3600 * 4):
    return c.generate_presigned_url(op, Params={"Bucket": BUCKET, "Key": key}, ExpiresIn=exp)
cmd = sys.argv[1]
if cmd == "osinfo":
    o = api("GET", f"/object-storage/{OSID}")["object_storage"]; print(o["status"], o["s3_hostname"])
elif cmd == "mkbucket":
    s3().create_bucket(Bucket=BUCKET); print("bucket ok")
elif cmd == "upload":
    s3().upload_file(sys.argv[3], BUCKET, sys.argv[2]); print("uploaded", sys.argv[2])
elif cmd == "get":
    s3().download_file(BUCKET, sys.argv[2], sys.argv[3]); print("got", sys.argv[2])
elif cmd == "launch":
    name, design, period, plan = sys.argv[2:6]
    c = s3()
    t = open(os.path.join(S, os.environ.get("TMPL", "job_ol.sh.tmpl"))).read()
    rep = {"__IN_URL__": url(c, "get_object", f"in/{design}.tgz"),
           "__PUT_FINAL__": url(c, "put_object", f"out/{name}/final.tgz"),
           "__PUT_LOGS__": url(c, "put_object", f"out/{name}/runlogs.tgz"),
           "__PUT_TAIL__": url(c, "put_object", f"out/{name}/tail.txt"),
           "__PUT_RC__": url(c, "put_object", f"out/{name}/rc"),
           "__PERIOD__": period, "__DESIGN__": design,
           "__PDK__": os.environ.get("PDK", "sky130A"), "__SCL__": os.environ.get("SCL", "sky130_fd_sc_hd")}
    for k, v in rep.items(): t = t.replace(k, v)
    r = api("POST", "/instances", {"region": "ewr", "plan": plan, "os_id": 2284, "label": "onion-" + name,
        "hostname": "onion-" + name, "user_data": base64.b64encode(t.encode()).decode(), "backups": "disabled",
        "tags": ["onion-v2"]})
    print("launched", name, r["instance"]["id"])
elif cmd == "status":
    c = s3()
    for i in api("GET", "/instances?per_page=100")["instances"]:
        if not i["label"].startswith("onion-"): continue
        n = i["label"][6:]
        try: rc = c.get_object(Bucket=BUCKET, Key=f"out/{n}/rc")["Body"].read().decode().strip()
        except Exception: rc = "-"
        try: tl = c.get_object(Bucket=BUCKET, Key=f"out/{n}/tail.txt")["Body"].read().decode().strip().splitlines()[-1][:150]
        except Exception: tl = ""
        print(f"{n:14s} {i['status']:8s} {i['power_status']:8s} rc={rc} | {tl}")
elif cmd == "tail":
    print(s3().get_object(Bucket=BUCKET, Key=f"out/{sys.argv[2]}/tail.txt")["Body"].read().decode())
elif cmd == "kill":
    for i in api("GET", "/instances?per_page=100")["instances"]:
        if i["label"].startswith("onion-") and (sys.argv[2] == "all" or i["label"] == "onion-" + sys.argv[2]):
            api("DELETE", f"/instances/{i['id']}"); print("deleted", i["label"])
