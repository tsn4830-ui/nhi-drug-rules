#!/usr/bin/env python3
"""健保藥品給付規定：每日檢查 → 有變動就重建 → git push → wrangler deploy → 通知。

用法：python3 -I tools/update.py [--force] [--no-deploy]
- 健保署在「同一個版本號」底下也會靜默改內容（2026-11-26、11-27 實測），
  所以以 PDF 的 sha256 判斷有無變動，不只看版本號。
- 版本頁 np-2508-1 有 Cloudflare managed challenge（本機 curl 也 403），但 PDF 直連可下載。
  版本頁拿得到時用它找新 PDF 連結；拿不到就沿用 version.json 的 pdf_url。
  不會嘗試繞過 challenge。
"""
import datetime, hashlib, json, os, re, subprocess, sys, urllib.request
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUB = os.path.join(ROOT, "public")
WORK = os.path.join(ROOT, "work")
VJ = os.path.join(PUB, "version.json")
DJ = os.path.join(PUB, "data.json")
PAGE = "https://www.nhi.gov.tw/ch/np-2508-1.html"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
ENV = os.path.expanduser("~/.config/nhi-drug-rules.env")  # 可放 NTFY_URL=https://.../topic
DROP = os.path.expanduser("~/Library/CloudStorage/Dropbox/Mac/Downloads")  # claude.ai 舊排程存新版 PDF 的地方
SECS = set(["0", "A"] + [str(i) for i in range(1, 16)])

def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

def log(*a):
    print(f"[{now()}]", *a, flush=True)

def sh(*cmd, check=True):
    log("$", " ".join(cmd))
    return subprocess.run(cmd, cwd=ROOT, check=check, capture_output=True, text=True)

def notify(title, msg):
    url = None
    if os.path.exists(ENV):
        for line in open(ENV):
            if line.startswith("NTFY_URL="):
                url = line.split("=", 1)[1].strip()
    if url:
        try:
            req = urllib.request.Request(url, data=f"{title}\n{msg}".encode(), headers={"Title": "nhi-drug-rules", "Tags": "pill"})
            urllib.request.urlopen(req, timeout=20)
        except Exception as e:
            log("ntfy 失敗", e)
    subprocess.run(["osascript", "-e", f'display notification {json.dumps(msg, ensure_ascii=False)} with title {json.dumps(title, ensure_ascii=False)}'], check=False)

def get(url, timeout=120):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.headers.get("Content-Type", ""), r.read()

def page_lookup():
    """回傳 (版本字串, PDF 連結) 或 (None, None)。"""
    try:
        st, ct, body = get(PAGE, 30)
        html = body.decode("utf-8", "ignore")
        t = re.search(r"<title>([^<]*)</title>", html)
        ver = re.search(r"(\d{2,3}\.\d{1,2}\.\d{1,2})更新", t.group(1) if t else "")
        main = html.split("<main", 1)[-1]
        pdf = re.search(r'href="([^"]*dl-[^"]*\.pdf)"', main)
        if ver and pdf:
            href = pdf.group(1)
            if href.startswith("/"):
                href = "https://www.nhi.gov.tw" + href
            return ver.group(1), href
    except Exception as e:
        log("版本頁讀不到（預期中，Cloudflare challenge）：", e)
    return None, None

def vkey(ver):
    return tuple(int(x) for x in ver.split("."))

def dropbox_newer(site_ver):
    """claude.ai 排程（能用 Chrome 讀版本頁）偵測到新版時會存 nhi_drug_rules_<版本>.pdf；
    取版本號大於本站的最新一份。回傳 (版本, 路徑) 或 (None, None)。"""
    best = (None, None)
    try:
        for f in os.listdir(DROP):
            m = re.fullmatch(r"nhi_drug_rules_(\d{2,3}\.\d{1,2}\.\d{1,2})\.pdf", f)
            if m and vkey(m.group(1)) > vkey(site_ver) and (best[0] is None or vkey(m.group(1)) > vkey(best[0])):
                best = (m.group(1), os.path.join(DROP, f))
    except Exception as e:
        log("讀不到 Dropbox 下載夾：", e)
    return best

def validate(data, prev_n):
    n = len(data)
    secs = Counter(e["s"] for e in data)
    errs = []
    if n <= 600: errs.append(f"條目數 {n} ≤ 600")
    miss = SECS - set(secs)
    if miss: errs.append(f"缺章節 {sorted(miss)}")
    if not any(e["c"].startswith("5.1.3") for e in data): errs.append("找不到 5.1.3")
    if prev_n and n < prev_n * 0.9: errs.append(f"條目數由 {prev_n} 掉到 {n}（>10%）")
    return errs

