import os, sys, subprocess, tempfile, time
from pathlib import Path
LIVE = Path(sys.argv[1]); COIL = sys.argv[2]
sys.path.insert(0, str(LIVE / "tests/running"))
import nrepl
APP = """(module app)
(import "live")
(import "live.nrepl")
(import "coil.time" :as time)

(defn fsum [(n i64)] (-> i64) (let [(mut t) 0] (for [i 0 n] (set! t (+ (load t) i))) (load t)))
(const S (comptime (fsum 6)))
(defn f [] (-> i64) 1)
(defn g [] (-> i64) (+ (f) 1))
(defn rec [(n i64)] (-> i64) (+ 1 (rec (+ n 1))))

(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""
work = Path(tempfile.mkdtemp()).resolve()
(work/"app.coil").write_text(APP)
env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{LIVE/'src'}:{work}", LIVE_WATCH="0")
b = subprocess.run([COIL,"build","app.coil","-o","app","--emit-state","app.state"], cwd=work, env=env, capture_output=True, text=True)
assert b.returncode == 0, b.stderr[-3000:]
err = open(work/"stderr.txt","w")
p = subprocess.Popen([str(work/"app")], cwd=work, env=env, stdout=subprocess.DEVNULL, stderr=err)
pf = work/".nrepl-port"
while not (pf.exists() and pf.read_text().strip()): time.sleep(0.05)
c = nrepl.Client(int(pf.read_text().strip()), timeout=120)
def ev(code):
    try:
        r = c.eval(code, ns="app"); return r.get("value") or ("ERR "+r.get("ex","")+" "+r.get("err","")[:300])
    except Exception as e: return f"EXC {e}"
print("T:", ev("(const T (comptime (fsum 4)))"), ev("T"))
print("STDERR after T:", (work/"stderr.txt").read_text()[:400])
mode = sys.argv[3] if len(sys.argv) > 3 else "paused"
if mode == "stubpanic":
    print("redef:", ev("(defn fsum [(n i64)] (-> i64) (if (> n 0) (panic \"no\") 0))")[:80])
    t=time.time(); r=ev("(const B (comptime (fsum 1)))"); print("B TOOK", f"{time.time()-t:.1f}s", r[:100])
    print("after B:", ev("(+ 1 2)"))
    t=time.time(); r=ev("(const R (comptime (rec 0)))"); print("R TOOK", f"{time.time()-t:.1f}s", r[:100])
    print("after R:", ev("(+ 1 2)"))
elif mode == "boom":
    t=time.time(); r=ev("(defn boom [(n i64)] (-> i64) (if (> n 0) (panic \"no\") 0))\n(const B (comptime (boom 1)))"); print("B TOOK", f"{time.time()-t:.1f}s", r[:100])
    print("after B:", ev("(+ 1 2)"))
    t=time.time(); r=ev("(const R (comptime (rec 0)))"); print("R TOOK", f"{time.time()-t:.1f}s", r[:100])
    print("after R:", ev("(+ 1 2)"))
elif mode == "both":
    print("pause:", ev("(defn f [(x i64)] (-> i64) x)"))
    t=time.time(); r=ev("(const P (comptime (g)))"); print("P TOOK", f"{time.time()-t:.1f}s", r[:100])
    print("after P:", ev("(+ 1 2)"))
    t=time.time(); r=ev("(const R (comptime (rec 0)))"); print("R TOOK", f"{time.time()-t:.1f}s", r[:100])
    print("after R:", ev("(+ 1 2)"))
elif mode == "paused":
    print("pause:", ev("(defn f [(x i64)] (-> i64) x)"))
    t=time.time(); print("P:", ev("(const P (comptime (g)))"), f"{time.time()-t:.1f}s")
    print("after:", ev("(+ 1 2)"))
else:
    t=time.time(); r=ev("(const R (comptime (rec 0)))"); print("TOOK", f"{time.time()-t:.1f}s"); print("R:", r[:120])
    print("after:", ev("(+ 1 2)"))
print("alive:", p.poll())
print("STDERR end:", (work/"stderr.txt").read_text()[-800:])
p.kill()
