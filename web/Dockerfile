FROM python:3.12-slim AS extension-bundle
WORKDIR /extension
COPY --from=chromium_extension . .
ARG UKRYTIE_WEB_ORIGIN=http://localhost:8080
RUN python build.py --origin "$UKRYTIE_WEB_ORIGIN" --zip /tmp/ukrytie-chromium.zip
FROM node:24-alpine AS build
WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY --from=chromium_extension vault-crypto.js vault-crypto.d.ts master-key.js master-key.d.ts /extension/
COPY . .
RUN npm run build
FROM nginx:stable-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
COPY --from=extension-bundle /tmp/ukrytie-chromium.zip /usr/share/nginx/html/downloads/ukrytie-chromium.zip