def main():
    force = "--force" in sys.argv
    deploy = "--no-deploy" not in sys.argv
    os.makedirs(WORK, exist_ok=True)
    v = json.load(open(VJ))
    v["checked_at"] = now()
    page_ver, page_pdf = page_lookup()
    pdf_url = page_pdf or v["pdf_url"]
    v["page_reachable"] = bool(page_pdf)
    if page_ver:
        v["latest_seen"] = page_ver

    drop_ver, drop_path = dropbox_newer(v["site_version"])
    try:
        if drop_path:
            log("採用舊排程下載的新版", drop_path)
            pdf = open(drop_path, "rb").read()
            v["latest_seen"] = drop_ver
            if not pdf.startswith(b"%PDF"):
                raise RuntimeError(f"{drop_path} 不是 PDF")
        else:
          st, ct, pdf = get(pdf_url)
          if "pdf" not in ct or not pdf.startswith(b"%PDF"):
              raise RuntimeError(f"不是 PDF（{ct}）")
    except Exception as e:
        v["status"] = "error"; v["note"] = f"PDF 下載失敗：{e}"
        json.dump(v, open(VJ, "w"), ensure_ascii=False)
        publish(v, deploy, "check")
        notify("健保給付規定：檢查失敗", v["note"])
        return 1

    sha = hashlib.sha256(pdf).hexdigest()
    if sha == v.get("pdf_sha256") and not force:
        log("PDF 無變動", sha[:12])
        v["status"] = "ok" if v["latest_seen"] == v["site_version"] else "new"
        json.dump(v, open(VJ, "w"), ensure_ascii=False)
        publish(v, deploy, "check")
        return 0

    pdf_path = os.path.join(WORK, "new.pdf")
    open(pdf_path, "wb").write(pdf)
    src = os.path.join(WORK, "src.txt")
    sh("pdftotext", "-layout", pdf_path, src)
    text = open(src, encoding="utf-8").read()
    m = re.search(r"(\d{2,3}\.\d{1,2}\.\d{1,2})更新", text)
    ver = m.group(1) if m else (page_ver or v["site_version"])
    if vkey(ver) < vkey(v["site_version"]):
        # 已用 Dropbox 的新版重建過，但 pdf_url 還指向舊版 → 不可倒退
        v["status"] = "error"
        v["note"] = f"pdf_url 仍是舊版 {ver}（本站 {v['site_version']}），請把新 PDF 連結填進 version.json"
        json.dump(v, open(VJ, "w"), ensure_ascii=False)
        publish(v, deploy, "check")
        notify("健保給付規定：PDF 連結需更新", v["note"])
        return 1
    pages = int(re.search(r"Pages:\s+(\d+)", sh("pdfinfo", pdf_path).stdout).group(1))
    out = os.path.join(WORK, "data.json")
    sh(sys.executable, "-I", os.path.join(ROOT, "tools", "parse.py"), src, out, os.path.join(WORK, "secs.json"))
    data = json.load(open(out))
    prev = json.load(open(DJ))
    errs = validate(data, len(prev))
    if errs:
        v["status"] = "error"; v["note"] = f"{ver} 版解析驗證失敗：" + "；".join(errs)
        json.dump(v, open(VJ, "w"), ensure_ascii=False)
        publish(v, deploy, "check")
        notify("健保給付規定：重建失敗", v["note"])
        return 1

    changed = sum(1 for a, b in zip(data, prev) if a != b) + abs(len(data) - len(prev))
    os.replace(out, DJ)
    stamp = datetime.date.today().isoformat()
    os.makedirs(os.path.join(WORK, "pdfs"), exist_ok=True)
    os.replace(pdf_path, os.path.join(WORK, "pdfs", f"nhi_drug_rules_{ver}_{stamp}.pdf"))
    same_ver = ver == v["site_version"]
    v.update(site_version=ver, latest_seen=page_ver or ver, status="ok", pdf_url=pdf_url,
             pdf_sha256=sha, pages=pages, entries=len(data),
             note=f"{stamp} 自動重建（{'同版號內容修正' if same_ver else '新版'}，{changed} 條變動）")
    json.dump(v, open(VJ, "w"), ensure_ascii=False)
    publish(v, deploy, "data")
    notify("健保給付規定已更新", v["note"])
    return 0

def publish(v, deploy, kind):
    msg = f"{'rebuild' if kind == 'data' else 'check'}: {v['site_version']} {v['status']} {v['checked_at']}"
    sh("git", "add", "public/version.json", "public/data.json")
    if sh("git", "diff", "--cached", "--quiet", check=False).returncode:
        sh("git", "commit", "-m", msg)
    # GitHub 上可能有別處推的 commit（2026-12-15 發生過）：先合併再推，避免 push 失敗後用舊頁面部署蓋掉
    r = sh("git", "pull", "--rebase", "--autostash", "-q", check=False)
    if r.returncode:
        sh("git", "rebase", "--abort", check=False)
        log("git pull --rebase 失敗", r.stderr[-500:])
        notify("健保給付規定：GitHub 有衝突", "本機與 GitHub 分歧，未部署，請手動合併")
        return
    r = sh("git", "push", check=False)
    if r.returncode: log("git push 失敗", r.stderr[-500:])
    if deploy:
        r = sh("npx", "--yes", "wrangler", "deploy", check=False)
        if r.returncode:
            log("deploy 失敗", r.stderr[-800:])
            notify("健保給付規定：部署失敗", r.stderr[-200:])

if __name__ == "__main__":
    sys.exit(main())
