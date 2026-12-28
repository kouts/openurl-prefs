UPSTREAM ?= ../openurl-reaction
DOCKER ?= docker
export DOCKER

.PHONY: all build
all: build

build:
	sh scripts/build-editor.sh "$(UPSTREAM)"
