# Figure renderer for Pomodoro (TikZ/pgfplots → SVG). Its own service; see docs/self-hosting.md → Figures.
FROM node:22-slim
ENV NODE_ENV=production
WORKDIR /srv
COPY package.json package-lock.json ./
# package-lock.json pins every package with an integrity hash; npm ci refuses anything else.
RUN npm ci --omit=dev --ignore-scripts --no-audit --no-fund && npm cache clean --force
COPY server.js worker.js svg.js ./
# Files can arrive owner-only (e.g. -rw------- on the Mac); make them readable for the non-root user below.
RUN chmod -R a+rX,go-w /srv
USER node
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s \
  CMD node -e "fetch('http://127.0.0.1:'+(process.env.PORT||8080)+'/healthz').then(r=>process.exit(r.ok?0:1),()=>process.exit(1))"
CMD ["node", "server.js"]
