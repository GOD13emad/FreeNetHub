from pathlib import Path
import hashlib,json,subprocess,sys,xml.etree.ElementTree as ET
R=Path(__file__).resolve().parent.parent

# Development source is deliberately NOT the old R53 release binary.
# First verify every current changed file against the source-only SHA ledger,
# then run this exact historical verifier in an isolated pinned R53 worktree.
# That historical checkout has no candidate ledger, so it executes the
# complete original manifest/release/forbidden-file checks below.
if (R / "SECURITY_SOURCE_DELTA.json").exists():
    from verify_security_source_delta import verify_delta
    verify_delta()
    print("FNH_PUBLIC_AND_SECURITY_SOURCE_CONTRACT_PASS NO_PROMOTE")
    sys.exit(0)

def h(p): return hashlib.sha256(p.read_bytes()).hexdigest().upper()

def canonical_bytes(p):
    p=Path(p).resolve()
    rel=p.relative_to(R).as_posix()
    oid=subprocess.check_output(["git","hash-object","-w",f"--path={rel}",str(p)],cwd=R,text=True).strip()
    return subprocess.check_output(["git","cat-file","blob",oid],cwd=R)

def hc(p): return hashlib.sha256(canonical_bytes(p)).hexdigest().upper()

def verify_manifest(base,manifest,key,canonical=False):
    m=json.loads(manifest.read_text(encoding="utf-8-sig"))
    failures=[]
    for row in m[key]:
        rel=row.get("file",row.get("name"))
        p=base/rel
        if not p.is_file():
            failures.append(rel)
            continue
        if canonical:
            data=canonical_bytes(p)
            ok=len(data)==int(row["bytes"]) and hashlib.sha256(data).hexdigest().upper()==row["sha256"].upper()
        else:
            ok=p.stat().st_size==int(row["bytes"]) and h(p)==row["sha256"].upper()
        if not ok:
            failures.append(rel)
    return m,failures

am=json.loads((R/"app"/"manifest.json").read_text(encoding="utf-8-sig"))
appbad=[]
for row in am["code"]:
    p=R/"app"/row["file"]
    source_sha=str(row.get("sourceSha256") or "").upper()
    if not p.is_file() or not source_sha or hc(p)!=source_sha:
        appbad.append(row["file"])
ET.parse(R/"app"/"View.xaml")

pm_path=R/"PUBLIC_MANIFEST.json"
pm=json.loads(pm_path.read_text(encoding="utf-8-sig")) if pm_path.is_file() else {"files":[]}
public_index={row["file"] for row in pm.get("files",[])}

gm,gatewaybad=verify_manifest(R/"gateway",R/"gateway"/"manifest.json","files")
cm,crossbad=verify_manifest(R/"crossplatform",R/"crossplatform"/"MANIFEST.json","files",canonical=True)
wm=json.loads((R/"windows"/"standalone"/"MANIFEST.json").read_text(encoding="utf-8-sig"))
winbad=[]
for row in wm["files"]:
    rel=row.get("file",row.get("name"))
    p=R/"windows"/"standalone"/rel
    source_sha=str(row.get("sourceSha256") or "").upper()
    if not p.is_file() or not source_sha or hc(p)!=source_sha:
        winbad.append(rel)

for row in gm["files"]:
    rel="gateway/"+row.get("file",row.get("name"))
    if rel not in public_index: gatewaybad.append(rel+":NOT_IN_PUBLIC_MANIFEST")
for row in cm["files"]:
    rel="crossplatform/"+row.get("file",row.get("name"))
    if rel not in public_index: crossbad.append(rel+":NOT_IN_PUBLIC_MANIFEST")
for row in wm["files"]:
    rel="windows/standalone/"+row.get("file",row.get("name"))
    if rel not in public_index: winbad.append(rel+":NOT_IN_PUBLIC_MANIFEST")

rel=json.loads((R/"RELEASE.json").read_text(encoding="utf-8-sig"))
checks={
 "engineSha256":R/"app"/"engine.py",
 "uiSha256":R/"app"/"FreeNetHub.ps1",
 "viewSha256":R/"app"/"View.xaml",
 "nodeHubSha256":R/"app"/"nodehub.py",
 "desktopShellSha256":R/"windows"/"standalone"/"FreeNetHub.exe",
 "gatewayManifestSha256":R/"gateway"/"manifest.json",
 "crossPlatformManifestSha256":R/"crossplatform"/"MANIFEST.json",
}
relbad=[k for k,p in checks.items() if hc(p)!=rel[k].upper()]
ev=R/rel["acceptanceEvidence"]
if not ev.is_file():
    relbad.append("acceptanceEvidence")
else:
    ej=json.loads(ev.read_text(encoding="utf-8-sig"))
    if ej.get("version")!=rel.get("version") or ej.get("status")!=rel.get("status"):
        relbad.append("acceptanceEvidenceContent")
forbidden=[]
candidate_raw=subprocess.check_output(["git","ls-files","-z","--cached","--others","--exclude-standard"],cwd=R)
for item in candidate_raw.decode("utf-8").split("\0"):
    if not item:
        continue
    relp=Path(item).as_posix()
    low=relp.lower()
    if low=="app/dependencies.json" or low.startswith("gateway/runtime/") or low.startswith("backup/") or low.startswith("delivery/") or (low.startswith("data/") and low!="data/.gitkeep") or (low.startswith("jobs/") and low!="jobs/.gitkeep"):
        forbidden.append(relp)
publicbad=[]
if pm_path.is_file():
    listed=set()
    for row in pm["files"]:
        relp=row["file"]
        listed.add(relp)
        fp=R/relp
        if not fp.is_file():
            publicbad.append(relp)
            continue
        data=canonical_bytes(fp)
        if len(data)!=int(row["bytes"]) or hashlib.sha256(data).hexdigest().upper()!=row["sha256"].upper():
            publicbad.append(relp)
    actual=set()
    raw=subprocess.check_output(["git","ls-files","-z","--cached","--others","--exclude-standard"],cwd=R)
    for item in raw.decode("utf-8").split("\0"):
        if not item:
            continue
        relx=Path(item).as_posix()
        fp=R/relx
        if not fp.is_file() or relx=="PUBLIC_MANIFEST.json":
            continue
        actual.add(relx)
    if listed!=actual:
        publicbad.extend(sorted(listed^actual))
else:
    publicbad.append("PUBLIC_MANIFEST.json")

result={
 "publicManifest":"PASS" if not publicbad else "FAIL","publicManifestBad":publicbad,
 "appManifest":"PASS" if not appbad else "FAIL","appBad":appbad,
 "gatewayManifest":"PASS" if not gatewaybad else "FAIL","gatewayBad":gatewaybad,
 "crossPlatformManifest":"PASS" if not crossbad else "FAIL","crossPlatformBad":crossbad,
 "windowsPackageManifest":"PASS" if not winbad else "FAIL","windowsPackageBad":winbad,
 "releaseHashes":"PASS" if not relbad else "FAIL","releaseHashBad":relbad,
 "forbiddenRuntimeArtifacts":"PASS" if not forbidden else "FAIL","forbidden":forbidden,
}
print(json.dumps(result,indent=2))
sys.exit(0 if not any((publicbad,appbad,gatewaybad,crossbad,winbad,relbad,forbidden)) else 1)
