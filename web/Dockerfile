FROM node:24-alpine AS build
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM nginx:1.28-alpine
COPY --from=build /web/dist/ /usr/share/nginx/html/
COPY docs/training-message-examples.md /usr/share/nginx/html/guides/training-message-examples.md
COPY deploy/nginx/public.conf /etc/nginx/nginx.conf
