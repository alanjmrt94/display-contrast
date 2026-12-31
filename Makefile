# Makefile para display-contrast

PACKAGE_NAME = display-contrast
VERSION := $(shell cat VERSION 2>/dev/null || echo 0.5.0)
DEB_VERSION = 2
FULL_VERSION = $(VERSION)-$(DEB_VERSION)

# PPA / firma. Opcional: export SHARED_KEYS=/path/to/local-keys-dir
SHARED_KEYS ?=
DEBSIGN_KEYID ?= 5077A813F9AE818752168EA173140C59FF3EBE5D
LAUNCHPAD_PPA ?= ppa:alanjmrt94/ubuntu-tools

DIST_DIR = dist
DEBIAN_DIR = debian
DESTDIR ?=
PREFIX ?= $(HOME)/.local
PARENT_DIR = ..
AUTOSTART ?= 0

# Series publicables en Launchpad PPA (plucky/questing obsolete para upload).
PPA_SERIES ?= focal jammy noble resolute stonking

.PHONY: help all clean clean-build install uninstall test \
	deb deb-src sign upload ppa-release ppa-series ppa-series-upload \
	load-ppa-env gather-dist check

help:
	@echo "Targets:"
	@echo "  make install [PREFIX=…] [AUTOSTART=1]  — install usuario"
	@echo "  make uninstall [PREFIX=…]"
	@echo "  make check                             — py_compile + --help / --version"
	@echo "  make deb / deb-src / sign              — Debian local"
	@echo "  make ppa-series                        — deb-src+sign por serie (sin dput)"
	@echo "  make upload / ppa-series-upload        — dput (solo con pedido explícito)"

all: check

