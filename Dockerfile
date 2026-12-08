# Heimdall: eBPF syscall-count behavior detector (advisory, experimental).
#
# BCC/python3-bpfcc is an apt package tied to the system interpreter, so the
# image is Debian-based and uses a --system-site-packages venv. Training runs
# at build time (deterministic: fixed seeds) so the image is self-contained;
# the SHA-256 pins in artifacts/model_metadata.json are produced fresh here.
#
# Runtime privileges (see HEIMDALL.md): cgroup v2 subtree mounted writable,
# CAP_BPF + CAP_PERFMON (kernel >= 5.8) or CAP_SYS_ADMIN (older), read access
# to /sys/kernel/debug (if your kernel exposes it) and to kernel headers for
# BCC compilation. Do NOT run --privileged unless your kernel has no CAP_BPF/
# CAP_PERFMON split. No network capabilities are required.

FROM debian:bookworm-slim AS build
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 python3-venv python3-pip python3-bpfcc bpfcc-tools \
        linux-libc-dev ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/heimdall
COPY requirements.txt ./
RUN python3 -m venv --system-site-packages .venv \
    && .venv/bin/pip install --upgrade pip \
    && .venv/bin/pip install -r requirements.txt
COPY heimdall ./heimdall
COPY data ./data
COPY eval ./eval
COPY tests ./tests
COPY pyproject.toml setup.sh Dockerfile ./
RUN .venv/bin/pip install --no-deps -e . \
    && .venv/bin/python -m heimdall.train --data data/prepared_dataset.csv --outdir artifacts \
    && .venv/bin/python -m unittest discover -s tests -q

FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 python3-bpfcc linux-libc-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/heimdall
COPY --from=build /opt/heimdall /opt/heimdall
ENV PATH="/opt/heimdall/.venv/bin:$PATH"
# Run as root or with CAP_BPF+CAP_PERFMON + a writable delegated cgroup v2
# subtree; see HEIMDALL.md for the least-privilege matrix. Never use this
# image to block or change a deployment: verdicts are advisory only.
ENTRYPOINT ["heimdall"]
CMD ["--help"]
