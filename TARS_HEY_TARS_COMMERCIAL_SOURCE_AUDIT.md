# Hey TARS Commercial Source Audit

Baseline commit: `d59184a`

This audit records source verification status. It is not legal advice.

## Approval Matrix

| Source | Type | License / Terms | Commercial Use | Redistribution | Status |
| --- | --- | --- | --- | --- | --- |
| Piper engine (rhasspy/piper) | TTS engine | GPL-3.0-or-later | Engine is open source | Engine license applies to code, not voices | UNVERIFIED for voice rights |
| Piper `en_US-joe-medium` | TTS voice | CC0 | Permitted | Permitted | APPROVED |
| Piper `en_US-mike-medium` | TTS voice | CC0 | Permitted | Permitted | APPROVED |
| Piper `en_US-sam-medium` | TTS voice | Apache 2.0 | Permitted | Permitted | APPROVED |
| Piper `en_US-hifi_tts_92-medium` | TTS voice | CC BY 4.0 | Permitted with attribution | Permitted with attribution | APPROVED |
| Piper `en_US-kristin-medium` | TTS voice | Public domain | Permitted | Permitted | APPROVED |
| Piper `en_US-libritts_r-medium` | TTS voice | CC BY 4.0 dataset, fine-tuned from lessac | Not approved | Not approved | REJECTED |
| Piper lessac-derived voices | TTS voices | Research/non-commercial chain | Not permitted | Not permitted | REJECTED |
| Piper hfc female/male | TTS voices | CC BY-NC-SA | Not permitted | Not permitted | REJECTED |
| pyttsx3 / Windows SAPI voices | TTS voices | System voice terms vary | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| edge-tts | Online TTS | Microsoft service terms | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| LibriSpeech | Speech corpus | CC BY 4.0 | Permitted | Permitted | APPROVED |
| MUSAN | Speech/music/noise corpus | CC BY 4.0 | Permitted | Permitted | APPROVED |
| Common Voice | Speech corpus | Mixed CC0 / CC BY | Verify per subset | Verify per subset | APPROVED WITH CONDITIONS |
| FSD50K | Environmental corpus | Mixed licenses | Verify per file | Verify per file | UNVERIFIED |
| UrbanSound8K | Environmental corpus | Terms must be verified | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| ESC-50 | Environmental corpus | CC BY-NC 3.0 | Not permitted for commercial use | Not permitted without permission | REJECTED FOR COMMERCIAL USE |
| WHAM! | Noise corpus | CC BY-NC 4.0 | Not permitted for commercial use | Not permitted without permission | REJECTED FOR COMMERCIAL USE |

## Primary Evidence

- Piper commercial-use documentation: https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/COMMERCIAL_USE.md
- Piper voice licensing documentation: https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md
- Piper voices repository: https://huggingface.co/rhasspy/piper-voices
- `en_US-joe-medium` model card: CC0, dataset https://github.com/OHF-Voice/voice-datasets
- `en_US-mike-medium` model card: CC0, dataset https://github.com/OHF-Voice/voice-datasets
- `en_US-sam-medium` model card: Apache 2.0, dataset https://github.com/Sam-Accenture-Non-Binary-Voice/non-binary-voice-files
- `en_US-hifi_tts_92-medium` model card: CC BY 4.0, dataset https://www.openslr.org/109/
- `en_US-kristin-medium` model card: public domain, dataset https://librivox.org
- `en_US-libritts_r-medium` model card: CC BY 4.0 dataset but fine-tuned from lessac; rejected
- LibriSpeech: https://www.openslr.org/12/
- MUSAN: https://www.openslr.org/17/
- Common Voice: https://commonvoice.mozilla.org/
- ESC-50: https://github.com/karolpiczak/ESC-50

## Notes

- Piper voice rights come from each voice's training data and training chain, not from the Piper engine license.
- A voice is not approved unless every voice in its training chain permits the intended use.
- CC BY and CC BY-SA voices require attribution and, for CC BY-SA, share-alike compliance.
- ESC-50 remains valid for non-commercial experiments but must be isolated from any commercially intended dataset.
## Acquisition Status

- Piper approved voices were downloaded and model cards were verified for:
  - `en_US-joe-medium` (CC0)
  - `en_US-mike-medium` (CC0)
  - `en_US-sam-medium` (Apache 2.0)
  - `en_US-hifi_tts_92-medium` (CC BY 4.0)
  - `en_US-kristin-medium` (public domain)
- `en_US-libritts_r-medium` was downloaded for comparison and rejected because it is
  fine-tuned from lessac.
- LibriSpeech test-clean was downloaded, converted, and validated as a CC BY 4.0
  speech-negative corpus.
- ESC-50 remains available for non-commercial experiments only.
## Acquisition Status

- Piper approved voices were downloaded and model cards were verified for:
  - `en_US-joe-medium` (CC0)
  - `en_US-mike-medium` (CC0)
  - `en_US-sam-medium` (Apache 2.0)
  - `en_US-hifi_tts_92-medium` (CC BY 4.0)
  - `en_US-kristin-medium` (public domain)
- `en_US-libritts_r-medium` was downloaded for comparison and rejected because it is
  fine-tuned from lessac.
- LibriSpeech test-clean was downloaded, converted, and validated as a CC BY 4.0
  speech-negative corpus.
- ESC-50 remains available for non-commercial experiments only.
## Acquisition Status Update

- Acquired 763 MUSAN noise clips from FluidInference/musan.
- Manifest and validation passed.
- Skipped 11 clips for duration or silence quality gates.
- MUSAN noise is CC BY 4.0 / public domain according to the dataset card.
- ESC-50 remains isolated for non-commercial experiments.
