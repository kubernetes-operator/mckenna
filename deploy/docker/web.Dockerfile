# Makenna web (Next.js) image. Build context = repository root:
#   docker build -f deploy/docker/web.Dockerfile --build-arg MAKENNA_API_ORIGIN=http://api:8000 -t makenna-web:0.3 .
# The API origin is fixed at build time (Next.js rewrites); browsers only talk to this server.
FROM node:22.22.1-trixie-slim AS build
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
ARG MAKENNA_API_ORIGIN=http://api:8000
ENV MAKENNA_API_ORIGIN=${MAKENNA_API_ORIGIN} NEXT_TELEMETRY_DISABLED=1
RUN npx next build && npm prune --omit=dev --no-audit --no-fund

FROM node:22.22.1-trixie-slim
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 TZ=Asia/Seoul
WORKDIR /app
COPY --from=build --chown=node:node /src/package.json ./
COPY --from=build --chown=node:node /src/node_modules ./node_modules
COPY --from=build --chown=node:node /src/.next ./.next
COPY --from=build --chown=node:node /src/next.config.mjs ./
USER node
EXPOSE 3000
HEALTHCHECK --interval=15s --timeout=3s --start-period=15s --retries=5 \
  CMD node -e "fetch('http://127.0.0.1:3000/login').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
CMD ["npx", "next", "start", "-H", "0.0.0.0", "-p", "3000"]
