#!/usr/bin/env python3
"""Tests update/ with a runner made for it and a GitHub made up here: a proxy on this computer that is every https address there is,
with a certificate only these programs are told of. Nothing goes to the network, and all files are in a folder of its own.
usage: tests/update.py [WORD...]                      only the checks with one of these words in their name
       tests/update.py --runner NAME PROGRAM FOLDER [SUMS]
                                                      a real runner, built as an older release: FOLDER is as in its release, and PROGRAM
                                                      where it is in that; SUMS is the file with its checksums. A copy of it is updated to a
                                                      release made up here"""
import hashlib, http.server, io, os, random, shutil, signal, socketserver, ssl, subprocess, sys, tarfile, tempfile, threading, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = Path(tempfile.mkdtemp(prefix="pogue-update-test-"))
ARCH = "aarch64" if os.uname().machine == "aarch64" else "x86_64"
FILE = f"try-pogue-{ARCH}.tar.xz"
REPO = "/geoffwoollams/try-pogue/releases"
LIST = "SHA256SUMS"
FILES = "https://release-assets.githubusercontent.com/"
run = lambda *a, **k: subprocess.run([str(x) for x in a], check=True, **k)

# ---- the programs, one for each release
def program(version, where="try-pogue"):
    out = WORK / f"bin/{version}-{where.replace('/', '-')}"
    if not out.exists():
        out.parent.mkdir(exist_ok=True)
        run("cc", "-std=c11", "-O1", "-Wall", "-Wextra", *os.environ.get("CFLAGS", "").split(), f'-DVERSION="{version}"', f'-DPROGRAM="{where}"', "-o", out, HERE / "update.c", HERE / "../update/pogue_update.c")
    return out.read_bytes()

def archive(version, change=lambda files: None, more=(), where="try-pogue", top="./", big=0):
    """A release as the runners' are packed: every time in it is 0."""
    files = {where: program(version, where), "LICENSE": b"licence", "mods/a/mod.txt": version.encode(), "mods/link": "a/mod.txt",
             f"only-in-{version}": b"x", "big": random.Random(1).randbytes(big)}
    change(files)
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:xz", format=tarfile.GNU_FORMAT, preset=0) as t:
        for name, data in sorted(files.items()):
            i = tarfile.TarInfo(top + name)
            i.mode = 0o755 if name == where else 0o644
            if isinstance(data, str):
                i.type, i.linkname = tarfile.SYMTYPE, data
                t.addfile(i)
            else:
                i.size = len(data)
                t.addfile(i, io.BytesIO(data))
        for i in more:
            t.addfile(i)
    return out.getvalue()