check:
	python3 -m py_compile display-contrast.py i18n.py display_contrast/*.py
	./display-contrast --help >/dev/null
	UI_LANG=en ./display-contrast --help | grep -q 'Native contrast'
	UI_LANG=es ./display-contrast --help | grep -q 'Contraste / color'
	UI_LANG=en ./display-contrast --lang en --help | grep -q 'Native contrast'
	UI_LANG=es ./display-contrast --lang es --help | grep -q 'Contraste / color'
	./display-contrast --version
	PYTHONPATH=. python3 -m unittest discover -s tests -v
	@chmod +x packaging/debian/restart-running-ui debian/postinst debian/prerm
	bash -n packaging/debian/restart-running-ui
	bash -n debian/postinst
	bash -n debian/prerm
	./packaging/debian/restart-running-ui --dry-run >/dev/null
	man --warnings -E UTF-8 -l man/display-contrast.1 >/dev/null
	man --warnings -E UTF-8 -l man/es/man1/display-contrast.1 >/dev/null

install:
	@chmod +x packaging/ubuntu/install.sh display-contrast display-contrast.py
	@if [ "$(AUTOSTART)" = "1" ]; then \
		bash packaging/ubuntu/install.sh --prefix "$(PREFIX)" --autostart; \
	else \
		bash packaging/ubuntu/install.sh --prefix "$(PREFIX)"; \
	fi

uninstall:
	@chmod +x packaging/ubuntu/install.sh
	bash packaging/ubuntu/install.sh --prefix "$(PREFIX)" --uninstall

# Instalación FHS para dpkg (DESTDIR + PREFIX=/usr)
install-system:
	install -d $(DESTDIR)$(PREFIX)/bin
	install -d $(DESTDIR)$(PREFIX)/share/display-contrast/display_contrast
	install -d $(DESTDIR)$(PREFIX)/share/applications
	install -d $(DESTDIR)$(PREFIX)/share/man/man1
	install -d $(DESTDIR)$(PREFIX)/share/man/es/man1
	install -d $(DESTDIR)$(PREFIX)/share/doc/$(PACKAGE_NAME)
	install -m 755 display-contrast $(DESTDIR)$(PREFIX)/bin/display-contrast
	install -m 644 display-contrast.py $(DESTDIR)$(PREFIX)/share/display-contrast/display-contrast.py
	install -m 644 i18n.py $(DESTDIR)$(PREFIX)/share/display-contrast/i18n.py
	install -m 644 VERSION $(DESTDIR)$(PREFIX)/share/display-contrast/VERSION
	install -m 644 display_contrast/*.py \
		$(DESTDIR)$(PREFIX)/share/display-contrast/display_contrast/
	install -m 755 packaging/debian/restart-running-ui \
		$(DESTDIR)$(PREFIX)/share/display-contrast/restart-running-ui
	install -m 644 packaging/desktop/display-contrast.desktop \
		$(DESTDIR)$(PREFIX)/share/applications/display-contrast.desktop
	install -m 644 man/display-contrast.1 \
		$(DESTDIR)$(PREFIX)/share/man/man1/display-contrast.1
	install -m 644 man/es/man1/display-contrast.1 \
		$(DESTDIR)$(PREFIX)/share/man/es/man1/display-contrast.1
	install -m 644 README.md README-es.md LICENSE CHANGELOG.md CHANGELOG-es.md \
		$(DESTDIR)$(PREFIX)/share/doc/$(PACKAGE_NAME)/

gather-dist:
	@mkdir -p $(DIST_DIR)
	@moved=0; \
	for f in $(PARENT_DIR)/$(PACKAGE_NAME)_$(VERSION)* \
		$(PARENT_DIR)/$(PACKAGE_NAME)-dbgsym_$(VERSION)*; do \
		[ -e "$$f" ] || continue; \
		mv -f "$$f" $(DIST_DIR)/; \
		moved=1; \
	done; \
	if [ "$$moved" -eq 0 ]; then \
		echo "No se encontraron artefactos en $(PARENT_DIR)/$(PACKAGE_NAME)_$(VERSION)*"; \
		exit 1; \
	fi; \
	echo "Artefactos en $(DIST_DIR)/:"; \
	ls -1 $(DIST_DIR)/$(PACKAGE_NAME)_$(VERSION)* 2>/dev/null || true

clean-build:
	rm -rf build
	rm -f *.deb
	rm -f $(PACKAGE_NAME)_*.deb
	rm -f $(PACKAGE_NAME)_*.tar.gz
	rm -f $(PACKAGE_NAME)_*.tar.xz
	rm -f $(PACKAGE_NAME)_*.dsc
	rm -f $(PACKAGE_NAME)_*.changes
	rm -f $(PACKAGE_NAME)_*.build
	rm -f $(PACKAGE_NAME)_*.buildinfo
	rm -f $(PACKAGE_NAME)_*.upload
	rm -f $(PACKAGE_NAME)_*.ddeb
	rm -f $(PARENT_DIR)/$(PACKAGE_NAME)_$(VERSION)*.tar.*
	rm -f $(PARENT_DIR)/$(PACKAGE_NAME)_$(VERSION)*.dsc
	rm -f $(PARENT_DIR)/$(PACKAGE_NAME)_$(VERSION)*.changes
	rm -f $(PARENT_DIR)/$(PACKAGE_NAME)_$(VERSION)*.buildinfo
	rm -f $(PARENT_DIR)/$(PACKAGE_NAME)_$(VERSION)*.upload
	rm -f $(PARENT_DIR)/$(PACKAGE_NAME)_$(VERSION)*.deb
	rm -f $(PARENT_DIR)/$(PACKAGE_NAME)_$(VERSION)*.ddeb
	rm -rf $(DEBIAN_DIR)/$(PACKAGE_NAME) $(DEBIAN_DIR)/.debhelper
	rm -f $(DEBIAN_DIR)/files $(DEBIAN_DIR)/debhelper-build-stamp
	rm -f $(DEBIAN_DIR)/$(PACKAGE_NAME).substvars

clean: clean-build
	rm -rf $(DIST_DIR)
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true

test: check

load-ppa-env:
	@if [ -n "$(SHARED_KEYS)" ] && [ -f "$(SHARED_KEYS)/launchpad/ubuntu-tools.env" ]; then \
		echo "Usando $(SHARED_KEYS)/launchpad/ubuntu-tools.env"; \
	else \
		echo "Aviso: SHARED_KEYS no apunta a ubuntu-tools.env; usando defaults del Makefile"; \
	fi

deb: clean-build load-ppa-env
	@echo "Construyendo paquete binario $(FULL_VERSION)..."
	dpkg-buildpackage -b -us -uc
	@$(MAKE) gather-dist

deb-src: clean-build load-ppa-env
	@echo "Preparando paquete fuente para $(LAUNCHPAD_PPA)..."
	dpkg-buildpackage -S -us -uc
	@$(MAKE) gather-dist

sign: load-ppa-env
	@key="$(DEBSIGN_KEYID)"; \
	if [ -n "$(SHARED_KEYS)" ] && [ -f "$(SHARED_KEYS)/launchpad/ubuntu-tools.env" ]; then \
		set -a; . "$(SHARED_KEYS)/launchpad/ubuntu-tools.env"; set +a; \
		key="$$DEBSIGN_KEYID"; \
	fi; \
	changes="$(DIST_DIR)/$(PACKAGE_NAME)_$(FULL_VERSION)_source.changes"; \
	if [ ! -f "$$changes" ]; then \
		changes="$(DIST_DIR)/$(PACKAGE_NAME)_$(FULL_VERSION)_amd64.changes"; \
	fi; \
	if [ ! -f "$$changes" ]; then \
		echo "No existe .changes en $(DIST_DIR)/ — ejecutá 'make deb-src' o 'make deb' primero."; \
		exit 1; \
	fi; \
	echo "Firmando $$changes con $$key ..."; \
	debsign -k "$$key" "$$changes"

# Subir al PPA — SOLO con pedido explícito del mantenedor
upload: load-ppa-env
	@ppa="$(LAUNCHPAD_PPA)"; \
	if [ -n "$(SHARED_KEYS)" ] && [ -f "$(SHARED_KEYS)/launchpad/ubuntu-tools.env" ]; then \
		set -a; . "$(SHARED_KEYS)/launchpad/ubuntu-tools.env"; set +a; \
		ppa="$$LAUNCHPAD_PPA"; \
	fi; \
	changes="$(DIST_DIR)/$(PACKAGE_NAME)_$(FULL_VERSION)_source.changes"; \
	if [ ! -f "$$changes" ]; then \
		echo "No existe $$changes — ejecutá 'make deb-src' y 'make sign' primero."; \
		exit 1; \
	fi; \
	echo "Subiendo a $$ppa ..."; \
	dput "$$ppa" "$$changes"

ppa-release: deb-src sign upload

# Requiere scripts/ppa-release-series.sh (firma multi-serie; upload solo con UPLOAD=1).
ppa-series:
	@test -f scripts/ppa-release-series.sh || { \
		echo "Falta scripts/ppa-release-series.sh"; \
		exit 1; \
	}
	@chmod +x scripts/ppa-release-series.sh
	@SERIES="$(PPA_SERIES)" VERSION="$(VERSION)" DEB_VERSION="$(DEB_VERSION)" \
		SHARED_KEYS="$(SHARED_KEYS)" ./scripts/ppa-release-series.sh

# SOLO con pedido explícito del mantenedor
ppa-series-upload:
	@test -f scripts/ppa-release-series.sh || { \
		echo "Falta scripts/ppa-release-series.sh"; \
		exit 1; \
	}
	@chmod +x scripts/ppa-release-series.sh
	@SERIES="$(PPA_SERIES)" VERSION="$(VERSION)" DEB_VERSION="$(DEB_VERSION)" \
		SHARED_KEYS="$(SHARED_KEYS)" UPLOAD=1 ./scripts/ppa-release-series.sh
