# KhataBridge standalone OCR experiment results

## Scope and status

This note records the findings from Stages 4.2.3.2, 4.2.3.3, and 4.2.3.4. They were standalone experiments using a synthetic receipt and local OCR tools. Their scripts and generated images, raw OCR outputs, and benchmark artifacts remain outside this repository; this document summarizes the results without copying those artifacts.

**These experiments do not implement production image OCR.** The backend still has no integrated image OCR engine, preprocessing pipeline, scanned-PDF OCR path, transaction extraction, or confidence acceptance policy. The experiments also do not demonstrate handwriting recognition, automatic deskewing, or accuracy on real-world receipts.

## Environment

The verified local environment used:

- Windows 11 x64 and CPython 3.12.5
- Pillow 13.0.0
- pytesseract 0.3.13
- Tesseract 5.5.5 with Leptonica 1.87.0
- Tesseract language data `eng` and `osd`; OCR runs used English (`eng`)

No network service or external API was used. The experiment used the existing local installation and a process-scoped executable path; it did not permanently modify system environment variables or install new dependencies.

## Stage 4.2.3.2: plain-text recognition

Pillow generated a clean synthetic receipt, then reopened it for `pytesseract.image_to_string(..., lang="eng")`. Tesseract returned all expected lines and monetary strings:

```text
ABC GENERAL STORE

Rice: 250.00
Sugar: 80.00
Milk: 60.00
Total: 390.00
```

All five expected lines and all four amounts were recognized exactly. The first plain-text OCR call took 0.994 seconds. This result only measures a large, clean, computer-generated image.

## Stage 4.2.3.3: confidence precision

The investigation compared `pytesseract.Output.DICT` with `pytesseract.Output.STRING` for the same receipt. In pytesseract 0.3.13, `file_to_dict()` converts non-text TSV cells using:

```python
val = int(float(row[i]))
```

That truncates fractional confidence values: for example, TSV `96.826904` becomes dictionary value `96`. The receipt’s 11 word-level TSV confidence values were fractional, while every corresponding dictionary value was the integer `96`. Once truncated, the fractional digits cannot be recovered from the dictionary.

The precision-preserving experiment therefore used raw TSV output and parsed it with Python’s standard-library CSV parser, tab delimiter, and `QUOTE_NONE`, so quotation marks in recognized text remain literal. It passed each original confidence string directly to `Decimal`, without a float or integer intermediate. Hierarchy identifiers and bounding-box coordinates were parsed separately as integers. Raw TSV and recognized text were retained unchanged.

For the clean receipt, the 11 scores ranged from 96.284538 to 96.973022. Their mean was 96.6063953636…; the median was 96.702446; and the normalized mean was 0.9660639536…. The expected amount scores were:

| Amount | Word confidence |
|---|---:|
| 250.00 | 96.284538 |
| 80.00 | 96.822632 |
| 60.00 | 96.702446 |
| 390.00 | 96.754425 |

The aggregation excluded structural rows, empty text, and unscored `-1` values. It retained valid zero scores and returned `None` when there were no valid scores. The aggregate is an **experimental heuristic, not a calibrated probability of correctness**. A high mean can hide a low-confidence individual amount, so amount confidence was also inspected separately.

## Stage 4.2.3.4: preprocessing benchmark

### Method

The original receipt was hashed before and after the experiment and was not changed. Seven degraded copies were generated from it. Transform parameters and the fixed random seed were recorded in the external experiment manifest and benchmark metadata.

| Degraded sample | Parameters |
|---|---|
| Low contrast | Pillow contrast factor 0.25 |
| Reduced brightness | Brightness factor 0.55 |
| Gaussian blur | Radius 2.0 pixels |
| Deterministic noise | Uniform per-channel noise ±30; seed `20261208` |
| Rotation | +5° counter-clockwise; bicubic resampling; expanded canvas |
| Reduced resolution | Scale 0.35; 420 × 227 pixels; Lanczos resampling |
| JPEG compression | Quality 15; subsampling 2; optimization disabled |

The implemented Pillow-only experiment functions were grayscale conversion, automatic contrast, contrast enhancement, fixed-threshold binarization (threshold 160), 3 × 3 median filtering, unsharp masking, and resizing. A controlled rotation correction applied the known inverse angle of −5°. This was **known-angle correction only**, not automatic skew detection. Individual operations and a limited set of combined pipelines were applied to relevant samples.

For each configuration, OCR used English and the same default Tesseract configuration. The benchmark recorded raw `image_to_string()` output and raw `image_to_data(..., Output.STRING)` TSV separately. Confidence fields were parsed as `Decimal`. Each run’s OCR duration is the sum of those two OCR calls; total duration is preprocessing plus both OCR calls. Image saving and evaluation are not included in those timings.

