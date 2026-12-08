# Plain Alpine: newer Supervisor versions no longer pass BUILD_FROM without a build.yaml.
FROM alpine:3.22
RUN apk add --no-cache python3 iproute2 jq tzdata
COPY run.sh /run.sh
RUN chmod a+x /run.sh
CMD [ "/run.sh" ]
