#!/bin/bash
# One static Linux binary in ../bin
cd "$(dirname "$0")" && MSYS_NO_PATHCONV=1 docker run --rm --pull never --memory 1200m -v "$(cygpath -m "$PWD/.." 2>/dev/null || (cd .. && pwd)):/w" -v hm-poc3-go:/go -v hm-poc3-gocache:/root/.cache -w /w/launcher golang:1-alpine sh -c 'go mod tidy 2>/dev/null; go vet ./... && CGO_ENABLED=0 go build -ldflags=-s -o ../bin/hm-exec .'
