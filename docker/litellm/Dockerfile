ARG LITELLM_BASE_IMAGE=ghcr.io/berriai/litellm:main-latest
FROM ${LITELLM_BASE_IMAGE}

COPY config/litellm/config.yaml /app/config.yaml
CMD ["--config", "/app/config.yaml", "--host", "0.0.0.0", "--port", "4000"]
