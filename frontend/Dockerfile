# Image for the React front end, built in two stages:
# 1. Node builds the static files (HTML, JavaScript, CSS).
# 2. nginx serves them. Node and node_modules are left behind.

FROM node:26-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

# nginx's official image, which gets nginx's security releases first. (The
# nginxinc/nginx-unprivileged image stopped at 1.30.6, with four critical CVEs.)
# It runs as its own user, 101 (nginx), not root, the way the unprivileged image does:
# no "user" line, the pid file in /tmp (temporary files too, in nginx.conf.template),
# and conf.d writable for the startup script that fills in the template.
FROM nginx:1.30-alpine
# apk upgrade: the security fixes Alpine has released since the image was built.
RUN apk upgrade --no-cache \
    && sed -i -e '/^user /d' -e 's,^pid .*,pid /tmp/nginx.pid;,' /etc/nginx/nginx.conf \
    && rm /etc/nginx/conf.d/default.conf \
    && chown 101:0 /etc/nginx/conf.d
# By number, so Kubernetes can check it isn't root (runAsNonRoot).
USER 101
# The image fills in the template at startup. Only these two variables are filled in,
# so nginx's own $variables are left alone.
ENV API_UPSTREAM=api:8000 \
    NGINX_ENTRYPOINT_LOCAL_RESOLVERS=1 \
    NGINX_ENVSUBST_FILTER="^(API_UPSTREAM|NGINX_LOCAL_RESOLVERS)$"
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
