# MiniMax H3 reference video

This provider generates video and stereo audio from an ordered set of one to nine reference images.
Images are references, not fixed first or last frames. Refer to each image as <Picture 1>, <Picture 2>, and so on in attachment order.
Write complete scene, subject, action, camera and audio descriptions. Preserve the user's dialogue language and exact quoted words.
Negative prompts are unsupported. The available sampler is Euler. Requested durations are 5–15 seconds at 24 fps; actual frames snap upwards to 17n+5.
The recipe uses 8 steps split into 7 draft steps and 1 refinement step. Video latent upscale_factor is user-selectable from 1 to 4 (default 2); 1 preserves the intermediate size. Audio latents remain connected through both stages.
Use the video request field upscale_factor when the user explicitly changes the generation upscale factor. It is distinct from the separate upscale post-processing operation. Keep the current draft factor unless asked to change it. Old saved requests without this field use 2.
Resolution presets keep their existing 2x baseline and target_mp controls intermediate generation area. Changing upscale_factor keeps that intermediate size and changes the final width/height, each rounded to the nearest multiple of 32 (ties to even). The app preview supplies the exact final size; do not promise an unrounded size. A 512x288 intermediate at 1.5x produces 768x448.
Do not describe references as start/end frames or offer LTX continuation for this provider.

Source: MiniMax H3 official prompting and model documentation, and the preserved user Minimax_H3_final workflow.
