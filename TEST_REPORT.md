# 시험 보고서

기준일: 2026-11-26. 실행한 테스트만 기록했습니다. 시험하지 않은 항목은 PASS로 표시하지 않았습니다.

## 자동 시험

실행 명령:

```powershell
..\.venv\Scripts\python.exe -m compileall -q .
..\.venv\Scripts\python.exe -m unittest discover -s tests -v
py -3 -m compileall -q .
py -3 -m unittest discover -s tests -v
py -3 -X dev -m unittest discover -s tests -v
```

결과: Python 3.12.10의 작업 `.venv`와 `run.bat` 기본 `py -3` 경로에서 각각 72개 테스트가 통과했습니다. 개발 모드(`-X dev`)에서도 경고 없이 통과했습니다. 두 실행 경로에서 컴파일 검사를 마쳤고, 숨김 Tk 초기화·붙여넣기 이벤트·세션 설정 로딩 후 컨트롤 상태 복원 smoke test도 통과했습니다.

검증한 항목:

- UTF-8 다국어 CF_HTML의 byte offset과 잘못된 offset의 marker fallback
- 빈 HTML clipboard payload가 있을 때 RTF 우선, 없으면 CF_UNICODETEXT로 fallback
- 한글·영어·러시아어 CF_UNICODETEXT
- Word 스타일 제목, 목록형 요소, 링크, semantic header 표
- 머리글이 없는 표와 병합 셀의 HTML 보존
- 제한된 셀 색상 서식 및 안전하지 않은 CSS 제거
- 스크립트를 코드 블록으로 보존하고 실행하지 않음
- data URL 이미지 저장, SHA-256 중복 처리, 후속 붙여넣기로 이미지 누출 방지
- 외부 URL 이미지를 내려받지 않고 참조만 유지
- RTF CP949/CP932 다중 바이트 escape, 유니코드, 숨김 텍스트, `\binN` 바이너리 payload, 잘못된 Unicode 값 대체와 비텍스트 그룹 건너뛰기
- Excel 텍스트의 선행 0, 빈 셀/행, 16진수, 소수점, 선택형 머리글
- Excel HTML 표에서도 사용자 머리글 설정이 적용되는지 확인
- 기술 토큰 검증 보고서의 원본 범위 한계 표기
- 단순 표 셀의 출력 순서 변경을 FAIL로 탐지, 표별 행·열 크기 기록
- Windows 예약 이름(확장자 포함) 및 대소문자 중복 파일명 처리, 저장 전 이미지/섹션 이름 검증, UTF-8 출력, 덮어쓰기 거부/허용, atomic replace 실패 시 기존 파일 보존·임시 파일 정리
- 로컬 회전 로그 생성
- 항목별 Markdown 파일명 안전성, 이미지 상대경로 재작성, 분할 파일 갱신 및 사용자 파일 보존
- 입력 항목·Markdown 제목 계층 RAG 분할, 문서/입력/유형/형식 메타데이터, 제목 경로, 코드 펜스 경계, 이미지 상대경로
- 목표 글자 수 기반 prose 분할과 제목 경로 보존, 표/목록/인용/코드 구조 보존, v2 세션의 기본 설정 마이그레이션
- CF_BITMAP PNG 인코더, 모의 GDI 추출·자원 해제·픽셀 제한·취소 정리, 클립보드 읽기 분기와 용량 제한, PNG 저장 및 중복 제거
- 실제 `OpenClipboard` 실패 시 Win32 오류 코드를 보존해 진단 메시지에 노출
- `.umdc` 세션의 텍스트·표·이미지·설정 왕복, 비정상 ZIP 경로 거부
- TSV, HTML(script 포함), RTF, RAG 분할·대형 문단 및 문서 조립 작업에서 취소 신호 처리
- 선택 Pillow가 있을 때 CF_DIB→PNG 변환, 25M 픽셀 초과 DIB 사전 거부
- 이어 붙이기용 텍스트/행 개수 결합과 로컬 미리보기 표 파서
- 원문·표 미리보기의 제어 문자 표현 및 대형 표 미리보기 상한
- 래스터 이미지 미리보기 크기 제한 및 SVG 미리보기 거부
- 실제 Word COM 문서에서 저장한 HTML/RTF를 변환기에 넣어 한글 제목, 요구사항 토큰, 2×2 표 셀을 확인
- 실제 Excel COM 통합문서의 HTML 시트 내보내기를 변환기에 넣어 머리글, 선행 0, 16진수, 빈 행 및 4×2 표 크기를 확인
- 실제 Word COM 문서를 Ctrl+C하고 클립보드 reader로 HTML·RTF·Unicode text를 읽어 제목, 한글, 요구사항 토큰, 2×2 표 셀 변환을 확인
- 실제 Excel COM 범위를 Ctrl+C해 Biff/HTML/RTF/Unicode/CF_BITMAP/CF_DIB 형식을 읽고, 표 3×2·선행 0·셀 값을 변환하며 비트맵 미리보기 중복 첨부가 없는지 확인

## 합성 성능 측정

합성 1,000행 × 100열(100,000셀) Excel TSV를 현재 작업 Python 3.12.10에서 변환했습니다.

- 변환 시간: 0.295초
- Markdown 결과: 1,590,033자
- `tracemalloc` Python 할당 peak: 13.9 MiB
- 이 값은 현재 PC와 합성 데이터의 한 번 측정이며 프로세스 RSS나 복잡한 HTML/이미지를 포함하지 않습니다.

## 수행하지 않은 시험

- 사용자가 작성한 실제 Word/Excel 문서 전반의 end-to-end 시험. COM으로 만든 대표 문서와 범위의 Ctrl+C→클립보드 읽기→변환 smoke test는 통과했습니다. 초기 시도에서 `OpenClipboard` 오류 5가 일시적으로 발생했지만 재시도 후 실제 Office 복사 시험이 성공했습니다.
- 한글(Hancom), PowerPoint, PDF에서 복사한 실제 클립보드 데이터와 Hancom 전용 형식, EMF/WMF, 복합 이미지/병합 셀에서 Office CF_HTML·RTF 상호 보완
- 100MB 이상 클립보드, Excel 100개 시트, 1,000 이미지, 문서 1,000페이지
- Word/한글 COM, 수식·주석·각주·차트·그래프 위치 보존
- 오프라인 별도 PC에서 실행 및 저장 권한 오류 복구

## 사용자 실기 시험 절차

1. 대표 문서 복사 전에 원본을 백업하고, 프로그램의 `클립보드 형식…` 진단 화면을 엽니다.
2. Word와 한글에서 제목·목록·일반 표·병합 표·그림이 있는 문서를 각각 `Ctrl+A`, `Ctrl+C`, 프로그램 `Ctrl+V`로 입력합니다.
3. Excel은 시트마다 복사해 붙여넣고 선행 0, 빈 칸, 줄바꿈, 병합 셀을 확인합니다. 필요하면 항목 제목을 실제 시트명으로 변경합니다.
4. 입력 전후 클립보드 형식 목록, Markdown 원문, 변환 보고서의 토큰·셀·단순 표 셀 순서·이미지 경고를 비교합니다.
5. 결과 폴더의 Markdown과 상대 이미지 파일을 로컬 Markdown 뷰어에서 확인합니다.

클립보드가 제공하지 않은 원본 정보는 Markdown 또는 시험 절차만으로 판정할 수 없습니다. 이 경우 보고서의 WARNING을 유지하고 수동으로 확인합니다.
