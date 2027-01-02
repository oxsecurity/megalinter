# Python default launcher
python_launcher ?= python$(shell cut -d. -f1,2 .python-version)
python_requirements_dev_file ?= .config/python/dev/requirements.txt
python_requirements_build_file ?= .config/python/wheel-build/requirements.txt

UV = $(shell command -v uv 2> /dev/null)

## —— Python —————————————————————————————————————————————————————————————————————————————————————
.PHONY: python-bootstrap
python-bootstrap: ## Bootstrap python
	$(MAKE) python-venv-init
	$(MAKE) python-venv-upgrade
	$(MAKE) python-venv-editable-install

.PHONY: python-bootstrap-dev
python-bootstrap-dev: ## Bootstrap python for dev env
	$(MAKE) python-venv-requirements-dev
	$(MAKE) python-venv-linters-install

# ===============================================================================================
# .venv
# ===============================================================================================
.PHONY: python-venv-init
python-venv-init: ## Create venv ".venv/" if not exist
ifeq ($(strip $(UV)),)
	if [ ! -d .venv ] ; then
		$(python_launcher) -m venv .venv
	fi
else
	if [ ! -d .venv ] ; then
		$(UV) venv --seed
	fi
endif

.PHONY: python-venv-upgrade
python-venv-upgrade: ## Upgrade venv with pip
ifeq ($(strip $(UV)),)
	@if [ -f .venv/bin/activate ]; then \
		. .venv/bin/activate; \
	elif [ -f .venv/Scripts/activate ]; then \
		. .venv/Scripts/activate; \
	else \
		echo "No venv activation script found! Try command 'make bootstrap'" >&2; \
		exit 1; \
	fi; \
	pip install --upgrade pip
else
	$(UV) pip install --upgrade pip
endif


.PHONY: python-venv-editable-install
python-venv-editable-install: ## Install or upgrade from local project's pyproject.toml
ifeq ($(strip $(UV)),)
	@if [ -f .venv/bin/activate ]; then \
		. .venv/bin/activate; \
	elif [ -f .venv/Scripts/activate ]; then \
		. .venv/Scripts/activate; \
	else \
		echo "No venv activation script found! Try command 'make bootstrap'" >&2; \
		exit 1; \
	fi; \
	pip install --upgrade -e .
else
	$(UV) pip install --upgrade -e .
endif

.PHONY: python-venv-requirements-dev
python-venv-requirements-dev: ## Install or upgrade from $(python_requirements_dev_file)
ifeq ($(strip $(UV)),)
	@if [ -f .venv/bin/activate ]; then \
		. .venv/bin/activate; \
	elif [ -f .venv/Scripts/activate ]; then \
		. .venv/Scripts/activate; \
	else \
		echo "No venv activation script found! Try command 'make bootstrap'" >&2; \
		exit 1; \
	fi; \
	pip install --upgrade --requirement $(python_requirements_dev_file)
else
	$(UV) pip install --upgrade --requirement $(python_requirements_dev_file)
endif

.PHONY: python-venv-linters-install
python-venv-linters-install: ## Install or upgrade linters
ifeq ($(strip $(UV)),)
	@if [ -f .venv/bin/activate ]; then \
		. .venv/bin/activate; \
	elif [ -f .venv/Scripts/activate ]; then \
		. .venv/Scripts/activate; \
	else \
		echo "No venv activation script found! Try command 'make bootstrap'" >&2; \
		exit 1; \
	fi; \
	pip install --upgrade flake8
else
	$(UV) pip install --upgrade flake8
endif

# accept_recent: packages allowed before the end of the 14-day cooldown (security fixes)
.PHONY: python-build-requirements
python-build-requirements: ## Lock with hashes the tools building the wheel, from the build-system requirements of pyproject.toml
	$(python_launcher) -c "import tomllib; print(*tomllib.load(open('pyproject.toml', 'rb'))['build-system']['requires'], sep='\n')" \
		| $(UV) pip compile - --quiet --generate-hashes --universal --python-version 3.12 \
			--exclude-newer "14 days" $(foreach package,hatchling $(accept_recent),--exclude-newer-package $(package)=false) \
			--custom-compile-command "make python-build-requirements" --output-file $(python_requirements_build_file)

.PHONY: python-venv-purge
python-venv-purge: ## Remove venv ".venv/" folder
	rm -rf .venv

# ===============================================================================================
# Utils
# ===============================================================================================
.PHONY: python-purge-cache
python-purge-cache: ## Purge cache to avoid used cached files
	if [ -d .venv ] ; then
		@if [ -f .venv/bin/activate ]; then \
			. .venv/bin/activate; \
		elif [ -f .venv/Scripts/activate ]; then \
			. .venv/Scripts/activate; \
		else \
			echo "No venv activation script found! Try command 'make bootstrap'" >&2; \
			exit 1; \
		fi; \
		pip cache purge
	fi
ifneq ($(strip $(UV)),)
	$(UV) cache clean
endif

.PHONY: python-version
python-version: ## Displays the python version used for the .venv
	@if [ -f .venv/bin/activate ]; then \
		. .venv/bin/activate; \
	elif [ -f .venv/Scripts/activate ]; then \
		. .venv/Scripts/activate; \
	else \
		echo "No venv activation script found! Try command 'make bootstrap'" >&2; \
		exit 1; \
	fi; \
	$(python_launcher) --version

.PHONY: python-flake8
python-flake8: ## Run flake8 linter for python
	@if [ -f .venv/bin/activate ]; then \
		. .venv/bin/activate; \
	elif [ -f .venv/Scripts/activate ]; then \
		. .venv/Scripts/activate; \
	else \
		echo "No venv activation script found! Try command 'make bootstrap'" >&2; \
		exit 1; \
	fi; \
	flake8 --config .config/.flake8

.PHONY: python-pytest
python-pytest: ## Run pytest to test python scripts
	@if [ -f .venv/bin/activate ]; then \
		. .venv/bin/activate; \
	elif [ -f .venv/Scripts/activate ]; then \
		. .venv/Scripts/activate; \
	else \
		echo "No venv activation script found! Try command 'make bootstrap'" >&2; \
		exit 1; \
	fi; \
	cd scripts/
	$(python_launcher) -m pytest
