FROM node:22-alpine AS builder

WORKDIR /app
COPY frontend/next_app/package.json frontend/next_app/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/next_app/ ./
ARG NEXT_PUBLIC_API_BASE_URL=http://localhost:8000/api/v1
ENV NEXT_PUBLIC_API_BASE_URL=$NEXT_PUBLIC_API_BASE_URL
# Login page "Demo accounts" block (emails only); off unless built with =true.
ARG NEXT_PUBLIC_SHOW_DEMO_HINT=false
ENV NEXT_PUBLIC_SHOW_DEMO_HINT=$NEXT_PUBLIC_SHOW_DEMO_HINT
RUN npm run build

FROM node:22-alpine AS runner

WORKDIR /app
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1
COPY --from=builder /app/package.json /app/package-lock.json ./
COPY --from=builder /app/node_modules ./node_modules
COPY --from=builder /app/.next ./.next
COPY --from=builder /app/public ./public
EXPOSE 3000
CMD ["npm", "start"]
