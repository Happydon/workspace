FROM alpine:3.20
RUN apk add --no-cache openssh-client netcat-openbsd
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh
EXPOSE 1080
HEALTHCHECK --interval=5s --timeout=4s --start-period=45s --retries=30 CMD nc -z 127.0.0.1 1080 || exit 1
ENTRYPOINT ["/bin/sh","/entrypoint.sh"]
