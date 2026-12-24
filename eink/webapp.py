"""Phone remote for a running simulation: one page, a few controls, standard library only.

    web = WebApp(port=8080)          # serves in background threads; next free port if taken
    print(web.url)
    while True:
        world.step()
        web.wait(world, 1.0)         # apply what the phone asked for, for up to a second

HTTP threads never touch the world: they queue commands, which the sim loop applies between steps
with apply() / wait(). They answer from the status snapshot taken at that moment.

    GET  /              the page
    GET  /api/status    {"people", "sick", "villages", "births", "genocide", "hunt", "speed"}
    POST /api/aids      {}
    POST /api/genocide  {"on": true|false}
    POST /api/restart   {}              new random world, genocide off
    POST /api/speed     {"speed": 1-15} ticks per frame; the sim loop reads web.speed

POSTs need Content-Type: application/json. Only local-network clients are served, and requests from
other websites are refused (Origin and Host are checked).
"""
import ipaddress
import json
import queue
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

PORT = 8080
TRIES = 20          # ports to try from the first one
MAX_SPEED = 15      # ticks per frame
ANSWER_WAIT = 3.0   # seconds a POST waits for the sim loop before answering "queued"

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Village</title>
<style>
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
body{margin:0;min-height:100vh;min-height:100dvh;padding:24px;display:flex;flex-direction:column;
justify-content:center;gap:24px;max-width:480px;margin:auto;background:#fff;color:#000;
font:18px/1.4 -apple-system,system-ui,sans-serif;user-select:none;-webkit-user-select:none}
button{font:inherit;color:inherit;background:#fff;border:4px solid #000;border-radius:20px;
width:100%;cursor:pointer;touch-action:manipulation}
#aids{height:36vh;font-size:40px;font-weight:800;background:#000;color:#fff}
#aids:active,#aids.busy{background:#fff;color:#000}
#gen{height:96px;padding:0 24px;font-size:28px;font-weight:800;display:flex;align-items:center;
justify-content:space-between}
#gen i{width:84px;height:48px;border:4px solid #000;border-radius:24px;position:relative;flex:none}
#gen i:after{content:"";position:absolute;top:4px;left:4px;width:32px;height:32px;border-radius:50%;
background:#000;transition:transform .15s}
#gen[aria-checked=true]{background:#000;color:#fff}
#gen[aria-checked=true] i{border-color:#fff}
#gen[aria-checked=true] i:after{background:#fff;transform:translateX(36px)}
label{display:block;font-weight:800}
label b{float:right}
#speed{display:block;width:100%;height:44px;margin:0;accent-color:#000}
#restart{height:64px;font-size:22px;font-weight:800}
p{margin:0;text-align:center;min-height:2.8em}
</style></head><body>
<button id="aids">Give AIDS</button>
<button id="gen" role="switch" aria-checked="false"><span>Genocide</span><i></i></button>
<label>Speed <b id="speedval"></b><input id="speed" type="range" min="1" max="15" step="1" value="3"></label>
<button id="restart">Restart sim</button>
<p><span id="msg" role="status"></span><br><span id="live"></span></p>
<script>
const $=id=>document.getElementById(id);
let sending=0,note=0,dragging=false;
function say(t){$("msg").textContent=t;clearTimeout(note);note=setTimeout(()=>$("msg").textContent="",4000)}
function show(s){
  if(!sending)$("gen").setAttribute("aria-checked",s.genocide);
  if(!sending&&!dragging&&s.speed){$("speed").value=s.speed;speedText()}
  $("live").textContent=s.people===undefined?"":`${s.people} alive, ${s.sick} sick, ${s.villages} village${s.villages==1?"":"s"}`
    +(s.hunt?` (${s.hunt[0]} hunting ${s.hunt[1]})`:"");
}
function speedText(){$("speedval").textContent=$("speed").value+"x"}
async function post(path,body){
  sending++;
  try{
    const r=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
    if(!r.ok)throw 0;
    return await r.json();
  }finally{sending--}
}
$("aids").onclick=async()=>{
  $("aids").classList.add("busy");setTimeout(()=>$("aids").classList.remove("busy"),200);
  if(navigator.vibrate)navigator.vibrate(40);
  say("Infecting someone...");
  try{const r=await post("/api/aids",{});show(r.status);
    say(r.queued?"Waiting for the display...":r.result?"Someone has it now.":"Everyone already has it.")}
  catch(e){say("Can't reach the village.")}
};
$("gen").onclick=async()=>{
  const on=$("gen").getAttribute("aria-checked")!="true";
  $("gen").setAttribute("aria-checked",on);
  say(on?"The largest village is arming up.":"Everyone goes home.");
  try{const r=await post("/api/genocide",{on});show(r.status)}
  catch(e){say("Can't reach the village.");poll()}
};
$("speed").oninput=()=>{dragging=true;speedText()};
$("speed").onchange=async()=>{
  dragging=false;
  try{const r=await post("/api/speed",{speed:+$("speed").value});show(r.status)}
  catch(e){say("Can't reach the village.");poll()}
};
$("restart").onclick=async()=>{
  say("Starting a new world...");
  try{const r=await post("/api/restart",{});show(r.status);say(r.queued?"Waiting for the display...":"New world.")}
  catch(e){say("Can't reach the village.")}
};
async function poll(){
  try{const r=await fetch("/api/status",{cache:"no-store"});if(!r.ok)throw 0;show(await r.json())}
  catch(e){$("live").textContent="Village offline"}
}
poll();setInterval(()=>{if(!document.hidden)poll()},2000);
</script></body></html>
"""


def lan_ip(peer=None):
    """This computer's address on the local network, or None. `peer`: a LAN address to reach (the panel).

    Connecting a UDP socket only makes the OS choose a route: nothing is sent.
    """
    for target in (peer, "192.0.2.1", "192.168.1.1", "10.0.0.1"):
        if not target:
            continue
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((target, 9))
                ip = s.getsockname()[0]
        except OSError:
            continue
        if _local(ip) and not ipaddress.ip_address(ip).is_loopback:
            return ip
    return None


def _local(ip):
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.is_private and not a.is_unspecified


class _Command:
    def __init__(self, name, value=None):
        self.name, self.value = name, value
        self.done = threading.Event()
        self.result = None


class _Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "eink", ""
    protocol_version = "HTTP/1.1"
    timeout = 15        # drop idle connections

    def log_message(self, *args):
        pass

    def _send(self, code, body, ctype="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        if code >= 400:
            self.close_connection = True    # a refused body may still be unread
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")     # no clickjacking from another page
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _host_ok(self):
        """Only addresses and local names: a website's domain re-pointed at this machine is refused."""
        try:
            name = urlsplit("//" + self.headers.get("Host", "")).hostname or ""
        except ValueError:
            return False
        if name == "localhost" or name.endswith(".local"):
            return True
        return _local(name)

    def _same_origin(self):
        origin = self.headers.get("Origin")
        if origin is not None and origin.lower() != "http://" + self.headers.get("Host", "").lower():
            return False
        return self.headers.get("Sec-Fetch-Site", "same-origin") in ("same-origin", "none")

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, {"error": "forbidden"})
        path = self.path.split("?")[0]
        if path == "/":
            self._send(200, PAGE.encode(), "text/html; charset=utf-8")
        elif path == "/api/status":
            self._send(200, self.server.app.status())
        else:
            self._send(404, {"error": "not found"})

    do_HEAD = do_GET

    def do_POST(self):
        if not self._host_ok() or not self._same_origin():
            return self._send(403, {"error": "forbidden"})
        # other sites can't send this type without a CORS preflight, which is never granted
        if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
            return self._send(415, {"error": "send application/json"})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 <= size <= 1024:
                return self._send(413, {"error": "too large"})
            body = json.loads(self.rfile.read(size) or b"{}")
        except (ValueError, RecursionError):
            return self._send(400, {"error": "bad request"})
        if self.path == "/api/aids":
            cmd = _Command("aids")
        elif self.path == "/api/genocide":
            if not isinstance(body, dict) or not isinstance(body.get("on"), bool):
                return self._send(400, {"error": 'expected {"on": true|false}'})
            cmd = _Command("genocide", body["on"])
        elif self.path == "/api/restart":
            cmd = _Command("restart")
        elif self.path == "/api/speed":
            speed = body.get("speed") if isinstance(body, dict) else None
            if type(speed) is not int or not 1 <= speed <= MAX_SPEED:
                return self._send(400, {"error": f"expected a speed from 1 to {MAX_SPEED}"})
            app = self.server.app
            app.speed = speed       # read by the sim loop; doesn't touch the world
            return self._send(200, {"queued": False, "result": speed, "status": app.status()})
        else:
            return self._send(404, {"error": "not found"})
        app = self.server.app
        if not app.submit(cmd):
            return self._send(503, {"error": "busy"})
        done = cmd.done.wait(ANSWER_WAIT)
        self._send(200 if done else 202, {"queued": not done, "result": cmd.result, "status": app.status()})


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    app = None

    def verify_request(self, request, client_address):
        return _local(client_address[0])

    def handle_error(self, request, client_address):
        pass            # phones drop connections all the time


