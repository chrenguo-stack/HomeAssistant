"""[GPT] Disposable localhost-only HA/Mosquitto harness. Use only in isolated VM."""
import os
import secrets
import socket
import subprocess
import sys
import time

image = "sha256:ceaa1d541610ed761c1399787c4108d4cfa6eec6a28bdefe4d169c9d675d18ee"
assert os.environ["T105_HASS"] and len(sys.argv) == 2
with socket.socket() as s:
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1",1883))
name = "verify03-" + secrets.token_hex(6)
secret = secrets.token_hex(24)
setup = """
set -eu
umask 077
cat > /tmp/users
mosquitto_passwd -U /tmp/users
chown mosquitto:mosquitto /tmp/users
printf 'listener 1883\nallow_anonymous false\npassword_file /tmp/users\npersistence false\n' >/tmp/lab.conf
chmod 644 /tmp/lab.conf
exec mosquitto -c /tmp/lab.conf
"""
with subprocess.Popen(["docker","run","--rm","-i","--name",name,"-p","127.0.0.1:1883:1883",
                       "--entrypoint","sh",image,"-c",setup],stdin=subprocess.PIPE,
                      stdout=subprocess.DEVNULL,stderr=subprocess.PIPE) as p:
    try:
        p.stdin.write(("lab:"+secret+"\n").encode())
        p.stdin.close()
        for i in range(60):
            time.sleep(.2)
            if p.poll() is not None:
                raise RuntimeError("isolated broker startup failed")
            try:
                with socket.create_connection(("127.0.0.1",1883),timeout=1) as s:
                    s.sendall(b"\x10\x0f\x00\x04MQTT\x04\x02\x00\x0a\x00\x03lab")
                    if s.recv(4)==b"\x20\x02\x00\x05":
                        break
            except OSError:
                pass
        else:
            raise RuntimeError("anonymous refusal not confirmed")
        subprocess.run([sys.executable,sys.argv[1]],check=True,env={**os.environ,"T105_FIXTURE":secret})
    finally:
        subprocess.run(["docker","stop","-t","2",name],capture_output=True)
