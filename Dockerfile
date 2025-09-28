FROM python:3.11-slim

ARG DEBIAN_FRONTEND=noninteractive
ARG COMPOSER_VERSION=2.8.1
ARG YQ_VERSION=4.44.3

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        git \
        jq \
        curl \
        ca-certificates \
        php-cli \
        php-zip \
        php-xml \
        php-curl \
        php-gd \
        php-mbstring \
        php-intl \
        unzip \
    && rm -rf /var/lib/apt/lists/*

RUN curl -sS https://getcomposer.org/installer \
    | php -- \
        --install-dir=/usr/local/bin \
        --filename=composer \
        --version=${COMPOSER_VERSION} \
    && composer --version

RUN pip install --no-cache-dir pyyaml

RUN curl -sSL "https://github.com/mikefarah/yq/releases/download/v${YQ_VERSION}/yq_linux_amd64" \
    -o /usr/local/bin/yq \
    && chmod +x /usr/local/bin/yq \
    && yq --version

COPY entrypoint.sh /entrypoint.sh
COPY src /workspace/src

WORKDIR /workspace

ENV PATH="/workspace/src:${PATH}"

ENTRYPOINT ["/entrypoint.sh"]
