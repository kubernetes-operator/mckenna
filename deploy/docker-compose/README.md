# 로컬 개발 환경

> 다른 서버에 전체(DB+API+웹)를 컨테이너로 배포하려면 `compose.app.yaml` — `docs/14-deploy.md` 참고.
> 이 문서의 `compose.yaml`은 개발용 DB/Redis만 띄운다.

PostgreSQL 17과 Redis 8.2만 Docker Compose로 띄우고, API와 웹은 로컬 프로세스로 실행한다.
포트는 모두 `127.0.0.1`에만 열린다. 이 파일들에는 비밀번호 등 자격 증명 값이 없다.

## 1. 인프라 기동
```bash
cd /ai/mckenna/deploy/docker-compose
export POSTGRES_PASSWORD='<직접 정한 로컬 전용 값>'   # 또는 직접 만든 비추적 env 파일 사용
docker compose up -d --wait
```
포트 충돌 시 `POSTGRES_PORT=55432 REDIS_PORT=56379 docker compose up -d --wait`.

## 2. DB 마이그레이션
```bash
cd /ai/mckenna
export DATABASE_URL="postgresql+psycopg://makenna:${POSTGRES_PASSWORD}@127.0.0.1:${POSTGRES_PORT:-5432}/makenna"
.venv/bin/alembic upgrade head
```

## 3. API / 웹 실행
```bash
cd /ai/mckenna
.venv/bin/uvicorn makenna.api.app:create_app --factory --app-dir backend --host 127.0.0.1 --port 8000

cd /ai/mckenna/frontend
MAKENNA_API_ORIGIN=http://127.0.0.1:8000 npm run build   # API 주소는 build 시점에 고정됨
npm start -- -H 127.0.0.1 -p 3000
```

## 4. 정리
```bash
docker compose down        # 데이터 유지
docker compose down -v     # 로컬 DB 데이터까지 삭제(되돌릴 수 없음)
```

메일은 기본 `mock` 전송이며 이 구성으로는 실제 메일이 나가지 않는다.
