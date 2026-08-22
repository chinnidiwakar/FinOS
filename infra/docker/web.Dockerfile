FROM node:20-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json* ./
RUN npm ci

FROM node:20-alpine AS builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .
# All three vars are read inside next.config.ts's rewrites() (API_URL,
# MCP_OAUTH_URL) or lib/api (NEXT_PUBLIC_API_URL) — rewrites() only runs
# once, at `next build` time, so these must be baked in as build args. A
# compose `environment:` entry alone (runtime-only) has no effect on them —
# same gotcha documented in docs/ctx/deploy.md for API_URL, hit again here
# when MCP_OAUTH_URL was first added as a plain environment: entry and the
# sidecar rewrites 404'd with ECONNREFUSED 127.0.0.1:8010 in prod.
ARG API_URL=http://api:8000
ARG NEXT_PUBLIC_API_URL=http://api:8000
ARG MCP_OAUTH_URL=http://mcp-oauth:8010
# GA4 measurement ID (public identifier, not a secret — it's always visible
# client-side in the page source anyway). Empty default means dev/local
# builds never load the gtag script, so local traffic never pollutes real
# analytics. Read client-side (app/layout.tsx), so same build-time-bake rule
# as NEXT_PUBLIC_API_URL above applies.
ARG NEXT_PUBLIC_GA_MEASUREMENT_ID=""
ENV API_URL=$API_URL
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL
ENV MCP_OAUTH_URL=$MCP_OAUTH_URL
ENV NEXT_PUBLIC_GA_MEASUREMENT_ID=$NEXT_PUBLIC_GA_MEASUREMENT_ID
RUN npm run build

FROM node:20-alpine AS runner
WORKDIR /app
ENV NODE_ENV=production
COPY --from=builder /app/.next ./.next
COPY --from=builder /app/node_modules ./node_modules
COPY --from=builder /app/package.json ./
COPY --from=builder /app/public ./public
EXPOSE 3000
CMD ["npm", "start"]
