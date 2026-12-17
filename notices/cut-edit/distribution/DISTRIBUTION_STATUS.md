# 컷 편집 배포 준비

이 문서는 기능 시험 성공과 외부 상업배포 준비를 구분한다. 판매·외부 게시·라이선스 동의는 이번 작업에서 실행하지 않는다.

- 자체 개발: 프로젝트 자료·편집 이력·작업·화면·에이전트 연결과 컷 판단/출력 조정 코드.
- MIT/BSD/Apache 등: faster-whisper, CTranslate2, SpeechBrain, stable-ts-whisperless와 개별 의존 패키지. 원래 저작권·LICENSE/NOTICE를 `notices/cut-edit`에 포함한다. stable-ts 저장소는 2026-05-30 보관 상태이며 채택 버전은2.19.1로 고정했다.
- 모델: Systran의 large-v3 변환본(MIT upstream Whisper)과 SpeechBrain ECAPA 모델(Apache-2.0)을 정확한 revision/해시로 보관한다. 시험용 Qwen 모델·AMI/FLEURS/LibriSpeech 음원은 제품에 포함하지 않는다.
- 영어 반복 경계 확인 모델은 torchaudio2.10 공식 `WAV2VEC2_ASR_BASE_960H`의 MIT 가중치다. 공식 다운로드 원본 SHA256 `488fd4f16de84438ffc945334278c1b9fb9b7159a806c1080b16111a958c945d`,29개 출력 상태 사전 변환본 `ad9e91f29cd40b772c8d441378e51dc938c51a46160757546fcf9cdb3c9c3f57` 및 MIT 원문을 보존한다. HF의 별도 Apache2 변환본이나 비상업 MMS 가중치를 이 모델로 표시하지 않는다. [공식 bundle의 MIT 명시](https://github.com/pytorch/audio/blob/v2.10.0/src/torchaudio/pipelines/_wav2vec2/impl.py#L343).
- NVIDIA: 포함하는 CUDA/cuDNN DLL만 별도 목록/해시로 기록한다. 재배포 허용 파일·SDK 조건·고지와 제품 이용조건 일치 확인이 필요하다. NVIDIA 라이선스를 무조건 허용으로 표현하지 않는다.
- FFmpeg 실행물은 실제 `-L` 출력에서 **7.1 Gyan, GPLv3 이상**이며 `--enable-gpl --enable-version3 --enable-static`을 확인했다. PyAV가 포함한 FFmpeg DLL은 별도 구성이다. **배포한 정확한 버전의 전체 소스·수정사항·빌드 자료와 실제 제공 위치는 외부 배포 전에 준비해야 한다.** 앱 전체 소스 공개가 자동으로 필요하다는 뜻은 아니다. 동적 라이브러리 교체·재링크 조건도 확인한다.
- SoundFile0.13.1의 Python 코드와 별도로, 포함 DLL의 실제 버전은 **libsndfile1.2.2, LGPL2.1**이다. 원문은 `notices/cut-edit/packages/soundfile/_soundfile_data/COPYING`에 포함했다. DLL 및 함께 들어간 코덱의 정확한 소스·빌드 자료·교체/재링크 조건과 소스 제공 위치도 외부 배포 전에 확인한다. SoundFile의 BSD 고지만으로 이 항목을 완료 처리하지 않는다. [해당 버전 공식 COPYING](https://github.com/libsndfile/libsndfile/blob/1.2.2/COPYING).
- 공개 소스 제공 URL은 아직 정해지지 않았다. 이 상태를 상업배포 준비 완료로 표시하지 않는다. 기존 [업스케일 배포 기록](../upscale/DISTRIBUTION_STATUS.md)의 미완료 항목도 유지한다.

정확한 실행물·패키지·모델·DLL 해시는 컷 실행환경의 `cut-runtime-manifest.json`에 기록한다. 런타임 준비 스크립트는 검증한 로컬 자산을 별도 폴더로 복사하며 시작/health에서 다운로드하지 않는다.

공식 근거: [stable-ts MIT](https://github.com/jianfch/stable-ts/blob/main/LICENSE), [CUDA12.8 EULA](https://docs.nvidia.com/cuda/archive/12.8.1/eula/index.html), [cuDNN9.10.2 EULA](https://docs.nvidia.com/deeplearning/cudnn/backend/v9.10.2/reference/eula.html), [FFmpeg 법적 조건](https://ffmpeg.org/legal.html). 실제 cudnn64_9.dll의 파일 버전은9.10.2.21이다. 적용 버전 원문은 고지 폴더의 출처 목록과 함께 보관한다.
