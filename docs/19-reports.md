# 리포트 편집 · 발행 (로드맵 6단계)

## 흐름 (생성과 발행 분리, 자동 발행 OFF)
1. **초안 생성**(editor): 관리자 > 리포트 편집 > `주간 초안 생성` 또는 `보안 리포트 생성`(공개 승인된 보안 권고 선택).
   - 주간: 최근 7일(KST) 승인된 신규 안정판(Kubernetes·Kubespray / 컴포넌트), 같은 기간 공개된 P0~P2 보안 권고, 180일 이내 공개 EOS.
   - 보안: 선택한 권고의 승인 시점 내용, 영향 버전→패치 버전, 대응 권고(문구 편집), 출처.
   - **승인된 데이터만** 쓰므로 모든 사실에 공식 링크가 있고 사람이 한 번 확인한 상태다.
2. **편집**(editor): 제목·토픽·100자평·설명 문단·대응 권고 문구, 표 항목 포함/제외, 블록 순서. 버전·날짜·ID는 잠금(서버가 무시).
   - 저장할 때마다 새 수정본. 다른 사람이 먼저 저장했으면 충돌(409)로 알려 덮어쓰지 않는다. 이전 수정본 `복원` = 새 수정본으로 복사.
   - 100자평 권장 90~110자(공백 포함) 경고, 토픽 제목 없으면 승인 불가.
3. **승인**(publisher 이상): 최신 수정본만.
4. **발행**(publisher 이상): 승인된 수정본 하나로 HTML·Markdown(+ Chromium이 있으면 PDF)을 만들고 회사 정보 수정본을 고정한다. PDF가 **A4 1장을 넘으면 발행 차단**. 같은 리포트를 다시 발행하면 이전 발행은 "정정됨"으로 내려가고 기록은 남는다. `철회` 가능.

## 공개
- `GET /api/v1/public/reports[?kind=]`(아카이브), `/api/v1/public/reports/{slug}`(블록 JSON), `/{slug}/html|md|pdf`(CSP로 스크립트 차단).
- 운영 이미지에는 아직 Chromium이 없어 PDF는 생성되지 않는다(HTML·MD만). 7단계에서 이미지에 추가 예정.

## API
`GET/POST /api/v1/admin/reports`, `GET /api/v1/admin/reports/{id}`, `PATCH .../{id}/draft`, `POST .../{id}/{restore,approve,publish}`, `GET .../{id}/preview.html`, `GET /api/v1/admin/publications`, `POST /api/v1/admin/publications/{id}/withdraw`. DB 0009.

## 주간 자동화 (F01, 2026-12-02)
- CronJob `weekly-draft` 매주 일요일 13:00 KST: 전체 수집(EOS·버전·보안·Kubespray) 후 그 주의 주간 초안을 1회 생성(이미 있으면 건너뜀). 대시보드에 "주간 초안이 만들어졌습니다" 알림.
- 초안만 만든다. 토픽·100자평(또는 AI 제안) 작성 → 승인 → 발행은 사람이 한다(자동 발행 OFF). 18:00 발행 후보 시각은 운영 절차로 둔다.
