import os, sys, subprocess, tempfile, time
from pathlib import Path
sys.path.insert(0, "/Users/jimmyhmiller/Documents/Code/projects/live-coil-2/tests/running")
import nrepl
ROOT = Path("/Users/jimmyhmiller/Documents/Code/projects/live-coil-2")
MAIN = """(module main)
(import "live")
(import "live.nrepl")
(import "coil.time" :as time)
(import "app.util" :as u)

(defn probe [] (-> i64) (u/area (u/Box :w 3)))

(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""
UTIL = """(module app.util)
(import "live")

(defstruct Box [(w i64)])

(defn area [(b Box)] (-> i64) (.w b))
"""
work = Path(sys.argv[1]).resolve(); work.mkdir(parents=True, exist_ok=True)
(work/"app").mkdir(exist_ok=True)
(work/"main.coil").write_text(MAIN); (work/"app"/"util.coil").write_text(UTIL)
env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT/'src'}:{work}", LIVE_WATCH="0")
b = subprocess.run(["coil","build","main.coil","-o","main","--emit-state","main.state"], cwd=work, env=env, capture_output=True, text=True)
assert b.returncode == 0, b.stderr
p = subprocess.Popen([str(work/"main")], cwd=work, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
pf = work/".nrepl-port"
while not (pf.exists() and pf.read_text().strip()): time.sleep(0.05)
c = nrepl.Client(int(pf.read_text().strip()), timeout=120)
mode = sys.argv[2]
print("probe", c.eval("(probe)", ns="main").get("value"))
if mode == "eval":
    print("eval", c.eval("(defstruct Box [(w i64) (h i64 :default 1)])", ns="app.util"))
elif mode == "evalmain":
    print("evalmain", c.eval("(defn probe [] (-> i64) (+ 1 (u/area (u/Box :w 3))))", ns="main"))
    print("evalmain-struct", c.eval("(defstruct Local [(w i64)])", ns="main"))
    print("evalmain-struct2", c.eval("(defstruct Local [(w i64) (h i64 :default 1)])", ns="main"))
else:
    (work/"app"/"util.coil").write_text(UTIL.replace("[(w i64)]", "[(w i64) (h i64 :default 1)]"))
    print("sync", c.request(op="sync"))
print("probe", c.eval("(probe)", ns="main").get("value"))
p.kill()
