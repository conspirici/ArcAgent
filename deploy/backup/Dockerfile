# Nightly Postgres backups -> local disk + OCI Object Storage (S3-compatible).
# Same major version as the postgres service, so pg_dump matches the server.
FROM postgres:15-alpine
RUN apk add --no-cache aws-cli tzdata
COPY backup.sh /usr/local/bin/backup.sh
RUN chmod +x /usr/local/bin/backup.sh
ENTRYPOINT ["/usr/local/bin/backup.sh"]
CMD ["schedule"]
