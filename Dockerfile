FROM python:3.11-slim

# TARGETARCH is supplied by BuildKit during multi-arch builds; fall back to amd64 when unset.
ARG TARGETARCH

ARG DEBIAN_FRONTEND=noninteractive
ARG COMPOSER_VERSION=2.8.1
ARG YQ_VERSION=4.44.3

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        git \
        gnupg \
        jq \
        lsb-release \
        unzip \
    && echo "deb https://packages.sury.org/php/ $(lsb_release -sc) main" > /etc/apt/sources.list.d/sury-php.list \
    && curl -sSL https://packages.sury.org/php/apt.gpg | gpg --dearmor -o /etc/apt/trusted.gpg.d/sury-php.gpg \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        php8.2-cli \
        php8.2-zip \
        php8.2-xml \
        php8.2-curl \
        php8.2-gd \
        php8.2-mbstring \
        php8.2-intl \
        php8.3-cli \
        php8.3-zip \
        php8.3-xml \
        php8.3-curl \
        php8.3-gd \
        php8.3-mbstring \
        php8.3-intl \
        php8.4-cli \
        php8.4-zip \
        php8.4-xml \
        php8.4-curl \
        php8.4-gd \
        php8.4-mbstring \
        php8.4-intl \
    && update-alternatives --install /usr/bin/php php /usr/bin/php8.2 82 \
    && update-alternatives --install /usr/bin/php php /usr/bin/php8.3 83 \
    && update-alternatives --install /usr/bin/php php /usr/bin/php8.4 84 \
    && update-alternatives --set php /usr/bin/php8.3 \
    && rm -rf /var/lib/apt/lists/*

RUN curl -sS https://getcomposer.org/installer \
    | php -- \
        --install-dir=/usr/local/bin \
        --filename=composer \
        --version=${COMPOSER_VERSION} \
    && composer --version

# Pin AI helper dependencies for reproducible Docker builds (updated 2025-10-07).
RUN pip install --no-cache-dir \
    pyyaml \
    openai==2.2.0 \
    httpx==0.28.1

RUN set -eux; \
    YQ_ARCH="${TARGETARCH:-amd64}"; \
    case "${YQ_ARCH}" in \
        amd64) YQ_ARCH="amd64" ;; \
        arm64|aarch64) YQ_ARCH="arm64" ;; \
        *) echo "Unsupported TARGETARCH: ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    curl -sSL "https://github.com/mikefarah/yq/releases/download/v${YQ_VERSION}/yq_linux_${YQ_ARCH}" \
        -o /usr/local/bin/yq \
    && chmod +x /usr/local/bin/yq \
    && yq --version

COPY entrypoint.sh /entrypoint.sh
COPY src /workspace/src

WORKDIR /workspace

ENV PATH="/workspace/src:${PATH}"

ENTRYPOINT ["/entrypoint.sh"]
