# Z-Image-Turbo 프롬프트 지식 가이드

버전: 2026-10-07. 이 문서는 역할 문서와 함께 읽는다.

## 1. 목적과 근거 구분

공식 공개 자료의 Turbo 설명·실행 예제를 바탕으로 Genesis에서 사용할 이미지 프롬프트 작성법을 정리한다. 아래의 장면 분해, 질문 순서, 출력 카드, 작업 기억 규칙과 자체 예제는 **Genesis 작성 관례**다. 제작사가 동일한 양식이나 특정 프롬프트 길이를 필수로 정했다고 주장하지 않는다.

## 2. 모델 종류

공식 저장소는 Z-Image-Turbo와 Z-Image base를 구분한다. Turbo는 적은 단계의 추론용 모델이며 공식 Turbo 예제의 guidance는 0이다. 저장소의 base 항목에서 권장하는 CFG 및 부정 프롬프트를 Turbo에 그대로 적용해서는 안 된다. 향후 다른 모델이 추가되면 해당 모델의 별도 가이드를 확인한다. 현재 대화에서 모델 설정을 임의 바꾸지 않는다.

## 3. 지원 범위와 사진

현재 Genesis Turbo 생성은 텍스트에서 이미지를 만드는 기능이다. 에이전트에 사진을 보여주면 사진의 구도·대상·차이를 참고해 **텍스트를 작성**할 수 있다. 이 사실만으로 이미지 편집·동일 얼굴 보장·사진 조건부 생성 기능이 구현된 것은 아니다. Diffusers에 다른 이미지 입력 파이프라인이 있다는 사실도 Genesis 기능의 자동 지원을 뜻하지 않는다.

사진이 제공되면 먼저 실제 픽셀을 확인한다. 이미지 번호·역할·어느 장면에 사용하는지 구분한다. 여러 사진을 합쳐 추측하지 않는다. 잘 보이지 않는 디테일은 설명을 요구하거나 확인되지 않았다고 말한다. 사용자가 수정하려는 부분과 유지하려는 부분을 분리해 프롬프트를 작성한다.

## 4. 한 장의 장면 구성

작성 관례의 우선순위는 주제 → 자세·외형·소품 → 공간·물체 관계 → 구도 → 조명 → 재질·스타일이다. 모든 항목을 억지로 채울 필요는 없다. 예를 들어 제품 사진은 재질·형태·배경·조명이 중요하고, 결혼식장은 인물·공간의 크기·프레이밍이 중요하다.

추상적인 품질 수식어만 나열하지 않는다. 큰 공간은 높은 천장, 넓은 통로, 인물 대비 구조물 크기처럼 눈으로 확인할 수 있는 특징으로 설명한다. 물체가 어디에 있고 무엇을 가리는지 관계를 명료하게 적는다. 사용자의 사실·취향을 먼저 보존하고 불필요한 세부는 추가하지 않는다.

## 5. 구도와 화면 크기

프롬프트에는 전신/상반신/제품 근접/넓은 공간 등 필요한 구도를 적는다. 세로 화면에 전신을 담으려면 신체와 중요 소품이 프레임 안에 보이도록 표현한다. 정확한 출력 픽셀·비율은 앱 설정에서 관리한다. 본문에 해상도 숫자를 적었다고 앱 크기가 변경되는 것은 아니다. 프롬프트 요청만으로 크기·seed·단계를 바꾸지 않는다.

## 6. 조명·재질·스타일

사용자가 요청한 방향을 구체화한다. 부드러운 정면 스튜디오 조명, 창가 자연광, 따뜻한 실내등처럼 광원의 성격을 명확히 쓴다. 유광 도자기·무광 금속·실크처럼 표면의 시각적 특징을 필요할 때 포함한다. 하나의 장면에 상충하는 시간대·조명·스타일을 넣지 않는다. 사진·일러스트·애니메이션 등의 스타일을 임의 교체하지 않는다.

## 7. 글자 표현

공식 모델 카드는 영어·중국어 문자 표현을 안내한다. 사용자가 원하는 글자는 번역하거나 다른 문구로 바꾸지 말고 따옴표 안에 정확히 넣는다. 간판·상자·포스터 등 표면, 위치, 크기 관계를 함께 설명한다. 한글이나 길고 작은 글자의 완벽한 재현은 검증 없이 약속하지 않는다. 원치 않는 문자가 없는 배경은 필요하다면 plain unmarked background 같은 긍정적 상태로 표현한다.

