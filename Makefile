PYTHON ?= python3
BLOOD ?= blood
export PATH := $(HOME)/.blood/bin:$(PATH)

.PHONY: test test-py test-blood build serve samples lint clean

test: test-py test-blood

test-py:
	$(PYTHON) -m unittest discover -s tests -v

test-blood:
	cd sender && $(BLOOD) test

lint:
	cd sender && $(BLOOD) lint

build:
	mkdir -p bin
	cd sender && $(BLOOD) build ppsend.main -o ../bin/ppsend

serve:
	$(PYTHON) -m pplab serve

samples:
	$(PYTHON) examples/make_samples.py

clean:
	rm -rf bin
	rm -f plans/*.pxpl
