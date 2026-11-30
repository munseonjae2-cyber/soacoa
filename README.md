# NextClick

Windows 창에서 등록한 ‘다음’ 버튼을 찾아 한 번 클릭하는 도구입니다. 앱별로 여러 버튼 이미지를 저장해 다시 사용할 수 있습니다.

## 다운로드

- [NextClick.exe](NextClick.exe?raw=true) · Windows 10·11 x64 실행 파일입니다. Python이나 별도 실행 파일 없이 바로 실행할 수 있습니다.
- [NextClick.html](NextClick.html?raw=true) · 이미지 또는 공유 창에서 버튼을 등록하고 인식 위치를 확인하는 단일 HTML 파일입니다. 브라우저에서 Windows 창을 자동 클릭하려면 EXE의 **브라우저로 열기**를 사용하세요.

## 사용 방법

1. EXE에서 **대상 창 → 창 캡처**를 선택합니다.
2. 미리보기에서 버튼의 글자나 아이콘을 포함해 드래그합니다. 다른 버튼 모양도 같은 방식으로 추가할 수 있습니다.
3. **인식 확인**으로 위치를 확인하고 **자동 클릭**을 누릅니다. 서로 다른 위치에서 일치하면 클릭을 중단합니다.
4. 진행 중에는 **중지** 또는 `Ctrl+Alt+F9`로 취소할 수 있습니다.

최소화한 창은 복원한 뒤 사용하세요. 가려진 창의 캡처와 클릭 지원 여부는 대상 앱에 따라 달라집니다. 등록한 버튼 이미지는 Windows 계정의 `%LOCALAPPDATA%\NextClick\Samples`에 저장됩니다.

## 소스에서 빌드

Linux x86-64에서 Python 3, GCC, PE 링커를 지원하는 GNU binutils가 필요합니다.

```sh
python3 tools/build_nextclick.py
```

빌드 결과는 저장소 루트의 `NextClick.exe`입니다. 빌드할 때 루트의 HTML이 EXE에 포함됩니다.

EXE 초기화, 이미지 인식, 로컬 HTML 연결은 모의 환경에서 확인했습니다. 실제 Windows 앱의 백그라운드 클릭은 검증하지 않았습니다.