# ---- GitHub
answers, asked, chunks = {}, [], {}
class Answer(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def do_GET(self):
        url = f"https://{self.host}{self.path}"
        asked.append(url)
        status, heads, body = answers.get(url, (404, {}, b"Not Found"))
        self.send_response(status)
        for k, v in heads.items(): self.send_header(k, v)
        if "Content-Length" not in heads and "Transfer-Encoding" not in heads: self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        size, wait = chunks.get(url, (1 << 20, 0))
        try:
            if "Transfer-Encoding" in heads:
                while True: self.wfile.write(b"1000\r\n" + b"x" * 4096 + b"\r\n")
            for at in range(0, len(body), size):
                self.wfile.write(body[at:at + size]); self.wfile.flush(); time.sleep(wait)
            if int(heads.get("Content-Length", 0)) > len(body): self.close_connection = True
        except OSError:
            self.close_connection = True

class Proxy(socketserver.StreamRequestHandler):
    def handle(self):
        line = self.rfile.readline().decode()
        while self.rfile.readline().strip(): pass
        if not line.startswith("CONNECT "):
            asked.append("not https: " + line.strip())
            return
        self.wfile.write(b"HTTP/1.1 200 OK\r\n\r\n"); self.wfile.flush()
        try:
            with context.wrap_socket(self.connection, server_side=True) as s:
                Answer.host = property(lambda h: h.headers["Host"])
                Answer(s, self.client_address, self.server)
        except OSError: pass
class Server(socketserver.ThreadingTCPServer):
    daemon_threads = allow_reuse_address = True
    def handle_error(self, *a): pass

key = ("-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes")
(WORK / "names").write_text("basicConstraints=critical,CA:FALSE\nsubjectAltName=DNS:github.com,DNS:*.githubusercontent.com,DNS:example.com\n")
quiet = {"stderr": subprocess.DEVNULL, "stdout": subprocess.DEVNULL}
run("openssl", "req", "-x509", *key, "-keyout", WORK / "ca-key", "-out", WORK / "ca", "-days", "2", "-subj", "/CN=made up", "-addext", "keyUsage=critical,keyCertSign", **quiet)
run("openssl", "req", "-new", *key, "-keyout", WORK / "key", "-out", WORK / "request", "-subj", "/CN=github.com", **quiet)
run("openssl", "x509", "-req", "-in", WORK / "request", "-CA", WORK / "ca", "-CAkey", WORK / "ca-key", "-set_serial", "1", "-days", "2", "-extfile", WORK / "names", "-out", WORK / "cert", **quiet)
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain(WORK / "cert", WORK / "key")
server = Server(("127.0.0.1", 0), Proxy)
threading.Thread(target=server.serve_forever, daemon=True).start()

def leads(to, status=302): return status, {"Location": to}, b""
def release(version, data, sums=None, latest=True):
    """GitHub has this release."""
    base = f"https://github.com{REPO}"
    if latest:
        answers.clear(); chunks.clear()
        answers[f"{base}/latest"] = leads(f"{base}/tag/{version}")
    if sums is None: sums = f"{'0' * 64}  try-pogue-source.tar.xz\n{hashlib.sha256(data).hexdigest()}  {FILE}\n".encode()
    for name, what in (LIST, sums), (FILE, data):
        answers[f"{base}/download/{version}/{name}"] = leads(f"{FILES}{version}/{name}?sig=a%2Fb&x=1")
        answers[f"{FILES}{version}/{name}?sig=a%2Fb&x=1"] = 200, {}, what
ARCHIVE = lambda version: f"{FILES}{version}/{FILE}?sig=a%2Fb&x=1"
SUMS = lambda version: f"{FILES}{version}/SHA256SUMS?sig=a%2Fb&x=1"

# ---- the player's side
HOME = WORK / "home"
def env(**more):
    e = {"PATH": os.environ["PATH"], "HOME": str(HOME), "https_proxy": f"http://127.0.0.1:{server.server_address[1]}", "CURL_CA_BUNDLE": str(WORK / "ca"), "LANG": "de_DE.UTF-8"}
    return {k: str(v) for k, v in {**e, **more}.items() if v is not None}
def place(version="try-pogue2", folder="games/my rünner: 1", data=None):
    """A release that the player unpacked."""
    to = HOME / folder
    to.mkdir(parents=True)
    (WORK / "place.tar.xz").write_bytes(data or archive(version))
    run("tar", "--force-local", "-C", to, "-xf", WORK / "place.tar.xz")
    asked.clear()
    return to
def state(folder):
    return {str(p.relative_to(folder)): os.readlink(p) if p.is_symlink() else p.read_bytes() for p in folder.rglob("*") if p.is_symlink() or not p.is_dir()}
def update(folder, name="try-pogue", **k):
    return subprocess.run([str(folder / name), "update"], capture_output=True, text=True, env=env(**k.pop("env", {})), timeout=100, **k)

checks, failed, counted = [], [], [0]
def check(f): checks.append(f); return f
def is_(what, got, want):
    counted[0] += 1
    if got != want: raise AssertionError(f"{what}: {got!r}, not {want!r}")
def says(r, status, text):
    is_(f"exit status with {r.stderr!r}", r.returncode, status)
    is_("stdout", r.stdout, "")
    counted[0] += 1
    if text not in r.stderr: raise AssertionError(f"says {r.stderr!r}, not {text!r}")
def clean(folder): is_("left over", [p.name for p in folder.parent.iterdir() if p.name.endswith(".update")], [])
def stays(folder, text, status=1, **k):
    """Whatever it is that is wrong: the old one is as it was, and nothing is left over."""
    before = state(folder)
    r = update(folder, **k)
    says(r, status, text)
    is_("the old one", state(folder) == before, True)
    clean(folder)

@check
def updates():
    folder = place()
    (folder.parent / "saves").mkdir(); (folder.parent / "saves/one").write_text("mine")
    folder.chmod(0o750)
    (folder / "mods/a/mod.txt").write_text("changed by hand")
    (HOME / ".local/bin").mkdir(parents=True); (HOME / ".local/bin/try").symlink_to(folder / "try-pogue")
    (HOME / ".curlrc").write_text("no-such-option\n"); (HOME / ".wgetrc").write_text("no_such = 1\n")
    data = archive("try-pogue10"); release("try-pogue10", data)
    r = subprocess.run([HOME / ".local/bin/try", "update"], capture_output=True, text=True, env=env(TAR_OPTIONS="--nonsense"), cwd=folder)
    says(r, 0, f"{folder}/try-pogue: try-pogue2 is now try-pogue10\n")
    says(r, 0, "a terminal that is in that folder")
    new = state(folder)
    is_("files", sorted(new), sorted(["try-pogue", "LICENSE", "mods/a/mod.txt", "mods/link", "only-in-try-pogue10", "big"]))
    is_("the program", new["try-pogue"] == program("try-pogue10"), True)
    is_("its files", (new["mods/a/mod.txt"], new["mods/link"]), (b"try-pogue10", "a/mod.txt"))
    is_("the folder's mode", folder.stat().st_mode & 0o777, 0o750)
    is_("saves", (folder.parent / "saves/one").read_text(), "mine")
    clean(folder)
    is_("asked", asked, [f"https://github.com{REPO}/latest", f"https://github.com{REPO}/download/try-pogue10/SHA256SUMS", SUMS("try-pogue10"),
                         f"https://github.com{REPO}/download/try-pogue10/{FILE}", ARCHIVE("try-pogue10")])
    asked.clear()
    stays(folder, f"{folder}/try-pogue is up to date (try-pogue10)", 0)
    is_("asked", asked, [f"https://github.com{REPO}/latest"])

@check
def never_an_older_one():
    folder = place("try-pogue10")
    for old in "try-pogue2", "try-pogue9": release(old, archive(old)); stays(folder, "is up to date (try-pogue10)", 0)
    folder = place("try-pogue2-5-g0123abc-dirty", "own")
    release("try-pogue2", archive("try-pogue2")); stays(folder, "is up to date", 0)
    release("try-pogue3", archive("try-pogue3")); says(update(folder), 0, "is now try-pogue3")

@check
def in_a_folder_of_the_archive():
    folder = place(folder="dos/try", data=archive("dos-2026.12.01-pogue8", where="bin/try-pogue"))
    release("dos-2027.01.02-pogue9", archive("dos-2027.01.02-pogue9", where="bin/try-pogue", top="try-pogue/"))
    says(update(folder / "bin"), 0, "dos-2026.12.01-pogue8 is now dos-2027.01.02-pogue9")
    is_("mod", state(folder)["mods/a/mod.txt"], b"dos-2027.01.02-pogue9"); clean(folder)

@check
def damaged_downloads():
    folder = place(); data = archive("try-pogue3")
    release("try-pogue3", data)
    answers[ARCHIVE("try-pogue3")] = 200, {}, data[:-9] + b"x" + data[-8:]
    stays(folder, "the download is damaged")
    answers[ARCHIVE("try-pogue3")] = 200, {}, data[:1000]
    stays(folder, "the download is damaged")
    answers[ARCHIVE("try-pogue3")] = 200, {"Content-Length": str(len(data))}, data[:1000]
    stays(folder, "GitHub can't be reached")
    other = "0" * 64 + "  other.tar.xz\n"
    for sums in b"", b"<html>", other.encode(), f"abc  {FILE}\n".encode(), f"{hashlib.sha256(data).hexdigest()}  x{FILE}\n".encode():
        release("try-pogue3", data, sums); stays(folder, f"try-pogue3 has no {FILE} to download")
    release("try-pogue3", b"not an archive"); stays(folder, "try-pogue3 can't be unpacked")

@check
def answers_from_github():
    folder = place(); base = f"https://github.com{REPO}"
    for status, text in (404, "doesn't have it"), (429, "too many questions"), (403, "too many questions"), (410, "can't give it now (410)"), (200, "can't give it now (200)"):
        release("try-pogue3", archive("try-pogue3")); answers[f"{base}/latest"] = status, {}, b"no"; stays(folder, text)
    answers[f"{base}/latest"] = leads(base); stays(folder, "try-pogue has no release yet")
    for tag in "nightly", "try-pogue", "..-pogue3", "a%20-pogue3", "try-pogue3?x=/..", "try-pogue1234567890", "x" * 70 + "-pogue3":
        answers[f"{base}/latest"] = leads(f"{base}/tag/{tag}"); stays(folder, "GitHub's answer isn't a release of try-pogue")
    answers[f"{base}/latest"] = leads(f"{base}/latest"); stays(folder, "lead nowhere")
    # the repository was given another name
    release("try-pogue3", archive("try-pogue3")); answers["https://github.com/geoffwoollams/new/releases/latest"] = answers[f"{base}/latest"]
    answers[f"{base}/latest"] = leads("https://github.com/geoffwoollams/new/releases/latest", 301); says(update(folder), 0, "is now try-pogue3")

@check
def leading_elsewhere():
    folder = place(); data = archive("try-pogue3"); base = f"https://github.com{REPO}"
    for to in "https://example.com/x", "http://github.com/x", "https://github.com.example.com/x", "https://github.com@example.com/x", "https://github.com:444/x", \
              "https://xgithubusercontent.com/x", "https://.githubusercontent.com.example.com/", "file:///etc/passwd", "ftp://github.com/x":
        for at in "latest", "download/try-pogue3/SHA256SUMS", f"download/try-pogue3/{FILE}":
            release("try-pogue3", data); answers[f"{base}/{at}"] = leads(to); answers["https://example.com/x"] = 200, {}, data
            asked.clear(); stays(folder, "leads somewhere else")
            is_("nobody else is asked", [a for a in asked if "github.com/geoff" not in a and "release-assets.githubusercontent.com" not in a], [])

@check
def too_large():
    folder = place(); release("try-pogue3", archive("try-pogue3"))
    answers[ARCHIVE("try-pogue3")] = 200, {"Content-Length": str(3 << 30)}, b"x"; stays(folder, "too large")
    answers[SUMS("try-pogue3")] = 200, {"Transfer-Encoding": "chunked"}, b""; stays(folder, "too large")

@check
def no_network():
    folder = place(); release("try-pogue3", archive("try-pogue3"))
    stays(folder, "GitHub can't be reached", env={"https_proxy": "http://127.0.0.1:1"})
    is_("asked", asked, [])
    stays(folder, "GitHub can't be reached", env={"CURL_CA_BUNDLE": None}) # a certificate nobody vouches for

@check
def wrong_archives():
    folder = place()
    def info(name, kind=tarfile.REGTYPE, link="", mode=0o644):
        i = tarfile.TarInfo(name); i.type, i.linkname, i.mode = kind, link, mode
        return i
    def drop(f): del f["try-pogue"]
    def foreign(f): f["try-pogue"] = f["try-pogue"][:18] + bytes([243, 0]) + f["try-pogue"][20:]
    outside = WORK / "outside"
    for text, kw in [
        ("can't be unpacked", {"more": [info("../../../outside")]}), ("can't be unpacked", {"more": [info("mods/../../../../outside")]}),
        ("doesn't belong there", {"more": [info("l", tarfile.SYMTYPE, "../x")]}), ("doesn't belong there", {"more": [info("l", tarfile.SYMTYPE, "/etc")]}),
        ("doesn't belong there", {"more": [info("mods/a/l", tarfile.SYMTYPE, "../../x/../..")]}), ("doesn't belong there", {"more": [info("pipe", tarfile.FIFOTYPE)]}),
        ("", {"more": [info("l", tarfile.SYMTYPE, str(WORK)), info("l/outside")]}), ("can't be unpacked", {"more": [info("l", tarfile.LNKTYPE, "../../../../etc/passwd")]}),
        ("has no try-pogue in it", {"change": drop}), ("doesn't run on this computer", {"change": foreign}),
        ("isn't try-pogue3", {"change": lambda f: f.update({"try-pogue": program("try-pogue4")})}), ("isn't try-pogue3", {"change": lambda f: f.update({"try-pogue": program("try-pogue1")})}),
        ("isn't try-pogue3", {"change": lambda f: f.update({"try-pogue": program("try-pogue30")})}),
        ("has no try-pogue in it", {"change": lambda f: f.update({"try-pogue": "/bin/true"})}),
    ]:
        release("try-pogue3", archive("try-pogue3", **kw)); stays(folder, text); is_("outside", outside.exists(), False)
    # (tar takes the first / away: it stays inside)
    release("try-pogue3", archive("try-pogue3", more=[info(str(outside))])); update(folder); is_("outside", outside.exists(), False); clean(folder)

@check
def the_players_files():
    release("try-pogue3", archive("try-pogue3"))
    folder = place()
    for name in "holiday.jpg", "mods/mine/mod.txt", ".hidden":
        (folder / name).parent.mkdir(exist_ok=True); (folder / name).write_text("mine")
        stays(folder, f"has something in it that didn't come with try-pogue: {name}. Nothing was changed. Move it out of there, then update again")
        (folder / name).unlink()
    (folder / "mods").rename(folder.parent / "mods"); (folder / "mods").symlink_to("../mods")
    stays(folder, "didn't come with try-pogue: mods.")

@check
def files_with_other_times():
    release("try-pogue3", archive("try-pogue3")); folder = place()
    for name in ("only-in-try-pogue2", "mods/link"): os.utime(folder / name, (1e9, 1e9), follow_symlinks=False)
    stays(folder, "didn't come with try-pogue: only-in-try-pogue2.")
    for no in "", "only-in-try-pogue\n", "x/only-in-try-pogue2\n", "only-in-try-pogue2/x": (folder / "files").write_text(no); os.utime(folder / "files", (0, 0)); stays(folder, "didn't come with try-pogue: only-in-try-pogue2.")
    (folder / "mods/__pycache__").mkdir(); (folder / "mods/__pycache__/a.cpython-314.pyc").write_text("x")
    for names in "only-in-try-pogue2", "LICENSE\nonly-in-try-pogue2\nmods/link\n":
        (folder / "files").write_text(names); os.utime(folder / "files", (0, 0)); (folder / "mine").write_text("x"); stays(folder, "didn't come with try-pogue: mine."); (folder / "mine").unlink()
    (folder / "mods/__pycache__/notes.txt").write_text("x"); stays(folder, "mods/__pycache__/notes.txt"); (folder / "mods/__pycache__/notes.txt").unlink()
    says(update(folder), 0, "is now try-pogue3"); is_("dropped", (folder / "only-in-try-pogue2").exists(), False)

@check
def not_for_it_to_update():
    release("try-pogue3", archive("try-pogue3"))
    folder = place(folder=".local/share/pogue/try/runtime"); stays(folder, "this one belongs to Pogue, which updates it")
    folder = place(folder="elsewhere/runtime"); (folder.parent / "installed.json").write_text("{}"); stays(folder, "this one belongs to Pogue")
    folder = place(folder=".local/share/pogue/runners/try"); stays(folder, "this one belongs to Pogue")
    folder = place(folder="tagged"); (folder / "INSTALLED_TAG").write_text("x"); stays(folder, "this one belongs to Pogue")
    folder = place(folder=".local/share/wine-pogue/try"); (folder / ".release").write_text("x"); stays(folder, "this one belongs to wine-pogue, which updates it")
    is_("asked", asked, [])
    folder = place(folder="renamed"); (folder / "try-pogue").rename(folder / "try"); stays(folder, "isn't as it was in the release", name="try")
    is_("asked", asked, [])
    # its own runner data beside it doesn't make it Pogue's
    folder = place(folder="pogue/try"); says(update(folder), 0, "is now try-pogue3")

@check
def packaged():
    # /usr/bin and /usr/local, in a view of the computer of its own
    release("try-pogue3", archive("try-pogue3")); folder = place()
    for to, text in ("/usr/lib", "this one came with the system's packages"), ("/usr/local/lib", ": try-pogue2 is now try-pogue3"):
        r = subprocess.run(["unshare", "-rm", "sh", "-c", 'mount -t tmpfs x "$1" && ls -d "$1" > /dev/null && cp -a "$2" "$1/try" && exec "$1/try/try-pogue" update', "sh",
            to if "local" in to else "/usr/share", folder], capture_output=True, text=True, env=env(), timeout=60)
        says(r, 1 if "packages" in text else 0, text)

@check
def not_writable():
    if not os.geteuid(): return
    folder = place(); release("try-pogue3", archive("try-pogue3"))
    for locked in folder, folder.parent:
        locked.chmod(0o555)
        try: stays(folder, f"try-pogue3 is out, but {locked} can't be written to: Permission denied")
        finally: locked.chmod(0o755)
        is_("nothing is downloaded", [a for a in asked if "download" in a], [])

@check
def is_running():
    folder = place(); release("try-pogue3", archive("try-pogue3"))
    game = subprocess.Popen([folder / "try-pogue", "play"]); time.sleep(0.2)
    try: stays(folder, "try-pogue is running: close it first")
    finally: game.kill(); game.wait()
    # one that is started while it downloads
    chunks[ARCHIVE("try-pogue3")] = 4000, 0.3
    games = []
    timer = threading.Timer(0.7, lambda: games.append(subprocess.Popen([folder / "try-pogue", "play"]))); timer.start()
    try: stays(folder, "try-pogue is running: close it first")
    finally: timer.join(); [(g.kill(), g.wait()) for g in games]
    # another copy is no reason
    other = place(folder="other"); game = subprocess.Popen([other / "try-pogue", "play"])
    try: chunks.clear(); says(update(folder), 0, "is now try-pogue3")
    finally: game.kill(); game.wait()

def begun(folder, **k):
    return subprocess.Popen([folder / "try-pogue", "update"], stderr=subprocess.PIPE, text=True, env=env(), **k)

@check
def two_at_once():
    folder = place(); release("try-pogue3", archive("try-pogue3")); chunks[ARCHIVE("try-pogue3")] = 4000, 0.3
    first = begun(folder); time.sleep(0.8); second = update(folder); err = first.communicate()[1]
    is_("the first", (first.returncode, "is now try-pogue3" in err), (0, True))
    says(second, 1, "another update is at work"); clean(folder)
    # many at the same moment
    chunks.clear(); folder = place(folder="many"); all_ = [begun(folder) for _ in range(12)]
    for p in all_:
        err = p.communicate()[1]
        counted[0] += 1
        if not ((p.returncode == 0 and ("is now" in err or "up to date" in err)) or (p.returncode == 1 and ("another update" in err or "running" in err or "can't be told" in err))): raise AssertionError(err)
    is_("the end", state(folder)["mods/a/mod.txt"], b"try-pogue3"); clean(folder)

@check
def told_to_stop():
    data = archive("try-pogue3", big=3 << 20); release("try-pogue3", data)
    for number, (sig, group) in enumerate([(signal.SIGTERM, False), (signal.SIGINT, True), (signal.SIGHUP, False)]):
        folder = place(folder=f"stop{number}"); before = state(folder); chunks[ARCHIVE("try-pogue3")] = 100000, 0.2
        p = begun(folder, start_new_session=True); time.sleep(0.9)
        os.killpg(p.pid, sig) if group else p.send_signal(sig)
        t = time.time(); err = p.communicate(timeout=10)[1]
        is_("stopped", (p.returncode, "stopped: nothing was changed" in err, time.time() - t < 3), (1, True, True))
        is_("the old one", state(folder) == before, True); clean(folder)

@check
def ended_by_force():
    old, new = archive("try-pogue2", big=2 << 20), archive("try-pogue3", big=2 << 20)
    release("try-pogue3", new); chunks[ARCHIVE("try-pogue3")] = 300000, 0.02
    folder = place(folder="force", data=old); a = state(folder)
    t = time.time(); says(update(folder), 0, "is now"); whole = time.time() - t; b = state(folder)
    seen, left = [0, 0], 0
    rounds = 60
    for i in range(rounds):
        shutil.rmtree(folder); place(folder="force2", data=old).rename(folder)
        p = subprocess.Popen([folder / "try-pogue", "update"], stderr=subprocess.DEVNULL, env=env(), start_new_session=True)
        time.sleep(whole * 1.1 * i / rounds); p.kill(); p.wait()
        now = state(folder); counted[0] += 1
        if now != a and now != b: raise AssertionError(f"after {i}: neither the old one nor the new one")
        seen[now == b] += 1; left += (folder.parent / ".force.update").exists()
        r = update(folder); says(r, 0, "try-pogue3"); is_("then", state(folder) == b, True)
        clean(folder) if "is now" in r.stderr else shutil.rmtree(folder.parent / ".force.update", ignore_errors=True)
    is_("both were seen, and things left over", (seen[0] > 0, left > 0), (True, True))
    print(f"        ended {rounds} times: {seen[0]} old, {seen[1]} new, {left} with something left over")

@check
def left_over():
    folder = place(); release("try-pogue3", archive("try-pogue3"))
    beside = folder.parent / f".{folder.name}.update"; (beside / "new/mods/deep").mkdir(parents=True)
    (beside / "new/mods/deep/x").write_text("old"); (beside / "archive").write_text("half"); (beside / "lock").touch()
    precious = HOME / "precious"; precious.mkdir(); (precious / "x").write_text("mine"); (beside / "new/link").symlink_to(precious)
    says(update(folder), 0, "is now try-pogue3"); clean(folder); is_("where a link led", (precious / "x").read_text(), "mine")
    folder = place(folder="in the way"); beside = folder.parent / ".in the way.update"; beside.symlink_to(precious)
    says(update(folder), 1, "is in the way: move it away first"); is_("precious", sorted(p.name for p in precious.iterdir()), ["x"]); beside.unlink()

@check
def disk_full():
    release("try-pogue3", archive("try-pogue3", big=6 << 20)); folder = place(); small = WORK / "small"; small.mkdir()
    for size, text in ("3m", "the download can't be written to"), ("9m", "can't be unpacked in"), ("16m", "is now try-pogue3"):
        r = subprocess.run(["unshare", "-rm", "sh", "-c", 'mount -t tmpfs -o size=$1 x "$2" && cp -a "$3" "$2/try" && "$2/try/try-pogue" update; s=$?; "$2/try/try-pogue" version >&2; ls -A "$2" >&2; exit $s',
            "sh", size, small, folder], capture_output=True, text=True, env=env(), timeout=60)
        is_(f"{size}: {r.stderr}", (r.returncode, text in r.stderr, r.stderr.splitlines()[-2:]), (int("is now" not in text), True, [f"try-pogue {'try-pogue3' if 'is now' in text else 'try-pogue2'} (made up)", "try"]))

@check
def swapped_in_two_steps():
    run("cc", "-shared", "-fPIC", "-o", WORK / "no-exchange.so", HERE / "no-exchange.c", "-ldl")
    release("try-pogue3", archive("try-pogue3")); folder = place()
    for at in 1, 2: stays(folder, "can't be replaced: Input/output error", env={"LD_PRELOAD": WORK / "no-exchange.so", "FAIL_AT": at})
    r = update(folder, env={"LD_PRELOAD": WORK / "no-exchange.so"}); says(r, 0, "is now try-pogue3"); is_("mod", state(folder)["mods/a/mod.txt"], b"try-pogue3"); clean(folder)

def only(*tools):
    to = WORK / f"path-{'-'.join(tools)}"; to.mkdir(exist_ok=True)
    for t in tools: (to / t).exists() or (to / t).symlink_to(shutil.which(t))
    return to

@check
def missing_tools():
    release("try-pogue3", archive("try-pogue3")); folder = place()
    stays(folder, "curl is missing: install it first", env={"PATH": only("tar", "xz", "sha256sum")})
    for gone in "tar", "xz", "sha256sum":
        stays(folder, f"{gone} is missing: install it first", env={"PATH": only(*{"curl", "tar", "xz", "sha256sum"} - {gone})})
    is_("asked", asked, [])

@check
def with_wget():
    if not shutil.which("wget"): print("        skipped: no wget"); return
    path = only("tar", "xz", "sha256sum"); real = shutil.which("wget")
    (path / "wget").write_text(f'#!/bin/sh\nexec {real} --ca-certificate={WORK}/ca "$@"\n'); (path / "wget").chmod(0o755)
    e = {"env": {"PATH": path}}
    folder = place(); data = archive("try-pogue3"); release("try-pogue3", data); base = f"https://github.com{REPO}"
    answers[f"{base}/latest"] = leads("https://example.com/x"); stays(folder, "leads somewhere else", **e)
    answers[f"{base}/latest"] = 429, {}, b""; stays(folder, "too many questions", **e)
    answers[f"{base}/latest"] = 404, {}, b""; stays(folder, "doesn't have it", **e)
    release("try-pogue3", data); answers[SUMS("try-pogue3")] = 200, {"Transfer-Encoding": "chunked"}, b""; r = update(folder, **e); is_("too large", r.returncode, 1); clean(folder)
    release("try-pogue3", data)
    r = update(folder, env={"PATH": path, "https_proxy": "http://127.0.0.1:1"}); is_("no network", (r.returncode, "can't be reached" in r.stderr), (1, True))
    answers[ARCHIVE("try-pogue3")] = 200, {}, data[:1000]; r = update(folder, **e); is_(f"damaged: {r.stderr}", (r.returncode, "damaged" in r.stderr), (1, True)); clean(folder)
    release("try-pogue3", data); r = update(folder, **e); is_(f"with wget: {r.stderr}", (r.returncode, "is now try-pogue3" in r.stderr), (0, True)); clean(folder)

def a_real_runner(name, where, given, sums="SHA256SUMS"):
    global REPO, FILE, LIST
    LIST = sums
    REPO, FILE, tag = f"/geoffwoollams/{name}/releases", f"{name}-{ARCH}.tar.xz", f"{name}999"
    folder = HOME / "my runners: 1" / name
    shutil.copytree(given, folder, symlinks=True)
    kept = HOME / f".local/share/pogue/runnerdata/{name}"; kept.mkdir(parents=True); (kept / "save").write_text("mine")
    old = state(folder); new = {**old, where: program(tag, where)}
    data = archive(tag, lambda files: (files.clear(), files.update(new)), where=where)
    (WORK / "run").mkdir(mode=0o700)
    def go(*args):
        r = subprocess.run([folder / where, *args], capture_output=True, text=True, timeout=100, env=env(XDG_RUNTIME_DIR=WORK / "run", DISPLAY=None))
        return r.returncode, r.stdout, r.stderr
    release(tag, data[:-9] + bytes(9), sums=f"{hashlib.sha256(data).hexdigest()}  {FILE}\n".encode())
    is_("a damaged one", go("update"), (1, "", f"{name}: downloading {tag}\n{name}: the download is damaged, so nothing was changed: try again later\n"))
    is_("the old one", state(folder) == old, True)
    (folder / "holiday.jpg").write_text("mine"); release(tag, data); code, _, err = go("update")
    is_("with a file of the player's", (code, "Move it out of there, then update again" in err), (1, True)); (folder / "holiday.jpg").unlink()
    is_("the old one", state(folder) == old, True)
    version = go("version")[1].split(); code, out, err = go("update")
    is_(f"says {err!r}", (code, out, err.endswith(f" is now {tag}\n"), err.split(" is now ")[0].split()[-1] in version), (0, "", True, True))
    is_("the new one", state(folder) == new, True); is_("a save", (kept / "save").read_text(), "mine"); clean(folder)
    print(err, end="")

if sys.argv[1:2] == ["--runner"]:
    real = sys.argv[2:]; checks[:] = [lambda: a_real_runner(*real)]; checks[0].__name__ = real[0]; del sys.argv[1:]
try:
    for c in checks:
        if sys.argv[1:] and not any(w in c.__name__ for w in sys.argv[1:]): continue
        shutil.rmtree(HOME, ignore_errors=True); HOME.mkdir(); asked.clear()
        try: c(); print("ok     ", c.__name__.replace("_", " "))
        except Exception as e:
            failed.append(c.__name__); print("FAILED ", c.__name__.replace("_", " "), "\n       ", type(e).__name__, e)
finally:
    subprocess.run(["chmod", "-R", "u+rwX", WORK]); shutil.rmtree(WORK, ignore_errors=True)
print(f"{counted[0]} checks" + (f", failed in: {', '.join(failed)}" if failed else ""))
sys.exit(bool(failed))
