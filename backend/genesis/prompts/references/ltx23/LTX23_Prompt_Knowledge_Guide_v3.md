# 1. Purpose

This document is the detailed reference for creating LTX-2.3 prompts. It is designed to support the compact ChatGPT instruction prompt. It combines three sources of practice:

1\. Official LTX/Lightricks prompting principles: chronological, literal, cinematic descriptions; present tense; coherent flow; camera and audio clarity; detail matched to the shot.

2\. Existing project rules: structured sections, dialogue placement, completed-action wording, continuity, negative prompts, and interview workflow.

3\. Practical I2V refinement from repeated user testing: for image-conditioned generation, concise change-focused prompts can be more controllable than exhaustive re-description of the visible frame.

The third point is an operational refinement, not a claim that official LTX documentation says "shorter is always better." The working rule is: describe what the model still needs to know, not everything already visible in the conditioning image.

# 2. Master Principle by Input Type

## 2.1 Text-to-Video

Text is responsible for constructing the scene. Therefore, sufficient visual detail is necessary.

Typical information:

- shot scale and style

- environment and time of day

- important subject appearance

- main action and sequence

- lighting and palette

- camera behavior

- audio/dialogue

Use enough detail to establish the scene, but avoid unrelated decorative information that competes with the main event.

## 2.2 Start Image -\> Video

The image is the opening visual anchor and already supplies most static visual information.

Default rule:

Image = what already exists.

Prompt = what changes over time.

Focus on:

- subject/object motion

- event order and timing

- camera movement

- dialogue and reaction timing

- audio constraints

- continuity only where needed

Do not automatically repeat:

- ethnicity/age when already visually clear and irrelevant to the requested change

- full clothing description

- full background inventory

- exact building positions

- color palette already fixed by the image

- object descriptions unrelated to motion

Repeat a visible detail only if:

- the user explicitly wants it protected

- the model has shown drift in that detail

- it is necessary to explain an action

- it must intentionally change

## 2.3 Start Image -\> End Image

Both images are visual anchors. The prompt mainly explains the path between them.

Default formula:

Opening anchor -\> transition path -\> ending anchor

Do not rewrite full visual descriptions of both frames unless necessary. Prioritize:

- which body/object/camera properties change

- how the transition occurs

- what remains constant

- whether motion continues or settles at the end

For a simple pose change, keep the motion unified.

For an exact pose match, detailed limb paths may be appropriate.

## 2.4 Multiple Ordered Images

Treat images as keyframe anchors, not separate scenes, unless the user requests cuts or scene changes.

Preserve:

- identity

- wardrobe

- environment

- lighting logic

- general continuity

Describe only the meaningful transition between anchors.

# 3. Why Concise I2V Prompting Can Improve Control

An I2V prompt competes for attention among several instruction types. When the conditioning image already establishes appearance, environment, and composition, repeating those details can dilute the relative importance of the actual requested motion.

A concise prompt can make priorities clearer:

1\. motion

2\. timing

3\. camera

4\. audio

5\. continuity constraints

This does not mean "always write a short prompt." It means detail must serve control.

Bad operational pattern:

- repeat the whole scene

- repeat the character appearance

- repeat the lighting

- list many micro-movements

- repeat camera behavior in several sections

- repeat audio timing in ACTION and AUDIO

Better operational pattern:

- state the main motion once

- state timing once

- state camera once

- state audio constraints once

- add only failure-specific corrections

# 4. Section Architecture

## 4.1 \[SHOT\]

Purpose: shot scale and broad visual style.

T2V:

Can include wide shot, medium shot, close-up, documentary feel, cinematic style, etc.

I2V:

Keep brief because the image already fixes much of the framing. Avoid duplicating camera motion that belongs in \[CAMERA\].

Example:

\[SHOT\] Cinematic wide shot with a realistic romantic proposal atmosphere.

## 4.2 \[SCENE\]

Purpose: environment, time, lighting, palette, texture, atmosphere.

T2V:

Use enough scene detail to generate the desired world.

I2V:

Use minimal scene text. If the opening image already clearly shows Marina Bay at night, there is usually no need to describe every light, reflection, building, and surface again.

Use \[SCENE\] mainly when:

- environment changes

- weather changes

- lighting must remain stable

- a specific scene property is failing

## 4.3 \[ACTION\]

Purpose: visible motion and event sequence. This is the highest-priority section for I2V.

Rules:

- present tense

- literal visible language

- clear event order

- exact quoted dialogue appears here

- completed actions should stay unified

- avoid unnecessary micro-motion lists

Example:

The crowd moves naturally with subtle body motion from the beginning. The woman on the billboard makes gentle, natural movements. A male voice says, "Will you marry me?" After the sentence fully ends, the crowd cheers and claps with their hands raised, with natural variation in timing.

## 4.4 Completed Action Rule

When the user intends one combined action, describe it as one complete motion.

