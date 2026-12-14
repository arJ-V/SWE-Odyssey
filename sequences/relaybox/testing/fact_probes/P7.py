"""P7: Go's net/http canonicalizes header names: a header set as "x-acme-env" is stored as
"X-Acme-Env" on the request and read by the server as "X-Acme-Env" (with the Go 1.22 of the image)."""

import subprocess
import tempfile
from pathlib import Path

from _common import Checks

PROGRAM = r'''
package main

import (
	"fmt"
	"net"
	"net/http"
	"runtime"
)

func main() {
	got := make(chan []string, 1)
	ln, _ := net.Listen("tcp", "127.0.0.1:0")
	go http.Serve(ln, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var names []string
		for name := range r.Header {
			names = append(names, name)
		}
		got <- names
	}))
	req, _ := http.NewRequest("POST", "http://"+ln.Addr().String()+"/", nil)
	req.Header.Set("x-acme-env", "prod")
	for name := range req.Header {
		fmt.Println("client stored:", name)
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		panic(err)
	}
	resp.Body.Close()
	for _, name := range <-got {
		if name != "User-Agent" && name != "Accept-Encoding" && name != "Content-Length" {
			fmt.Println("server read:", name)
		}
	}
	fmt.Println("go:", runtime.Version())
}
'''

c = Checks("P7")
with tempfile.TemporaryDirectory() as tmp:
    (Path(tmp) / "main.go").write_text(PROGRAM)
    done = subprocess.run(["go", "run", "main.go"], cwd=tmp, capture_output=True, text=True, timeout=300,
                          env={**__import__("os").environ, "GOFLAGS": ""})
print(done.stdout.strip())
c.check(done.returncode == 0, f"the program ran ({done.stderr.strip()[-300:]})")
c.check("client stored: X-Acme-Env" in done.stdout, "the request stores the name as X-Acme-Env")
c.check("server read: X-Acme-Env" in done.stdout, "the server reads it as X-Acme-Env")
c.check("go: go1.22" in done.stdout, "Go 1.22")
c.done()
