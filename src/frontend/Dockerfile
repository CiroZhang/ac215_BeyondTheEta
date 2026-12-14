# nginx serves the page and forwards its chat requests to the API.
FROM nginx:alpine

# These defaults work with Compose. Cloud Run can supply different values at startup.
ENV PORT=80 API_UPSTREAM=http://api:8000

COPY index.html helpers.js /usr/share/nginx/html/
COPY default.conf.template /etc/nginx/templates/default.conf.template