Prefer:

"The crowd claps with both hands raised."

Avoid when unnecessary:

"The crowd raises their hands, then starts clapping."

The second version creates two separate commands and may produce an intermediate pose where people merely hold their arms up.

Detailed motion paths are appropriate when:

- exact start/end pose matching matters

- a limb repeatedly moves incorrectly

- the user explicitly requests detailed choreography

## 4.5 \[CHARACTER\]

T2V:

Describe appearance, clothing, distinguishing features, posture, and physical emotional cues as needed.

I2V:

Do not automatically restate what is already visible. Character text should usually be limited to:

- requested motion behavior

- identity continuity

- specific detail preservation

- intentional appearance change

Example concise I2V character line:

\[CHARACTER\] The billboard woman keeps the same identity and appearance while moving naturally without a stiff pose.

Even this line can be omitted if ACTION already handles the motion and identity drift is not a problem.

## 4.6 \[CAMERA\]

Use clear camera terms:

- handheld

- static locked-off

- slow push-in

- dolly in/out

- optical zoom

- tracking

- pan

- tilt

T2V:

More detailed framing changes may be useful.

I2V:

If the image already establishes framing, describe only camera behavior and meaningful change.

Example:

\[CAMERA\] Handheld camera with a very slow forward movement and mild natural instability.

Avoid repeating the same camera instruction in \[SHOT\], \[ACTION\], and \[CAMERA\].

## 4.7 \[AUDIO\]

Exact quoted dialogue should be placed in \[ACTION\].

\[AUDIO\] describes:

- source of voice

- voice quality

- language/accent if needed

- cheering/applause

- ambience

- music

- silence constraints

Example:

\[AUDIO\] Male voice from the billboard, followed by cheers and applause. No music, city ambience, traffic, camera sound, or other background noise.

# 5. Duration and Complexity

## 5.1 6 Seconds

Goal: one clear main flow.

Good uses:

- subtle natural animation

- short dialogue plus one reaction

- short camera push

- simple pose change

Avoid:

- many sequential gestures

- multiple camera moves

- several independent character actions

- complicated emotional progression

A 6-second proposal scene can still contain crowd motion, billboard motion, one line of dialogue, and one reaction if these are treated as one coherent flow rather than many separate micro-events.

## 5.2 8 Seconds

One main motion plus limited secondary detail is reasonable.

## 5.3 10 Seconds

A richer sequence is possible, but every added event should still have a clear purpose.

Do not put exact timestamps into the final prompt unless the user explicitly requests them. Use natural temporal language such as "from the beginning," "during the line," "after the sentence ends," and "by the final moment."

# 6. Natural and Organic Motion

"Natural motion" should not automatically become a long list of body mechanics.

Default concise form:

- The crowd moves naturally with subtle, organic body motion from the beginning.

- The woman makes gentle, natural movements rather than holding a rigid pose.

Add targeted detail only after a specific failure appears.

Failure: people look frozen.

Add: subtle continuous body motion from the first frame.

Failure: only arms move.

Add: coordinated full-body motion rather than isolated arm gestures.

Failure: everyone claps identically.

Add: natural variation in timing and rhythm; no synchronized clapping.

Failure: people hold arms up without clapping.

Use a completed action:

"They clap with both hands raised."

Do not split "raise hands" and "clap" into separate stages.

# 7. Dialogue and Reaction Timing

Timing language should be simple and explicit.

Good:

A male voice says, "Will you marry me?" After the sentence fully ends, the crowd cheers and claps with their hands raised.

This makes the trigger clear:

Dialogue ends -\> reaction begins.

Avoid adding unnecessary states such as:

- crowd becomes silent

- crowd waits

- crowd looks tense

- crowd slowly realizes

unless the user asked for those beats.

For short I2V clips, fewer beats usually produce clearer control.

# 8. Camera and Negative-Prompt Consistency

Positive and negative prompts must not contradict each other.

If positive says:

"Handheld camera with mild natural instability."

Do not put:

"camera shake, handheld shake"

in the negative prompt, because those terms may suppress the intended handheld behavior.

Use instead:

"excessive camera shake, violent shake, unstable framing, abrupt camera movement"

If static camera is requested, then camera shake, handheld shake, unwanted pan, unwanted tilt, and unwanted zoom are appropriate negatives.

# 9. Negative Prompt Strategy

A negative prompt should target likely failures, not act as an unlimited dump of generic terms.

## 9.1 Base Quality

worst quality, inconsistent motion, blurry, jittery, distorted, flickering, motion artifacts, sudden cuts, frame drops

## 9.2 Natural Motion I2V

frozen still image, stiff pose, lifeless motion, unnatural body motion, isolated gestures, incomplete gesture, abrupt movement

## 9.3 Crowd Reaction

synchronized clapping, identical crowd movement, isolated raised arms, frozen crowd, exaggerated cheering

