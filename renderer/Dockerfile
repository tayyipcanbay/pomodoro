# Figure renderer for Pomodoro (TikZ/pgfplots → SVG). Deploy as its own Cloud Run service; see README.
FROM node:22-slim
ENV NODE_ENV=production
WORKDIR /srv
COPY package.json package-lock.json ./
RUN npm ci --omit=dev --no-audit --no-fund && npm cache clean --force
COPY server.js worker.js svg.js ./
# Files can arrive owner-only (e.g. -rw------- on the Mac); make them readable for the non-root user below.
RUN chmod -R a+rX,go-w /srv
USER node
CMD ["node", "server.js"]