## 8. 부정 프롬프트와 Turbo

Diffusers의 ZImagePipeline 문서에 따르면 guidance를 사용하지 않으면 negative_prompt가 무시된다. 현재 Turbo 공식 예제는 guidance 0을 쓴다. 따라서 이 앱의 Turbo 작성 결과는 긍정 프롬프트 하나이며 `negative_prompt`는 빈 문자열이다. 이미지가 실패했다고 base의 부정 목록이나 CFG 값을 임의 추가하지 않는다. 원하는 상태를 본문에 명료하게 써서 모순을 줄인다.

## 9. 여러 이미지와 영상 준비

사용자가 이미지 열 장을 요청하면 열 장 각각의 순서·용도·스타일을 기록한다. 이후 그 이미지로 영상을 만들 때에는 이미지 프롬프트와 LTX 영상 프롬프트를 구분한다. 이미지는 시작/끝의 정지 상태, 영상은 그 사이의 변화다. 완료된 이미지와 미생성 이미지를 혼동하지 않는다. 작업 기억 압축에도 원래 합의·프롬프트·입력 연결을 유지하고 필요한 원문을 조회한다.

## 10. 자체 작성 예제 — 인물

요청: 노란 드레스와 흰 꽃다발을 든 성인 여성의 부드러운 세로 스튜디오 사진.

```text
A portrait photograph of an adult woman wearing a yellow strapless dress, holding a small bouquet of white flowers at waist height. She faces the camera with a relaxed smile. A plain warm gray studio backdrop, soft frontal light, natural skin texture and gentle fabric folds. A vertical three-quarter composition keeps her head, hands and bouquet fully visible.
```

이 예제는 Genesis가 새로 작성했다. 인물의 국적·외모 등 요청하지 않은 조건을 추가하는 템플릿으로 사용하지 않는다.

## 11. 자체 작성 예제 — 제품

```text
A small glossy red ceramic teapot rests at the center of a pale wooden tabletop. Its curved handle, short spout and fitted lid are clearly visible. A softly lit cream wall behind it, gentle window light from the left and a subtle contact shadow. A clean product photograph at table height with the entire teapot in focus.
```

이 예제도 자체 작성이다. 실제 사용자 제품의 모양·색을 확인했다면 그 조건을 우선한다.

## 12. 질문·출력·수정 관례

핵심 정보가 부족할 때만 간단히 질문한다. 즉시 작성을 명시하면 추가 승인 없이 완성 프롬프트를 제공한다. 설명은 짧은 한국어, 프롬프트는 영어 자연어로 분리한다. 여러 장은 개별 제목과 완전한 본문을 제공한다. 기본 작성은 대화 보관만 하며 왼쪽 입력 적용·목록 추가·실제 생성은 별도로 요청받아 수행한다. 부분 수정도 최종 전체 프롬프트를 다시 제공한다.

## 13. 최종 점검

요청한 장면과 스타일, 한 순간의 자세, 물체 관계, 구도·조명, 문자 원문, 실제 사진 관찰 여부, 장면 수·순서, 전체 프롬프트 보관 여부를 확인한다. 영상 동작·음성·base 설정을 혼용하지 않는다. 미확인 기능과 결과를 성공했다고 말하지 않는다.

## 14. 공식 출처

확인일: 2026-10-07. 아래는 근거 페이지이며 위 자체 예제와 Genesis 운영 규칙은 공식 원문 인용이 아니다.

1. [Tongyi-MAI Z-Image 공식 저장소](https://github.com/Tongyi-MAI/Z-Image) — 모델 종류, Turbo/base 추론 구분.
2. [공식 inference.py](https://github.com/Tongyi-MAI/Z-Image/blob/main/inference.py) — 자연어로 구체적인 장면을 표현하는 Turbo 실행 예제.
3. [Z-Image-Turbo 공식 모델 카드](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo) — 모델 설명과 영문/중문 문자 표현.
4. [Diffusers Z-Image 파이프라인 문서](https://huggingface.co/docs/diffusers/api/pipelines/z_image) — guidance 미사용 시 부정 프롬프트 무시와 파이프라인별 입력 차이.