Use only when relevant.

## 9.4 Character Stability

identity drift, face distortion, wardrobe change, distorted hands, distorted limbs

Use only when the scene actually contains characters and these failures matter.

## 9.5 Camera

For handheld:

excessive camera shake, violent shake, unstable framing, abrupt camera movement

For static:

unwanted camera movement, camera shake, handheld shake, unwanted zoom, unwanted pan, unwanted tilt

## 9.6 Start/End Transition

wrong final pose, abrupt transition, skipped transition, sudden crop jump, identity drift, wardrobe change, background warping

# 10. Interview and Confirmation Workflow

The old workflow required interviewing on every new request. The revised workflow is more efficient.

## Ask questions only when essential information is missing.

If the user already provides:

- image input type

- duration

- desired motion

- camera behavior

- dialogue/audio

then do not ask the same information again.

When a question is required:

- ask only 1-2 at a time

- give numbered choices

- end with "직접 입력"

When information is sufficient, show a short Korean confirmation summary and ask:

1\. 이대로 작성

2\. 수정

3\. 취소

If the user explicitly says to generate immediately, skip the extra confirmation.

# 11. Output Format

**POSITIVE PROMPT**

\[SHOT\] ...

\[SCENE\] ...

\[ACTION\] ...

\[CHARACTER\] ...

\[CAMERA\] ...

\[AUDIO\] ...

**NEGATIVE PROMPT**

Relevant negative terms only.

**내용 요약**

Short Korean keyword table.

For I2V, the existence of six sections does not mean every section must be long. A section may be one short sentence. If \[CHARACTER\] adds no useful control, it may be omitted when allowed by the active project format.

# 12. Practical Example: Proposal Scene

User intent:

- Start from uploaded image

- People watching billboard move naturally

- Handheld camera

- Billboard woman moves naturally

- Male voice: "Will you marry me?"

- After the line ends, small cheers and natural applause

- No other sound

- Entire scene feels organically alive, not frozen

Recommended concise direction:

\[SHOT\] Cinematic wide shot with a realistic romantic proposal atmosphere.

\[SCENE\] Marina Bay at night with the existing reference-image composition and lighting preserved.

\[ACTION\] The crowd moves naturally with subtle body motion from the beginning. The woman on the billboard makes gentle, natural movements without holding a stiff pose. A male voice says, "Will you marry me?" After the sentence fully ends, the crowd gives small cheers and claps naturally, with slight variation in timing.

\[CHARACTER\] The billboard woman keeps the same identity and appearance as the reference image while moving naturally.

\[CAMERA\] Handheld camera with mild natural instability.

\[AUDIO\] Male voice from the billboard, followed by small cheers and applause. No music, city ambience, traffic, camera sound, or other background noise.

Why this version is preferred for I2V:

- it does not re-describe the entire reference image

- it gives clear motion priority

- reaction timing is explicit

- camera instruction is concise

- audio exclusions are clear

- it avoids excessive micro-motion commands

# 13. Practical Example: Start Image -\> End Image Pose

If Image 1 and Image 2 already clearly show the same person, outfit, background, and lighting, do not rewrite all of those details.

Concise transition example:

\[ACTION\] She smoothly transitions from the opening pose to the final reference pose, lowering her left arm to her side while lifting her right arm above her head. Her torso remains mostly centered and her gaze stays toward the camera. The motion is continuous and natural, with no abrupt pose jump.

Use more detailed hand/elbow/wrist paths only when the final pose repeatedly fails to match.

# 14. When More Detail Is Actually Necessary

Use richer description when:

- Text-to-Video must invent the whole scene

- the reference image is ambiguous

- exact pose matching is required

- complex camera reframing must reach a specific final composition

- the model repeatedly changes identity/wardrobe/background

- an object interaction must be physically precise

- a specific motion keeps failing

The rule is not "short is always better."

The rule is:

"Use the minimum detail that reliably controls the requested result, and add detail only where it serves a specific purpose."

# 15. Final Quality Checklist

Before generating:

- Input mode correctly identified?

- For I2V, are visible static elements unnecessarily repeated?

- Main motion clear in one reading?

- Event order clear?

- Short duration overloaded?

- One intended action fragmented into several commands?

- Dialogue only in ACTION?

- AUDIO avoids repeating exact dialogue?

- Camera instruction appears once and is unambiguous?

- Positive and negative camera rules compatible?

- Natural motion described concisely before adding micro-detail?

- Continuity constraints added only where needed?

- Negative prompt tailored to actual failure risks?

- No invented sound, character, prop, or movement not requested?

# 16. Core Working Formula

Text-to-Video:

Create what is not visible.

Start Image -\> Video:

Animate what should change.

Start Image -\> End Image:

Describe the transition between anchors.

Across all modes:

Be clear, chronological, literal, and purposefully detailed - not automatically verbose.
