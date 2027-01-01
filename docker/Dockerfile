# Two images: "app" for the API and the worker, which read PDFs, and "ui" for the review
# screen, which only calls the API and is much lighter.

FROM python:3.13-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_ROOT_USER_ACTION=ignore
WORKDIR /app
# The versions the project was measured with: a newer model library could read differently.
COPY docker/constraints.txt /tmp/constraints.txt

FROM base AS app
# PyTorch for the processor by default; docker-compose.gpu.yml asks for the CUDA build. Its
# "2.15.0+cpu" is preferred to the plain 2.15.0 of PyPI, which the other libraries come from.
ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu
RUN pip install torch torchvision -c /tmp/constraints.txt --extra-index-url ${TORCH_INDEX}
# The libraries first, with an empty package: changing the code or the README does not
# install them again.
COPY pyproject.toml ./
RUN mkdir -p src/credit_risk && touch README.md src/credit_risk/__init__.py \
    && pip install -c /tmp/constraints.txt .
ENV HF_HOME=/models
COPY docker/load_models.py /tmp/load_models.py
RUN python /tmp/load_models.py
# Most PDFs name Arial or Times without holding them. Without fonts of the same widths the
# page is drawn differently, and the table model finds other columns (Sanimed: 24 of 38
# figures right instead of 38).
RUN apt-get update && apt-get install -y --no-install-recommends \
    fonts-liberation fonts-liberation-sans-narrow fonts-dejavu-core fontconfig \
    && rm -rf /var/lib/apt/lists/*
# Nothing is fetched from now on: the documents and their reading stay on the machine.
ENV HF_HUB_OFFLINE=1
COPY alembic.ini README.md ./
COPY migrations migrations
COPY src src
RUN pip install --no-deps --force-reinstall . && python -c "import credit_risk.worker, credit_risk.api.main"

FROM base AS ui
RUN pip install -c /tmp/constraints.txt "streamlit[pdf]" pandas httpx pydantic-settings pyyaml
COPY .streamlit .streamlit
COPY pyproject.toml README.md ./
COPY src src
# The import fails the build when the screen starts to need a library missing above.
RUN pip install --no-deps . \
    && python -c "import credit_risk.ui.client, credit_risk.ui.review, credit_risk.ui.design, credit_risk.ui.monitoring"
CMD ["streamlit", "run", "src/credit_risk/ui/app.py", "--server.address=0.0.0.0", "--server.headless=true"]
