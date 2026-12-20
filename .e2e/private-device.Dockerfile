FROM hashi-e2e-m43-prober
RUN apk add --no-cache bash curl perl lsof \
 && perl -MJSON::PP -MMIME::Base64 -MIO::Socket::INET -MEncode -e 1
