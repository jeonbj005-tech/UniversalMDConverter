# Universal MD Converter

Windows용 로컬 클립보드 문서 전처리 도구입니다. Word, 한글, Excel, PDF 뷰어, PowerPoint, 웹 브라우저에서 복사한 내용을 반복해서 붙여넣고 하나의 UTF-8 Markdown 문서와 변환 보고서로 저장합니다.

## 실행

Python 3.10 이상과 Tkinter가 필요합니다. 기본 기능은 Python 표준 라이브러리만 사용합니다.

```powershell
cd UniversalMDConverter
.\run.bat
```

또는:

```powershell
python main.py
```

첫 실행 때 패키지를 설치하거나 네트워크를 호출하지 않습니다. `requirements_optional.txt`의 Pillow를 이미 사용할 수 있으면 CF_DIB/CF_DIBV5 이미지도 PNG로 변환합니다. Pillow가 없어도 텍스트, HTML, 표, RTF 대체 추출은 동작합니다. 이 프로젝트를 준비하면서 새 패키지를 설치하지 않았습니다.

## 빠른 작업 순서

1. Word·한글·Excel 등에서 필요한 문서, 시트 또는 범위를 복사합니다.
2. Universal MD Converter에서 `Ctrl+V`를 누릅니다.
3. 다음 Excel 시트나 PDF 페이지를 복사한 뒤 다시 `Ctrl+V`를 눌러 항목을 추가합니다.
4. 항목 이름과 순서를 조정하고 미리보기에서 Markdown 원문을 확인합니다.
5. `전체 변환 및 저장`을 누릅니다.

사용 절차와 현재 지원 범위는 [사용자 안내서](USER_GUIDE.md)를 참고하세요.

## 출력

저장 위치 아래에 문서명 폴더를 만들고 다음 파일을 기록합니다.

```text
Output/
└── Document_Name/
    ├── Document_Name.md
    ├── conversion_report.md
    └── images/
```

GUI에서 `항목별 sections 파일도 저장`을 선택하면 `sections/` 폴더에 시트·페이지·붙여넣기 항목별 Markdown을 만들거나 Markdown 제목마다 분할할 수 있습니다. 두 방식 모두 문서명·원본 항목·자료 유형·원본 형식 메타데이터를 기록하고, 제목 분할은 제목 경로도 유지합니다. 제목 분할은 청크 목표 글자 수를 지정할 수 있으며 표·목록·인용·코드 블록은 구조를 유지하기 위해 목표 크기를 넘을 수 있습니다.

이미지는 클립보드에서 실제로 확보된 항목만 저장합니다. 동일 바이트 이미지는 SHA-256으로 중복 제거하며 Markdown에는 상대 경로를 사용합니다. 파일 이름의 Windows 제한 문자는 안전한 문자로 바꿉니다. 기존 Markdown 파일은 사용자가 교체를 확인한 경우에만 덮어씁니다.

## 개인정보 및 보안

- 입력은 로컬 메모리에서 변환하고 선택한 로컬 폴더에 저장합니다.
- 변환 중 네트워크 요청, 자동 업데이트, LLM 호출, 원격 OCR, URL 다운로드를 수행하지 않습니다.
- 외부 이미지 URL은 다운로드하지 않고 참조만 유지합니다.
- 클립보드는 사용자가 붙여넣기 또는 진단 버튼을 눌렀을 때만 읽습니다.
- 오류 진단 로그는 `%LOCALAPPDATA%\UniversalMDConverter\logs\`에 1 MiB 단위로 현재 로그와 최대 3개 백업을 보관하며, 변환 문서 내용은 기록하지 않습니다.
- 작업 세션은 자동 저장하지 않습니다. 사용자가 `작업 저장…`을 누르면 선택한 로컬 `.umdc` 파일에 입력 데이터와 확보한 이미지가 저장됩니다. 세션 파일은 암호화되지 않으므로 승인된 로컬 위치에 보관하세요.
- 변환은 DRM을 해제하거나 보안 정책을 변경하지 않습니다.
- 원본 문서 파일을 열거나 수정하지 않습니다.

## 구현 및 알려진 제한

현재 동작하는 핵심은 Windows 클립보드 진단, CF_HTML/CF_UNICODETEXT/CF_TEXT/RTF 입력, HTML 제목·목록·링크·표 변환, TSV 누적, 같은 항목에 범위 이어 붙이기, Excel HTML/TSV 표 머리글 선택, 선택된 형식의 이미지 저장, 항목 관리, 통합 및 항목·제목별 Markdown 저장, 클립보드 기반 무결성 보고입니다. 단순 표의 셀 값·순서와 이미지 참조도 검사합니다. 원문·Markdown·표·이미지 미리보기를 제공합니다. 분할 저장의 이미지 경로도 출력 구조에 맞춰 조정합니다. 클립보드 읽기와 주요 파서에는 협력적 취소 지점을 두었고 저장 커밋에 들어가기 전까지 취소할 수 있습니다. 미리보기는 오프라인 Tk 표시로 동작합니다.

RTF만 제공되면 텍스트를 추출하고 글꼴 서식, 그림, 필드, 복잡한 표는 복원하지 않습니다. 병합·중첩·다단계 표는 HTML로 유지합니다. 미리보기는 Tk 텍스트로 지원 구문을 표시하며 전체 Markdown 사양을 구현하지 않습니다. CF_BITMAP은 GDI를 통해 PNG로 바꾸지만 EMF/WMF 등 벡터 형식은 추출하지 않습니다. 파일 자체를 여는 PDF/Office/HWP 파서, COM 보조 엔진, 자동 복구, 100MB 대용량 처리는 아직 구현되지 않았습니다. 붙여넣기 목록은 세션 사이에 자동 복구되지 않으므로 필요하면 `.umdc`로 직접 저장해야 합니다. 취소는 파서의 체크 지점 사이에서 처리되며, native image decoder와 저장 커밋 중에는 중단하지 않습니다. Windows 클립보드 및 실제 Office/Hancom 프로그램 통합은 이 실행에서 확인하지 않았습니다.

클립보드에 노출되지 않은 수식, 계산 결과, 시트 이름, 주석, 각주, 페이지/슬라이드 번호, 이미지 위치 등은 추측해 만들지 않습니다. [개발 현황](DEVELOPMENT_STATUS.md)과 [시험 보고서](TEST_REPORT.md)에 구현·미검증 항목을 구분했습니다.

## 시험

프로젝트 폴더에서:

```powershell
python -m compileall -q .
python -m unittest discover -s tests -v
```

오픈소스 검토는 [OPEN_SOURCE_REVIEW.md](OPEN_SOURCE_REVIEW.md), 라이선스 고지는 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)에 있습니다.
