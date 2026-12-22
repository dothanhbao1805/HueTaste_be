#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
shared="$(cd ../.. && pwd)/shared"
umask 077

dc() {
    local env_files=(--env-file "$shared/compose.env")
    if [[ -f "$shared/versions.env" ]]; then
        env_files+=(--env-file "$shared/versions.env")
    fi
    sudo docker compose "${env_files[@]}" -f compose.production.yml "$@"
}

case "${1:-}" in
    prepare)
        [[ ! -f "$shared/versions.env" ]] || { echo "CI/CD active. Build with GitHub Actions."; exit 1; }
        test -f ../fe/Dockerfile || { echo "Missing ../fe/Dockerfile"; exit 1; }
        mkdir -p "$shared"
        if [[ ! -e "$shared/compose.env" ]]; then
            python3 - "$shared/compose.env" <<'PY'
import secrets
import sys

with open(sys.argv[1], "x") as out:
    for key in ("DB_PASSWORD", "DB_ROOT_PASSWORD", "JWT_SECRET"):
        print(f"{key}={secrets.token_hex(32)}", file=out)
    print("SITE_ADDRESS=:80\nHTTP_BIND=127.0.0.1:8080\nHTTPS_BIND=127.0.0.1:8443", file=out)
PY
        fi
        if [[ ! -e "$shared/api.env" ]]; then
            cat > "$shared/api.env" <<'ENV'
CORS_ORIGINS=http://localhost:8080
GEMINI_API_KEY=
GROQ_API_KEY=
SERPER_API_KEY=
GOOGLE_CLIENT_ID=
SMTP_HOST=
SMTP_PORT=587
SMTP_USER=
SMTP_PASSWORD=
SMTP_FROM=
ENV
        fi
        chmod 600 "$shared/compose.env" "$shared/api.env"
        dc config -q
        dc build web
        dc build api
        dc up -d --wait db
        dc exec -T db sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysql -u huetaste huetaste -e "SHOW TABLES"'
        dc ps
        ;;
    import)
        dump="$shared/huetaste.sql"
        test -s "$dump" || { echo "Missing or empty $dump"; exit 1; }
        tables=$(dc exec -T db sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysql -N -u huetaste huetaste -e "SHOW TABLES"')
        [[ -z "$tables" ]] || { echo "Database is not empty. Import cancelled."; exit 1; }
        dc exec -T db sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysql --default-character-set=utf8mb4 -u huetaste huetaste' < "$dump"
        dc exec -T db sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysql -u huetaste huetaste -e "SELECT version_num FROM alembic_version"'
        ;;
    start)
        dc up -d --wait db
        dc run --rm --no-deps api alembic upgrade head
        dc up -d --wait
        dc exec -T api alembic current
        dc ps
        ;;
    dc)
        shift
        dc "$@"
        ;;
    *)
        echo "Usage: bash deploy.sh prepare | import | start | dc <compose arguments>"
        exit 2
        ;;
esac
