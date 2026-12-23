package main

import (
	"bufio"
	"encoding/json"
	"os"
	"time"
)

// Reads {"cmd","cwd"} per line, writes {"place","why","us"} per line.
func main() {
	in := bufio.NewScanner(os.Stdin)
	in.Buffer(nil, 64<<20)
	out := json.NewEncoder(os.Stdout)
	for in.Scan() {
		var q struct{ Cmd, Cwd string }
		if err := json.Unmarshal(in.Bytes(), &q); err != nil {
			panic(err)
		}
		t := time.Now()
		place, why := Route(q.Cmd, q.Cwd, []string{"vm1", "vm2"})
		out.Encode(map[string]any{"place": place, "why": why, "us": time.Since(t).Microseconds()})
	}
}
