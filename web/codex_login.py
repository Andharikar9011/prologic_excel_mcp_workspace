"""Launch the official Codex browser sign-in for the local workspace."""

from ipaddress import ip_address
import subprocess
from threading import Lock, Thread

from starlette.responses import JSONResponse

from rfq_analysis.codex_provider import codex_command


class CodexLogin:
    def __init__(self):
        self.lock = Lock()
        self.state = None

    def _login(self, binary):
        try:
            result = subprocess.run([binary, "login"], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
            state = None if result.returncode == 0 else "failed"
        except subprocess.TimeoutExpired:
            state = "expired"
        except OSError:
            state = "failed"
        with self.lock:
            self.state = state

    def status(self, start=False):
        with self.lock:
            if self.state == "pending":
                return "pending"
            try:
                binary = codex_command()
                result = subprocess.run([binary, "login", "status"], stdin=subprocess.DEVNULL,
                                        capture_output=True, text=True, timeout=5)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                return "unavailable"
            message = (result.stdout + result.stderr).casefold()
            if result.returncode == 0 and "using chatgpt" in message:
                return "signed_in"
            if start:
                self.state = "pending"
                Thread(target=self._login, args=(binary,), daemon=True).start()
                return self.state
            if self.state:
                return self.state
            return "other_login" if result.returncode == 0 else "signed_out"


def codex_login(request):
    try:
        local = request.client is not None and ip_address(request.client.host).is_loopback
    except ValueError:
        local = False
    origin = request.headers.get("origin")
    if not local or origin and origin != str(request.base_url).rstrip("/"):
        return JSONResponse({"error": "Open the workspace directly on this computer to sign in."}, status_code=403)
    start = request.method == "POST"
    if start and request.headers.get("content-type") != "application/json":
        return JSONResponse({"error": "Send a JSON request."}, status_code=415)
    return JSONResponse({"state": request.app.state.codex_login.status(start)}, headers={"Cache-Control": "no-store"})
