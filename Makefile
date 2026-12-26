BLOOD ?= blood
export PATH := $(HOME)/.blood/bin:$(PATH)

.PHONY: test test-formal test-e2e lint build serve clean

test: build
	cd blood && $(BLOOD) test

test-formal:
	cd blood && $(BLOOD) test --tag formal

test-e2e: build
	cd blood && $(BLOOD) test --tag e2e

lint:
	cd blood && $(BLOOD) lint

build:
	mkdir -p bin
	cd blood && $(BLOOD) build pplab.main -o ../bin/pplab

serve: build
	./bin/pplab serve

clean:
	rm -rf bin
	rm -f plans/*.pxpl