Evaluation normalized whitespace only by collapsing runs of whitespace and trimming the ends. It did not change case, punctuation, decimal points, or digits. Character Error Rate (CER) and Word Error Rate (WER) use Levenshtein edit distance divided by the reference character or word count; lower is better. Empty OCR against this non-empty reference produces an error rate of 1.0. Monetary recognition was evaluated separately using exact numeric tokens and counts, so duplicate values are not silently deduplicated. Confidence means and minima cover scored word rows only; unavailable values are `None`.

### Results from all 34 runs

“Amounts” is the number of four expected values recognized exactly. All runs had no unexpected numeric tokens. The only missing values occurred for reduced-brightness fixed-threshold binarization, as shown below. Confidence is shown to four decimal places in this summary; raw TSV files retained the original precision outside the repository.

| Run | Input | Technique | CER | WER | Words | Expected amounts | Missing expected amounts | Mean / minimum confidence (0–100) | Preprocess / OCR / total (s) |
|---:|---|---|---:|---:|---:|---:|---|---:|---:|
| 1 | `original_clean` | `none` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.6064 / 96.2845 | 0.0000 / 1.303 / 1.303 |
| 2 | `low_contrast` | `none` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.4379 / 95.8595 | 0.0000 / 1.270 / 1.270 |
| 3 | `low_contrast` | `grayscale` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.4379 / 95.8595 | 0.0023 / 1.060 / 1.063 |
| 4 | `low_contrast` | `automatic_contrast` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.4607 / 95.7049 | 0.0084 / 1.181 / 1.189 |
| 5 | `low_contrast` | `contrast_enhancement_2x` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.4412 / 95.6675 | 0.0217 / 1.082 / 1.103 |
| 6 | `low_contrast` | `autocontrast_then_threshold` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.2440 / 94.9949 | 0.0103 / 0.986 / 0.997 |
| 7 | `reduced_brightness` | `none` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.5065 / 95.6349 | 0.0000 / 1.074 / 1.074 |
| 8 | `reduced_brightness` | `grayscale` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.5065 / 95.6349 | 0.0023 / 1.157 / 1.159 |
| 9 | `reduced_brightness` | `automatic_contrast` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.4125 / 95.1942 | 0.0119 / 0.992 / 1.004 |
| 10 | `reduced_brightness` | `fixed_threshold_160` | 1.0000 | 1.0000 | 0 | 0/4 | 250.00, 80.00, 60.00, 390.00 | None / None | 0.0043 / 0.379 / 0.383 |
| 11 | `reduced_brightness` | `grayscale_then_autocontrast_threshold` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.2677 / 95.2397 | 0.0114 / 0.952 / 0.963 |
| 12 | `gaussian_blur` | `none` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.5250 / 95.9035 | 0.0000 / 1.038 / 1.038 |
| 13 | `gaussian_blur` | `grayscale` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.5250 / 95.9035 | 0.0028 / 0.950 / 0.952 |
| 14 | `gaussian_blur` | `median_filter_3` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.2854 / 94.8583 | 0.0436 / 0.929 / 0.972 |
| 15 | `gaussian_blur` | `unsharp_mask` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.1977 / 94.8002 | 0.0242 / 1.037 / 1.062 |
| 16 | `gaussian_blur` | `autocontrast_then_unsharp` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.1318 / 95.3118 | 0.0392 / 1.114 / 1.154 |
| 17 | `deterministic_noise` | `none` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.3905 / 95.2093 | 0.0000 / 1.609 / 1.609 |
| 18 | `deterministic_noise` | `grayscale` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.5826 / 95.9996 | 0.0023 / 1.104 / 1.106 |
| 19 | `deterministic_noise` | `median_filter_3` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.1286 / 95.1896 | 0.1938 / 1.246 / 1.440 |
| 20 | `deterministic_noise` | `autocontrast_then_median` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.1286 / 95.1896 | 0.1998 / 1.170 / 1.370 |
| 21 | `deterministic_noise` | `median_then_unsharp` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.3522 / 95.3844 | 0.2412 / 1.120 / 1.361 |
| 22 | `rotated_5deg` | `none` | 0.0725 | 0.2727 | 12 | 4/4 | — | 88.1535 / 18.9314 | 0.0000 / 1.285 / 1.285 |
| 23 | `rotated_5deg` | `grayscale` | 0.0725 | 0.2727 | 12 | 4/4 | — | 88.1535 / 18.9314 | 0.0028 / 1.113 / 1.116 |
| 24 | `rotated_5deg` | `known_angle_correction_5deg` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.5060 / 95.5793 | 0.1375 / 1.127 / 1.265 |
| 25 | `rotated_5deg` | `known_angle_correction_then_autocontrast` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.5060 / 95.5793 | 0.1459 / 1.040 / 1.185 |
| 26 | `reduced_resolution` | `none` | 0.0000 | 0.0000 | 11 | 4/4 | — | 93.0758 / 89.3605 | 0.0000 / 0.963 / 0.963 |
| 27 | `reduced_resolution` | `grayscale` | 0.0000 | 0.0000 | 11 | 4/4 | — | 93.0758 / 89.3605 | 0.0002 / 0.805 / 0.805 |
| 28 | `reduced_resolution` | `resize_2x` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.3313 / 95.1449 | 0.0168 / 0.943 / 0.960 |
| 29 | `reduced_resolution` | `resize_2x_then_unsharp` | 0.0000 | 0.0000 | 11 | 4/4 | — | 95.8489 / 90.8687 | 0.0263 / 0.985 / 1.011 |
| 30 | `jpeg_compressed` | `none` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.3515 / 95.1212 | 0.0000 / 1.177 / 1.177 |
| 31 | `jpeg_compressed` | `grayscale` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.3515 / 95.1212 | 0.0024 / 1.227 / 1.229 |
| 32 | `jpeg_compressed` | `automatic_contrast` | 0.0000 | 0.0000 | 11 | 4/4 | — | 96.3515 / 95.1212 | 0.0057 / 1.172 / 1.178 |
| 33 | `jpeg_compressed` | `fixed_threshold_160` | 0.0000 | 0.0000 | 11 | 4/4 | — | 94.1405 / 75.0267 | 0.0037 / 1.610 / 1.614 |
| 34 | `jpeg_compressed` | `autocontrast_then_threshold` | 0.0000 | 0.0000 | 11 | 4/4 | — | 94.1405 / 75.0267 | 0.0061 / 1.021 / 1.027 |

