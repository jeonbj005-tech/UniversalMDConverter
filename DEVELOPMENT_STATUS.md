# 개발 현황

기준일: 2026-11-26. 별도 폴더 `UniversalMDConverter/`에 기존 Synology 변환기와 독립된 데스크톱 MVP를 만들었습니다.

## 단계별 진행

| 단계 | 상태 | 결과 |
|---|---|---|
| Phase 0 오픈소스 검토 | 완료 | 지정 저장소 6개와 추가 Python 후보 3개를 코드·README·라이선스·의존성 기준으로 검토했습니다. 채택하거나 복사한 외부 코드는 없습니다. 자세한 SHA와 근거는 `OPEN_SOURCE_REVIEW.md`에 있습니다. |
| Phase 1 환경/클립보드 진단 | 부분 완료 | Python 3.12.10, Tk 8.6, Pillow 13.0 확인. Windows `ctypes` Clipboard API와 실패 Win32 코드 진단을 구현했습니다. COM으로 만든 Word 문서와 Excel 범위를 실제 Ctrl+C로 읽고 HTML·RTF·Unicode 및 표/셀 변환을 확인했습니다. 초기 `OpenClipboard` 오류 5는 이후 재시도에서 해소됐습니다. 한컴 클립보드 시험은 미수행입니다. |
| Phase 2 MVP | 구현 완료 | Tkinter GUI, Ctrl+V, 입력 누적, 선택 항목 이어 붙이기, 항목 이름/순서/삭제/undo, HTML·RTF·텍스트 변환, TSV 행·열 유지, 추출 원문·표·이미지·Markdown 미리보기, Markdown 통합 저장, 보고서 및 일부 이미지 추출을 구현했습니다. 선택적으로 입력 항목 또는 Markdown 제목 계층별 `sections/` 저장과 제목 분할의 청크 목표 글자 수를 지원합니다. |
| Phase 3 고급 변환 | 부분 완료 | Word HTML 제목/목록/링크, HTML/TSV 표, 병합 표 HTML 보존, 빈 HTML에서 RTF/텍스트 fallback, 25M 픽셀 상한이 있는 CF_BITMAP/CF_DIB/PNG 처리, RTF 다중 바이트 코드페이지 escape·`\binN` 바이너리 건너뛰기·숨김 텍스트 제거·잘못된 Unicode escape 대체를 구현했습니다. 각주·수식·차트·COM 문서 파싱은 미구현입니다. |
| Phase 4 무결성 검증 | 부분 완료 | 기술 토큰 개수, 표 셀 누락 및 단순 표 셀 순서, 표별 행·열 수, 이미지 참조를 검사하고 PASS/WARNING/FAIL 보고서를 작성합니다. 입력 클립보드 안에서의 검사이며 전체 원본 문서와의 비교는 아닙니다. |
| Phase 5 대용량/안정성 | 일부 합성 확인 | 합성 Excel 100,000셀 변환을 0.295초, Python 추적 할당 peak 13.9 MiB로 측정했습니다. 클립보드와 주요 파서의 협력적 취소 지점, `.umdc` 세션 스키마 v3 저장·복원과 v1/v2 기본값 마이그레이션을 추가했습니다. 100MB 입력, 1,000개 이미지, 실제 GUI 취소 및 자동 충돌 복구는 측정하지 않았습니다. |
| Phase 6 배포 준비 | 부분 완료 | `run.bat`, 오프라인 실행 경로, 사용자 안내서, 선택 의존성 목록을 제공했습니다. 실행파일 패키징이나 폐쇄망 PC 설치 검증은 하지 않았습니다. |

## 확인한 환경

- 시스템 Python: 3.12.10, Tk 8.6
- 작업 `.venv`: Python 3.12.10, Tk 8.6, Pillow 13.0, BeautifulSoup/lxml 등 일부 선택 패키지가 이미 존재
- 작업 `.venv`에는 `win32clipboard`, `win32com`, `pyperclip`이 없습니다. 패키지를 설치하지 않았습니다.
- Word.Application, Excel.Application, HWPFrame.HwpObject COM ProgID가 Windows 레지스트리에 등록되어 있지만, Python COM 바인딩이 없고 어댑터도 구현하지 않았습니다.
- 네트워크를 사용하는 기능이나 자동 업데이트 코드는 이 앱에 없습니다.

## 현재 모듈

- 신규 작성: `core/clipboard_reader.py`, `clipboard_diagnostics.py`, `cancellation.py`, `format_detector.py`, `document_model.py`, `html_parser.py`, `rtf_parser.py`, `excel_parser.py`, `image_extractor.py`, `table_converter.py`, `section_splitter.py`, `markdown_writer.py`, `validation_engine.py`, 이미지 미리보기, 회전 로그, 세션 저장 모듈, Tkinter UI.
- 오픈소스 재사용: 없음. 변환 알고리즘과 UI는 프로젝트 요구에 맞춰 Python으로 작성했습니다.
- 외부 기본 의존성: 없음. Pillow는 DIB를 PNG로 바꾸는 선택 의존성입니다.

## 제한과 다음 작업

- 더 넓은 실제 자료 시험이 필요합니다. Word/Excel의 COM 대표 문서·셀 범위는 실제 Ctrl+C→reader→converter 검사를 통과했지만, 한컴 자료, 병합 셀, 복합 이미지, PowerPoint/PDF는 아직 확인하지 않았습니다. `OpenClipboard` 오류 5가 초기 시도에서 간헐적으로 발생했으며, reader는 오류 코드를 보여 주도록 보완했습니다.
- 병합 셀의 실제 Office HTML, Excel 셀 범위 주소/연속성, 시트별 저장, 이미지 100개 이상, PDF 다단 읽기 순서는 실자료로 검증해야 합니다.
- 100MB 대용량 클립보드는 현재 파싱 모델이 전체 payload와 HTML 노드를 메모리에 적재하므로 성능 목표를 충족한다고 볼 수 없습니다. 청크 파싱과 작업 재개는 구현되지 않았습니다. 취소는 협력적 체크 지점에서 처리하며 OS 이미지 디코드 및 저장 커밋은 중단하지 않습니다.
- 더 완전한 Markdown 렌더링, Word/HWP COM 보조 변환, 자동 충돌 복구는 다음 개발 단계입니다. 제목 계층 분할과 목표 글자 수 기반 청크 조정, 예외 위치만 기록하는 로컬 로그 회전, 파서 취소와 명시적 세션 저장·복원은 구현했습니다. 표·목록·인용·코드 블록은 구조를 보존해 목표보다 큰 청크로 남을 수 있습니다.
- 실제 Excel 범위 복사에서 CF_BITMAP을 PNG로 읽었고 CF_DIB/CF_DIBV5도 열거했습니다. Excel의 격자 형식이 함께 있을 때는 중복 미리보기 비트맵을 첨부하지 않습니다. Word/한컴의 독립 이미지 및 EMF/WMF 벡터 클립보드는 미검증이며 벡터 형식은 진단만 하고 추출하지 않습니다.
