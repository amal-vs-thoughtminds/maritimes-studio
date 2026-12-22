services:
  agent:
    build: .
    image: {{IMAGE}}
    ports:
      - "${PORT:-8080}:8080"
    environment:
{{ENVIRONMENT}}
    volumes:
      - ./data:/srv/data
    restart: unless-stopped
