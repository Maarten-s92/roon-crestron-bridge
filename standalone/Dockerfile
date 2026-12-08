# Standalone image (Linux only: needs host networking for the IP aliases and Crestron discovery).
# Build from the repository root:  docker build -f standalone/Dockerfile -t roon-crestron-bridge .
FROM python:3.12-alpine
RUN apk add --no-cache iproute2
WORKDIR /app
COPY bridge/autonomic_probe.py bridge/roon_client.py standalone/run.sh /app/
RUN chmod a+x /app/run.sh
VOLUME /config
CMD ["/app/run.sh", "/config/bridge.conf"]
