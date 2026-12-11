# syntax=docker/dockerfile:1.7
FROM python:3.8-bookworm

# Install system-level dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Clone the repo and checkout at a specific commit
RUN git clone https://github.com/pydantic/pydantic.git /repo
WORKDIR /repo
RUN git checkout b52d877f28d993e454785873d44bd449b76b826d

# Upgrade pip and install build tools (pin setuptools for v1 compat)
RUN --mount=type=cache,target=/root/.cache/pip,sharing=locked \
    pip install --upgrade pip "setuptools<58" wheel

# Install the project in editable mode
RUN --mount=type=cache,target=/root/.cache/pip,sharing=locked \
    pip install -e . || pip install -e ".[all]" 2>/dev/null || true

# Install test dependencies gracefully (old packages may fail to build)
RUN --mount=type=cache,target=/root/.cache/pip,sharing=locked \
    if [ -f tests/requirements.txt ]; then \
        pip install "isort<5" || true; \
        while IFS= read -r dep || [ -n "$dep" ]; do \
            dep=$(echo "$dep" | sed 's/#.*//;s/^[[:space:]]*//;s/[[:space:]]*$//'); \
            [ -z "$dep" ] && continue; \
            pip install "$dep" || true; \
        done < tests/requirements.txt; \
    fi

# Remove --isort from pytest addopts (incompatible with Harbor's newer pytest)
RUN sed -i 's/--isort//g' /repo/setup.cfg 2>/dev/null || true
RUN pip uninstall -y pytest-isort 2>/dev/null || true

# Ensure pytest is installed (fallback for commits without tests/requirements.txt)
RUN python -c "import pytest" 2>/dev/null || pip install pytest
