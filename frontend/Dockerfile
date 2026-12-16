# Image for the React front end, built in two stages:
# 1. Node builds the static files (HTML, JavaScript, CSS).
# 2. nginx serves them. Node and node_modules are left behind.

FROM node:26-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

# This nginx image runs as a normal user instead of root.
FROM nginxinc/nginx-unprivileged:1.30-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
