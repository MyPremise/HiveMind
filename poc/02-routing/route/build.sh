#!/bin/bash
# Builds and tests nothing else: one static Linux binary in ../bin
cd "$(dirname "$0")" && MSYS_NO_PATHCONV=1 docker run --rm -v "$(cygpath -m "$PWD/.." 2>/dev/null || (cd .. && pwd)):/w" -v hm-poc2-go:/go -v hm-poc2-gocache:/root/.cache -w /w/route golang:1-alpine sh -c 'go mod tidy 2>/dev/null; go vet ./... && CGO_ENABLED=0 go build -o ../bin/route .'
