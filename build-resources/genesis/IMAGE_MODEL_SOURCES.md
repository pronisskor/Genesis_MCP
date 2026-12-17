# Genesis 이미지 모델 출처

이미지 가중치는 배포 앱에 포함하지 않고 사용자가 설정한 로컬 모델 폴더를 참조한다. 필요한 config/tokenizer의 출처와 고정 revision/hash는 backend의 z-image-turbo/support-manifest.json에 보존한다.

- Z-Image Turbo 원본: https://huggingface.co/Tongyi-MAI/Z-Image-Turbo
- ComfyUI 단일 파일 배포: https://huggingface.co/Comfy-Org/z_image_turbo
- 현재 연결하는 FP8 변환 배포자: https://huggingface.co/drbaph/Z-Image-Turbo-FP8
- 파일: z_image_turbo_fp8_e4m3fn.safetensors
- 확인한 SHA256: 56c06ad6cb80941e8203d3e248a16ad1263499ba870f2c1931aa724fdc7c25d3
- 글자 해석: qwen_3_4b.safetensors, Qwen3-4B
- 이미지 복원: ae.safetensors, 위 Comfy-Org Turbo의 AE 설정

각 원본·변환 모델의 라이선스/고지는 해당 배포자의 LICENSE와 모델카드를 따른다. 모델을 함께 배포하는 경우 이 출처 문서만으로 원본 LICENSE/NOTICE를 대체하지 않는다. 일반 Z-Image base GGUF를 Turbo 가중치로 표시하지 않는다.
