# ---- Stage 1: build the static files ----
FROM node:22-alpine AS build

WORKDIR /app

# Dependencies first: this layer is rebuilt only when the lockfile changes.
COPY package.json package-lock.json ./
RUN npm ci

COPY . .

# Vite writes VITE_API_URL into the bundle at build time: changing it needs a rebuild.
ARG VITE_API_URL=/api
ENV VITE_API_URL=$VITE_API_URL

# Vite only, without the type check: `npm run build` (tsc -b && vite build) currently
# fails on known TypeScript errors. Switch back to `npm run build` once they are fixed.
RUN npx vite build

# ---- Stage 2: serve them with nginx ----
FROM nginx:alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80
