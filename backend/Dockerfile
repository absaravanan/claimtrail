FROM python:3.12

ARG APP_HOME=/home/claimtrail

ENV APP_HOME=${APP_HOME}
ENV APP_BACKEND_DIR=${APP_HOME}/backend

WORKDIR ${APP_BACKEND_DIR}

# Combine all system dependencies into a single layer to reduce build time.
RUN apt-get update && apt-get install -y \
    # psycopg dependencies
    libpq-dev \
    gcc \
    python3-dev \
    # GUI and multimedia dependencies
    xvfb \
    libgtk2.0-0 \
    libxtst6 \
    libxss1 \
    libnss3 \
    libasound2 \
    libfontconfig1 \
    libxrender1 \
    poppler-utils \
    inkscape \
    ffmpeg \
    curl \
    ripgrep \
    && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y nodejs \
    && rm -rf /var/lib/apt/lists/*

# Install uv early for better caching
RUN pip install --no-cache-dir uv

# Set PATH before installing dependencies
ENV PATH="${APP_BACKEND_DIR}/.venv/bin:/usr/local/bin:$PATH"

# Copy only dependency files first for better layer caching
# This layer will only rebuild when dependencies change
COPY pyproject.toml uv.lock ./

# Install Python dependencies using uv
# This expensive operation will be cached unless dependencies change
RUN uv sync --frozen --no-dev

# Now copy the rest of the application code
# Code changes won't invalidate the dependency layer above
COPY . ${APP_BACKEND_DIR}/
