ARG SUBMISSION_IMAGE=debian:trixie-slim
FROM ${SUBMISSION_IMAGE}
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    ca-certificates openssl python3 python3-dkim python3-aiosmtpd \
 && rm -rf /var/lib/apt/lists/*
ENTRYPOINT ["python3", "/qa/check.py"]