def _taken(port):
    """Something already answers on this port (binding could still succeed next to it on macOS)."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


class WebApp:
    """Raises OSError if no port can be opened."""

    def __init__(self, port=PORT, peer=None, speed=3):
        self.speed = speed
        self.restarted = False  # set when the world was replaced; the sim loop clears it
        self.commands = queue.Queue(maxsize=64)
        self._status = {"genocide": False}
        self._wanted = None     # last genocide command not applied yet
        self._lock = threading.Lock()
        err = None
        for p in range(port, min(port + TRIES, 65536)):
            if _taken(p):
                continue
            try:
                self.server = _Server(("0.0.0.0", p), _Handler)
                break
            except OSError as e:
                err = e
        else:
            raise OSError(f"no free port from {port}" + (f" ({err})" if err else ""))
        self.server.app = self
        self.port = self.server.server_address[1]
        self.ip = lan_ip(peer)
        self.url = f"http://{self.ip or '127.0.0.1'}:{self.port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    # ---- HTTP threads
    def submit(self, cmd):
        with self._lock:
            try:
                self.commands.put_nowait(cmd)
            except queue.Full:
                return False
            if cmd.name == "genocide":
                self._wanted = cmd
            return True

    def status(self):
        with self._lock:
            s = dict(self._status, speed=self.speed)
            if self._wanted is not None:    # accepted, about to be applied
                s["genocide"] = self._wanted.value
            return s

    # ---- sim loop
    def apply(self, world):
        """Run queued commands on the world and refresh the status."""
        self._run(world, None)

    def wait(self, world, seconds):
        """Sleep, applying commands as they come in."""
        end = time.monotonic() + seconds
        self._run(world, None)
        while True:
            left = end - time.monotonic()
            if left <= 0:
                return
            try:
                cmd = self.commands.get(timeout=left)
            except queue.Empty:
                return
            self._run(world, cmd)

    def _run(self, world, cmd):
        done = []
        while True:
            if cmd is None:
                try:
                    cmd = self.commands.get_nowait()
                except queue.Empty:
                    break
            if cmd.name == "aids":
                cmd.result = world.give_aids()
            elif cmd.name == "restart":
                world.__init__()        # in place: the sim loop keeps its reference
                self.restarted = cmd.result = True
            else:
                world.set_genocide(cmd.value)
                cmd.result = cmd.value
            done.append(cmd)
            cmd = None
        status = world.status()
        with self._lock:
            self._status = status
            if self._wanted in done:
                self._wanted = None
        for c in done:
            c.done.set()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
