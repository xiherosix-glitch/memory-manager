# 메모리 관리자 (Memory Manager)

Windows용 가벼운 메모리 관리 앱. **Python 표준 라이브러리만** 사용하며(외부 패키지 없음), Win32 API를 `ctypes`로 직접 호출합니다.

## 다운로드 (일반 사용자)

**[최신 버전 받기 → Releases](https://github.com/xiherosix-glitch/memory-manager/releases/latest)** 에서 `MemoryManager.exe` 를 받아 더블클릭하면 됩니다. 설치나 Python이 필요 없습니다.

> **처음 실행 시 "Windows의 PC 보호" 창이 뜰 수 있어요.**
> 개인이 만든 프로그램이라 코드 서명 인증서가 없어서 나타나는 경고입니다. **추가 정보 → 실행**을 누르면 됩니다.
> 걱정되면 이 저장소의 소스 코드를 직접 확인하거나, 아래 "Python으로 실행" 방법을 쓰세요.

- **Windows 시작 시 자동 실행**: 작업 표시줄의 숫자 아이콘을 오른쪽 클릭 → **Windows 시작 시 자동 실행** 체크
- **완전히 끄기**: 창의 X는 트레이로 숨기기만 합니다. 아이콘 오른쪽 클릭 → **종료**
- **삭제**: 자동 실행을 끄고 `MemoryManager.exe` 를 지우면 끝. 설정 파일(`%APPDATA%\MemoryManager`)도 지우려면 그 폴더를 삭제하세요.

## 기능

- **실시간 현황** — 사용률 · 사용 중 · 사용 가능 · 전체 · 커밋 메모리, 최근 3분 사용률 그래프 (2초마다 갱신)
- **프로세스 목록** — 메모리 사용량 순 정렬, 검색, **앱별로 묶기**(예: `chrome.exe ×27 = 1.9 GB`)
- **메모리 정리** — 프로세스의 작업 집합(working set) 비우기, 선택 항목만 정리, 프로세스 종료
- **자동 정리** — 기준(80/85/90/95%) 이상이 1분 이어지면 실행. 화면 맨 앞에서 쓰는 앱은 제외하고, 15분에 한 번만
- **메모리 부족 알림** — 90% 이상이 지속되면 윈도우 알림으로 많이 쓰는 앱을 알려줌
- **트레이 아이콘** — 작업 표시줄에 사용률 숫자 표시(초록/노랑/빨강), 창을 닫아도 트레이에서 계속 실행
- **미니 위젯** — 항상 위에 떠 있는 작은 사용률 막대. 드래그로 이동, 클릭하면 메인 창
- **관리자 모드** — 시스템 프로세스 접근, 시스템 전체 작업 집합 비우기, 대기 목록(standby list) 비우기

인터넷 연결을 전혀 쓰지 않으며, 어떤 정보도 밖으로 보내지 않습니다.

## Python으로 실행 (개발자)

요구 사항: Windows 10 / 11, Python 3.10 이상 (tkinter 포함 — python.org 설치본에 기본 포함)

```powershell
pythonw memory_manager.py          # 창과 함께 실행
pythonw memory_manager.py --tray   # 트레이에서 숨긴 채로 시작 (시작 프로그램용)
```

또는 `메모리 관리자 실행.bat` 더블클릭.

설정은 `%APPDATA%\MemoryManager\settings.json`에 저장됩니다.

### .exe 직접 빌드

```powershell
powershell -ExecutionPolicy Bypass -File tools\build.ps1
```

`.venv` 에 PyInstaller를 설치하고 `dist\MemoryManager.exe` 를 만듭니다.

## 참고

"메모리 정리"는 프로그램이 당장 쓰지 않는 메모리를 반납시키는 것으로, 효과는 **일시적**입니다. 메모리가 계속 부족하다면 많이 쓰는 앱을 닫거나 RAM을 늘리는 것이 근본적인 해결책입니다.

## 파일 구성

| 파일 | 내용 |
|---|---|
| `memory_manager.py` | 메인 앱 (UI, 메모리/프로세스 API, 자동 정리, 알림, 자동 실행) |
| `tray.py` | 트레이 아이콘 · 윈도우 알림 · 단일 인스턴스 (Win32 `Shell_NotifyIcon`) |
| `app.ico` | 앱 아이콘 (`tools/make_icon.py` 로 생성) |
| `tools/build.ps1` | .exe 빌드 스크립트 (PyInstaller) |
| `메모리 관리자 실행.bat` | 더블클릭 실행용 |

## 라이선스

[MIT License](LICENSE) — 자유롭게 사용·수정·배포할 수 있습니다. 소프트웨어는 "있는 그대로" 제공되며 어떠한 보증도 하지 않습니다.
