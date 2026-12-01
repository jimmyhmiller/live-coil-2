import sys, time, subprocess, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tests", "running"))
import nrepl
env=dict(os.environ, LIVE_WATCH="0", COIL_NAMESPACE_ROOTS=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "src")+":"+os.getcwd())
p=subprocess.Popen(["./app"], env=env, stdout=subprocess.DEVNULL, stderr=open("err.log","w"))
for _ in range(200):
    if os.path.exists(".nrepl-port") and open(".nrepl-port").read().strip(): break
    time.sleep(0.05)
c=nrepl.Client(int(open(".nrepl-port").read()), timeout=60)
print(c.eval("(base)", ns="app"))
sent=c.send(op="eval", code="(const N (comptime (spin 1)))", ns="app")
time.sleep(1.5)
iid=c.send(op="interrupt", **{"interrupt-id": sent})
c.socket.settimeout(15)
try:
    while True: print(c.receive())
except Exception as e: print("ex", e)
p.kill()
print(open("err.log").read())
