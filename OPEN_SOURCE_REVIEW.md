# 오픈소스 검토

검토일: 2026-11-25. 각 저장소의 기본 브랜치 HEAD, GitHub API 라이선스 정보, README/프로젝트 메타데이터, 주요 구현 파일을 확인했습니다. 표의 커밋은 확인 시점의 HEAD SHA입니다. 외부 저장소를 로컬에 설치하거나 패키지를 실행하지 않았으며, 어떤 외부 코드도 이 프로젝트에 복사하거나 번들하지 않았습니다.

## 지정 후보

| 저장소 / 확인 커밋 | 언어 / 라이선스 | 소스에서 확인한 기능 | 선정 결과 |
|---|---|---|---|
| [swolfe2/Markify](https://github.com/swolfe2/Markify/tree/6b6314014e462580265510f0ed9236c9dae20331) `6b6314014e462580265510f0ed9236c9dae20331` | Python / MIT, 외부 런타임 의존성 없음 | `src/win_clipboard.py`는 ctypes로 CF_HTML, CF_UNICODETEXT, CF_TEXT를 읽고 `src/core/html_to_md.py`는 표준 라이브러리 `HTMLParser`로 변환합니다. 클립보드 진단, RTF, 이미지 추출은 해당 어댑터에 없습니다. `src/core/update_checker.py`에는 GitHub Releases API 요청 코드가 있습니다. | 기본 앱 후보로 검토했지만 채택하지 않았습니다. 필요한 클립보드 형식과 데이터 무결성 검사 범위가 부족하고, 외부 업데이트 코드까지 포함하지 않도록 새 어댑터를 구현했습니다. 변환 구조와 작은 의존성 설계를 참고했으며 소스 코드는 재사용하지 않았습니다. |
| [doggy8088/Paste-to-Markdown](https://github.com/doggy8088/Paste-to-Markdown/tree/60e8ebeb661d3603e03be2e5230f62b15cee2e3b) `60e8ebeb661d3603e03be2e5230f62b15cee2e3b` | JavaScript / MIT | `assets/clipboard2markdown.js`, 정적 브라우저 UI, Turndown 및 GFM 표 변환을 확인했습니다. HTML/RTF/텍스트를 웹 Clipboard API에서 가져오며 표·수식·미리보기 기능은 브라우저 코드와 vendor 자산에 의존합니다. | Python/Tkinter 앱의 Windows Clipboard API가 아니며 JS vendor 전체를 포함할 이유가 없어 미채택. 표 머리글 및 HTML 변환을 참고했습니다. |
| [microsoft/markitdown](https://github.com/microsoft/markitdown/tree/ed178952a6672abdfd35b5f9e76a80b6cefc086e) `ed178952a6672abdfd35b5f9e76a80b6cefc086e` | Python / MIT | 공통 파일 변환 인터페이스와 Office/PDF 변환기 구조를 확인했습니다. 기본 패키지는 BeautifulSoup, requests, markdownify, magika 등 의존성을 선언하고, Excel/PDF/Word/PowerPoint는 추가 패키지를 사용합니다. | 파일 경로 변환기이며 Windows 네이티브 클립보드 엔진이 아닙니다. 설치 의존성과 현재 MVP의 범위 때문에 미채택. 호출하지 않았고 LLM·원격 기능도 앱에 포함하지 않았습니다. |
| [github/paste-markdown](https://github.com/github/paste-markdown/tree/02e6a72a5b1b4a7d20cce7d1b64e01d4944e3086) `02e6a72a5b1b4a7d20cce7d1b64e01d4944e3086` | TypeScript / MIT | `src/paste-markdown-table.ts`와 테스트는 Excel/HTML clipboard table을 GFM 표로 변환하는 브라우저 라이브러리입니다. | 셀 순서·빈 셀·머리글 정책을 설계할 때 참고했습니다. 직접 코드나 Node 실행 환경은 사용하지 않았습니다. |
| [mixmark-io/turndown](https://github.com/mixmark-io/turndown/tree/b86e2b18539fa4922acf7001902255e2ce5bf0b9) `b86e2b18539fa4922acf7001902255e2ce5bf0b9` | JavaScript / MIT | HTML DOM 노드에 규칙을 적용하는 HTML→Markdown 변환기, 확장 규칙 및 플러그인 인터페이스를 확인했습니다. | 변환 규칙을 참고했지만 JS 환경을 추가하지 않고 Python `html.parser`로 신규 구현했습니다. |
| [ewilderj/mdconv](https://github.com/ewilderj/mdconv/tree/fa0df6caf10ba6fa71d86f5e645fd86837e082a5) `fa0df6caf10ba6fa71d86f5e645fd86837e082a5` | TypeScript/HTML / MIT | 브라우저 확장과 Raycast 클립보드 어댑터, Word 정규화, 표 헤더 없는 표를 HTML로 유지하는 설정, 이미지 처리 테스트가 있습니다. 핵심 변환은 Turndown 계열을 사용합니다. | 브라우저 확장 권한과 런타임에 결합되어 있어 독립 Python 앱에 미채택. Word/표 회귀 항목만 검토했습니다. |

## 추가 Python 후보

| 저장소 / 확인 커밋 | 라이선스 / 의존성 | 판단 |
|---|---|---|
| [spyoungtech/pyclip](https://github.com/spyoungtech/pyclip/tree/9ec0057f71a4c07bef78d4bf8cdd579e28a4e3f5) `9ec0057f71a4c07bef78d4bf8cdd579e28a4e3f5` | Apache-2.0 / Windows adapter에서 pywin32 사용 | Windows clipboard 접근 방식 후보입니다. 이 개발 환경에 pywin32가 없고, 현재 기본 엔진은 의존성 없이 `ctypes`를 사용하도록 했습니다. 현재 코드는 형식별 페이로드 파서를 제공하지 않습니다. |
| [privet-kitty/python-cf-html](https://github.com/privet-kitty/python-cf-html/tree/0de15366cca2350fb8009d9567deefb3a6e009f8) `0de15366cca2350fb8009d9567deefb3a6e009f8` | MIT / Python 3.10 이상 | CF_HTML의 Start/End Fragment 및 byte offset 처리 전용 라이브러리입니다. 아직 개발 단계이며 런타임 의존성을 추가하지 않기 위해 이 프로젝트는 작은 테스트 가능한 파서를 표준 라이브러리로 작성했습니다. |
| [ashkonf/python-rtf](https://github.com/ashkonf/python-rtf/tree/ad67b7b4201286ef3f43623f2a02ee2691b5e2d2) `ad67b7b4201286ef3f43623f2a02ee2691b5e2d2` | MIT | 단순 RTF 파일을 일반 텍스트로 추출하는 라이브러리입니다. Word 서식, 복잡한 표, 이미지의 구조화된 Markdown 변환기는 아닙니다. 최소 텍스트 대체 처리만 자체 구현했습니다. |

## 선택한 기반

핵심 구현은 Python 3.10 이상 표준 라이브러리(`tkinter`, `ctypes`, `html.parser`, `base64`, `hashlib`, `threading`, `queue`, `pathlib`, `unittest`)로 신규 작성했습니다. Pillow는 CF_DIB/CF_DIBV5를 PNG로 바꾸기 위한 선택 의존성입니다. Windows COM ProgID는 레지스트리에서 확인됐지만 이 Python 환경에 `win32com`은 없고 COM 어댑터도 구현하지 않았습니다.

프로그램 자체에는 HTTP 클라이언트, 업데이트 검사, 자동 다운로드, 분석 LLM 연결이 없습니다. 런타임 의존성은 없습니다. 검토용 저장소의 코드는 복사·수정·번들하지 않아 THIRD_PARTY_NOTICES에 포함된 제3자 실행 코드가 없습니다.
