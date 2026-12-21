# Static web app for the AWS layout (build context = repository root; run `npm run build` in web/ first).
FROM nginx:1.27-alpine
COPY web/dist/ /usr/share/nginx/html/
RUN printf 'server { listen 80; root /usr/share/nginx/html; location / { try_files $uri /index.html; } }\n' > /etc/nginx/conf.d/default.conf
