# Test-only observer; shares a target's network namespace, never its filesystem.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
RUN apk add --no-cache curl tcpdump
