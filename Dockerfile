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

RUN curl -fsSLo /tmp/composer-setup.php https://getcomposer.org/installer \
    && curl -fsSLo /tmp/composer-setup.sig https://composer.github.io/installer.sig \
    && php -r "if (hash_file('sha384', '/tmp/composer-setup.php') !== trim(file_get_contents('/tmp/composer-setup.sig'))) {fwrite(STDERR, 'Invalid Composer installer signature'.PHP_EOL); exit(1);} " \
    && php /tmp/composer-setup.php \
        --install-dir=/usr/local/bin \
        --filename=composer \
        --version=${COMPOSER_VERSION} \
    && rm -f /tmp/composer-setup.php /tmp/composer-setup.sig \
    && composer --version

# Pin AI helper dependencies for reproducible Docker builds (updated 2025-10-07).
RUN pip install --no-cache-dir \
    pyyaml==6.0.2 \
    jsonschema==4.23.0 \
    openai==2.2.0 \
    httpx==0.28.1

RUN set -eux; \
    YQ_ARCH="${TARGETARCH:-amd64}"; \
    case "${YQ_ARCH}" in \
        amd64) YQ_ARCH="amd64" ;; \
        arm64|aarch64) YQ_ARCH="arm64" ;; \
        *) echo "Unsupported TARGETARCH: ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    YQ_BIN="yq_linux_${YQ_ARCH}"; \
    curl -fsSLo "/tmp/${YQ_BIN}" "https://github.com/mikefarah/yq/releases/download/v${YQ_VERSION}/${YQ_BIN}" \
    && curl -fsSLo /tmp/yq_checksums "https://github.com/mikefarah/yq/releases/download/v${YQ_VERSION}/checksums" \
    && curl -fsSLo /tmp/yq_checksums_hashes_order "https://github.com/mikefarah/yq/releases/download/v${YQ_VERSION}/checksums_hashes_order" \
    && sha256_col="$(awk '$1=="SHA-256"{print NR+1; exit}' /tmp/yq_checksums_hashes_order)" \
    && test -n "${sha256_col}" \
    && awk -v file="${YQ_BIN}" -v col="${sha256_col}" -v path="/tmp/${YQ_BIN}" '$1==file{print $col "  " path; found=1} END{exit found ? 0 : 1}' /tmp/yq_checksums | sha256sum -c - \
    && install -m 0755 "/tmp/${YQ_BIN}" /usr/local/bin/yq \
    && rm -f "/tmp/${YQ_BIN}" /tmp/yq_checksums /tmp/yq_checksums_hashes_order \
    && yq --version

COPY entrypoint.sh /entrypoint.sh
COPY src /workspace/src
COPY schemas /workspace/schemas

WORKDIR /workspace

ENV PATH="/workspace/src:${PATH}"

ENTRYPOINT ["/entrypoint.sh"]
