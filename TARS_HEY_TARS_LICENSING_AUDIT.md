# Hey TARS Licensing Audit

Baseline commit: `8d3bdd4`

This audit records what is verified and what remains unresolved. It is not legal
advice.

## TTS Engines

| Engine | License / Access | Commercial Use | Redistribution | Notes |
| --- | --- | --- | --- | --- |
| Piper (rhasspy/piper) | GPL-3.0-or-later for engine code | Engine is open source | Review required if redistributing engine | Voice models have separate licenses |
| pyttsx3 | Depends on installed system TTS voices | Not established | Not established | Development-only unless each voice is verified |
| edge-tts | Online Microsoft service | Service terms apply | Not suitable as primary source | Requires network and terms review |

## Piper Voice Verification

Piper voice rights come from each voice's training data and the person who
trained it. The Piper project makes no license grant over voice models.

Preferred bases:

| Base | Dataset license | Notes |
| --- | --- | --- |
| nl_BE-rdh-medium | CC0 | Preferred base for commercial-permissive voices |
| en_US-hifi_tts_92-medium | CC BY 4.0 | Attribution required for Hi-Fi TTS |

Commercially documented voices include CC0, public-domain, CC BY, CC BY-SA,
Apache 2.0, and a small number of custom permissions. Each voice's
`MODEL_CARD` must be checked, including its `Training` section, because many
voices are fine-tuned from another voice.

Excluded by default:

- lessac-derived voices
- CC BY-NC voices
- CC BY-NC-SA voices
- voices with research-only or unclear licenses
- voices whose training chain cannot be verified

## Local System Voices

The two pyttsx3 voices observed in this environment are:

- Microsoft David Desktop - English (United States)
- Microsoft Zira Desktop - English (United States)

Their commercial redistribution and synthesis rights are not verified in this
repository. They are therefore marked `UNVERIFIED` and must not be labeled
commercially permissible.

## Negative Corpora

| Corpus | License | Commercial Use | Notes |
| --- | --- | --- | --- |
| ESC-50 | CC BY-NC 3.0 | No, unless permission is obtained | Real environmental audio; non-commercial restriction |
| MUSAN | Commonly CC BY 4.0 | Likely yes, verify current terms | Candidate speech/music/noise source |
| LibriSpeech | Commonly CC BY 4.0 | Likely yes, verify current terms | Candidate speech source |
| Common Voice | Mixed CC0 / CC BY | Verify per subset | Candidate speaker diversity source |
| UrbanSound8K | Verify current terms | Not established here | Candidate urban sound source |
| FSD50K | Mixed licenses | Verify per file | Candidate environmental source |

## Unresolved Items

- No Piper voice model has been downloaded or audited in this repository.
- No commercial-use permission has been obtained for Windows SAPI voices.
- ESC-50 cannot be assumed suitable for commercial TARS distribution.
- License text and attribution requirements must be preserved with any redistributed voice or dataset.