### Findings

- **Baseline:** the clean image had CER 0, WER 0, 11 recognized words, and all four expected amounts. Its benchmark OCR time was 1.303 seconds because the benchmark times both text and TSV recognition calls.
- **Rotation:** the unprocessed +5° sample had CER 0.0725 and WER 0.2727, though all four amounts were still exact. Applying the known −5° correction reduced both error rates to zero and restored the 11-word transcript. The correction pipeline took 0.1375 seconds; OCR took 1.127 seconds. Adding autocontrast also yielded zero error, with no recognition improvement over the correction alone.
- **Threshold failure:** fixed threshold 160 on the reduced-brightness sample returned no recognized words (CER 1, WER 1), no confidence, and missed all four amounts. The same fixed threshold on the JPEG-compressed sample retained exact text and values, illustrating that a threshold’s effect depends on image conditions.
- **No meaningful text-metric change:** all other tested variants had the same CER/WER as their unprocessed input (typically zero). Confidence sometimes changed despite unchanged recognition. In this run, no preprocessing configuration had higher mean confidence while also having worse CER or WER than its corresponding unprocessed degraded sample.
- **Best observed configuration:** ranking by CER, then WER, then missing and unexpected numeric-token counts selected no preprocessing for low contrast, reduced brightness, blur, deterministic noise, reduced resolution, and JPEG. The known-angle correction was best for rotation. Confidence was not used to rank configurations.
- These results show this synthetic receipt was unusually easy for Tesseract: most degraded versions were still read exactly without preprocessing. They do not support adopting any pipeline as a universal default.

### Reproducibility and artifacts

The benchmark contained 34 runs: one clean baseline, seven unprocessed degraded inputs, and 26 preprocessed variants. On a repeat run, SHA-256 hashes matched for all 102 generated sample-image and raw OCR text/TSV artifacts. The original receipt hash also matched before and after each run. Timings and timing-bearing reports naturally varied between runs; image and raw recognition artifacts were stable in this environment.

## Production design candidates—not implemented

1. Keep image OCR behind the existing extraction-engine interface and separate from native PDF text extraction. Do not treat this experiment as an integrated engine.
2. If preserving word-level confidence is needed, parse Tesseract TSV from `Output.STRING` with `QUOTE_NONE` and `Decimal`; do not rely on `Output.DICT` confidence values in pytesseract 0.3.13.
3. Preserve raw recognized text and source coordinates for traceability. Keep document text and financial OCR output out of routine logs.
4. Treat confidence as a review signal only. Retain `None` for unavailable scores, inspect financial tokens individually, and validate them against source evidence rather than treating a document average as correctness.
5. Do not adopt fixed-threshold binarization as a default based on these results. Select preprocessing only after measuring it on representative, labeled receipts, including financial-value recall and precision.
6. Any future rotation detection must be designed and evaluated separately; the experiment only corrected a known synthetic angle. Bound image dimensions, decoded pixels, memory, execution time, and worker concurrency before production use.

## Remaining limitations and future investigation

The evaluation used one synthetic English receipt, one layout, one font style, fixed transformations, and one local Tesseract configuration. It did not test photographed receipts, varied scanners, shadows, perspective distortion, complex tables, multilingual documents, handwriting, or a broad set of image formats. The confidence scores were not calibrated against a representative labeled corpus. Further work should use diverse, consented or synthetic labeled samples, repeatable ground truth, per-value error analysis, and measured resource limits. Any confidence threshold or preprocessing policy requires separate evidence and approval.
