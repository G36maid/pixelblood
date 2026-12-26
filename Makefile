BLOOD ?= blood
export PATH := $(HOME)/.blood/bin:$(PATH)

.PHONY: test lint build serve clean

test:
	cd blood && $(BLOOD) test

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
