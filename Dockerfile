FROM docker.io/nixos/nix:latest

# Habilita flakes e desativa sandboxing interno/seccomp dentro do build em container
RUN mkdir -p /etc/nix \
 && printf '%s\n' \
      'experimental-features = nix-command flakes' \
      'filter-syscalls = false' \
      'sandbox = false' \
      >> /etc/nix/nix.conf

# Camada em cache para o devShell exato definido em src/flake.nix + src/flake.lock
WORKDIR /opt/avr-pqc-flake
COPY src/flake.nix src/flake.lock ./
RUN nix develop /opt/avr-pqc-flake \
      --profile /nix/var/nix/profiles/avr-pqc-dev \
      --command true \
 && nix print-dev-env /opt/avr-pqc-flake > /opt/avr-pqc-env.sh \
 && nix profile add \
      --profile /nix/var/nix/profiles/extra-tools \
      --inputs-from /opt/avr-pqc-flake \
      nixpkgs#chromium \
      nixpkgs#dejavu_fonts \
      nixpkgs#liberation_ttf \
      nixpkgs#git \
      nixpkgs#which \
 && chmod -R a+rX /opt/avr-pqc-flake /opt/avr-pqc-env.sh

# Pré-aquece o cache npm para os slides Marp (docs/Makefile: npm ci)
COPY docs/package.json docs/package-lock.json /tmp/docs-npm/
RUN bash -euo pipefail -c ' \
      set +u; source /opt/avr-pqc-env.sh; set -u; \
      cd /tmp/docs-npm && \
      PUPPETEER_SKIP_DOWNLOAD=true npm ci --cache /opt/npm-cache --no-audit --no-fund && \
      rm -rf /tmp/docs-npm && \
      chmod -R a+rX /opt/npm-cache \
    '

COPY docker/fonts.conf /etc/fonts/fonts.conf
COPY docker/chromium-wrapper.sh /usr/local/bin/chromium
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod 0644 /etc/fonts/fonts.conf \
 && chmod 0755 /usr/local/bin/chromium /usr/local/bin/entrypoint.sh

ENV CHROME_PATH=/usr/local/bin/chromium \
    PUPPETEER_EXECUTABLE_PATH=/usr/local/bin/chromium \
    PUPPETEER_SKIP_DOWNLOAD=true \
    FONTCONFIG_FILE=/etc/fonts/fonts.conf \
    npm_config_cache=/opt/npm-cache \
    npm_config_prefer_offline=true

WORKDIR /work
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["bash"]
