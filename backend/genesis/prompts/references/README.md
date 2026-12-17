# Genesis 모델별 프롬프트 가이드

## LTX 2.3 영상

- [역할 문서](ltx23/LTX23_Prompt_Role.md)
- [지식 가이드 v3](ltx23/LTX23_Prompt_Knowledge_Guide_v3.md)

사용자가 제공한 두 문서의 원문을 그대로 복사했다. 원문 일치 근거는 `workspace/verification/model-prompt-guides/LTX_COPY.json`이다. 외부 제공 파일은 실행에 사용하지 않는다.

## Z-Image-Turbo 이미지

- [역할 문서](z_image/ZImage_Prompt_Role.md)
- [지식 가이드](z_image/ZImage_Prompt_Knowledge_Guide.md)

공식 자료를 확인하여 Genesis용으로 작성했다. 공식 확인 사항, 프로젝트 작성 관례, 자체 예제를 문서에서 구분한다. 현재 Turbo 기준이며 일반 Z-Image base와 다르다.

## 앱 연결

`guides.py`가 매 요청 이 폴더의 문서 전체를 읽어 선택한 에이전트 또는 API에 전달한다. 혼합 대화는 두 모델의 문서를 함께 전달하고 실제 작성 종류에 맞는 가이드를 적용한다. 단일 작성은 해당 모델 문서를 전달한다. 문서가 누락되면 오류를 반환하며 과거의 짧은 지시로 대체하지 않는다.

역할/지식 문서 내용과 모델별 작성 규칙을 유지하되, 코드블록 출력은 앱의 별도 복사 카드로 변환한다. LTX 긍정은 `text`, 부정은 `negative_prompt`로 각각 저장한다. 영어 묘사 속 한국어 등 대사는 원문을 유지한다. 실제 기능/설정 범위는 앱 계약을 따르며, 기본 작성만으로 입력·목록·생성을 바꾸지 않는다.

이 폴더는 backend 패키지에 포함된다. 개인 PC 경로나 외부 원본 파일에 의존하지 않는다.
