# Dataset investigation

Run status: **complete**.

## Cardiovascular Disease

### Metadata

| Measure | Original | Cleaned |
| --- | --- | --- |
| File type | CSV | CSV |
| Records (rows) | 1,000 | 1,000 |
| Columns | 14 | 15 |
| File size | 43.63 kB | 46.66 kB |
| Duplicate rows | 0 | 0 |

### Semantic representation

Column definitions and value codes come from the [dataset dictionary](../../data_dictionaries/cardiovascular_disease_dataset_metadata.json).

| Column | What it means | Units or values |
| --- | --- | --- |
| `patientid` | Unique patient identification number | Unique numeric ID; 1,000 distinct patients |
| `age` | Age of the patient | years (20–80) |
| `gender` | Gender of the patient | 0 = female, 1 = male |
| `chestpain` | Type of chest pain experienced | 0 = typical angina, 1 = atypical angina, 2 = non-anginal pain, 3 = asymptomatic |
| `restingBP` | Resting blood pressure | mmHg (94–200) |
| `serumcholestrol` | Serum cholesterol level; zero readings replaced with missing values | mg/dL (observed nonmissing range: 85–602); 53 NaN values |
| `fastingbloodsugar` | Fasting blood sugar > 120 mg/dL | 0 = false, 1 = true |
| `restingrelectro` | Resting electrocardiogram (ECG) result | 0 = normal, 1 = ST-T wave abnormality, 2 = probable/definite left ventricular hypertrophy |
| `maxheartrate` | Maximum heart rate achieved | beats/min (71–202) |
| `exerciseangia` | Exercise-induced angina | 0 = no, 1 = yes |
| `oldpeak` | ST-segment depression induced by exercise relative to rest | 0.0–6.2 (measurement unit not specified) |
| `slope` | Slope of the peak exercise ST segment | 0 = undocumented category (180 records), 1 = upsloping, 2 = flat, 3 = downsloping |
| `noofmajorvessels` | Number of major vessels | 0–3 vessels |
| `target` | Target: presence or absence of heart disease | 0 = absence of heart disease, 1 = presence of heart disease |
| `cholesterol_missing` (cleaned only) | Indicator identifying originally zero cholesterol measurements that were converted to NaN | 0 = original cholesterol measurement nonzero, 1 = original measurement zero (53 records) |

## Heart Disease

### Metadata

| Measure | Original | Cleaned |
| --- | --- | --- |
| File type | CSV | CSV |
| Records (rows) | 303 | 297 |
| Columns | 15 | 16 |
| File size | 13.59 kB | 12.75 kB |
| Duplicate rows | 0 | 0 |

### Semantic representation

Column definitions and value codes come from the [dataset dictionary](../../data_dictionaries/heart_disease_metadata.json).

| Column | What it means | Units or values |
| --- | --- | --- |
| `patient_id` | Likely a patient identifier, based on the column name. | — |
| `age` | Age of the patient | years |
| `sex` | Sex | 1 = male, 0 = female |
| `cp` | Chest pain type | 1 = typical angina, 2 = atypical angina, 3 = non-anginal pain, 4 = asymptomatic |
| `trestbps` | Resting blood pressure on admission to the hospital | mm Hg |
| `chol` | Serum cholesterol | mg/dl |
| `fbs` | Fasting blood sugar > 120 mg/dl | 1 = true, 0 = false |
| `restecg` | Resting electrocardiogram result | 0 = normal, 1 = ST-T wave abnormality, 2 = probable/definite left ventricular hypertrophy (Estes' criteria) |
| `thalach` | Maximum heart rate achieved during the exercise test | beats/min |
| `exang` | Exercise-induced angina | 1 = yes, 0 = no |
| `oldpeak` | ST depression induced by exercise relative to rest | ECG depression, 0.0–6.2 (units not stated by UCI; conventionally mm) |
| `slope` | Slope of the peak exercise ST segment | 1 = upsloping, 2 = flat, 3 = downsloping |
| `ca` | Number of major vessels colored by fluoroscopy | 0–3 |
| `thal` | Thallium stress test result | 3 = normal, 6 = fixed defect, 7 = reversible defect |
| `num` | Target: angiographic disease status | 0 = < 50% diameter narrowing (no disease); 1–4 = > 50% narrowing in at least one major vessel (disease present) |
| `disease` (cleaned only) | Derived binary target indicating the presence of heart disease | 0 = no disease (num = 0), 1 = disease present (num > 0) |

## Ventricular Imaging

### Metadata

| Contents | File type | Count | File size | Measured detail |
| --- | --- | --- | --- | --- |
| Masks | TIFF | 13 | 3.73 MB–7.87 MB | Width 1321–4628 px, height 876–4882 px, single channel and frame |
| Region-of-interest coordinates | TXT | 22 | 38 B–44 B | Four coordinate pairs per file |
| Analysis script | MATLAB | 1 | 16.35 kB | Inventory only |
| Image orientations | TXT | 1 | 280 B | 22 data rows |
| Study readme | TXT | 1 | 9.95 kB | 1,366 words |

### Semantic representation

Material descriptions follow the [study readme](../ventricular%20data/sankarankutty_readme_20210921.txt).

- **Masks** — Binary masks mark manually outlined regions outside heart muscle cells.
- **Region-of-interest coordinates** — Each row gives an x coordinate followed by a y coordinate. Four points outline the region selected for analysis.
- **Analysis script** — The readme identifies this as the MATLAB script for analyzing fibrosis and generating meshes. The investigator inventoried the script without executing it.
- **Image orientations** — Each row pairs an image identifier (filename) with the rotation (angle) used to align the tissue for analysis.
- **Study readme** — The study readme explains how left ventricular tissue was imaged, how regions were selected, and how fibrosis and electrical conduction were studied.

## Analysis notes

All saved validation checks passed.

### Unsupported inputs

- `ventricular data/fibrosisAnalysis.m` — Unsupported input retained in inventory; no decoding performed.

See the [run manifest](manifest.json) for file-level results and limitations.
See the [validation results](evaluation/checks.json) for checks performed.

## Independent review

*What a second model said about d37-agent's analysis.*

The analysis provides basic measured facts and speculative hypotheses but lacks sufficient documented claims and evidential support for key aspects of the dataset.

- Component component_317e6332a4afb0de6ab8c193e18bdba50bef64a4d721f9588f5291e4325bcef7 (cleaned cardiovascular table): no documented claims about the purpose or provenance of the "cholesterol_missing" column; evidence of how missing values were handled is absent, raising uncertainty about data integrity.
- Component component_01f856ffda8eeea7bb1f3623b511574c57f0c71a9b6c2c7ac22de53f5f6cf604 (original cardiovascular table): duplicated inspection result IDs (result_3b5b21b289dc9326873e3ee8301f93530eef104041a43ba74bd2014d5d2f1135 referenced but not present in metadata) cause a mismatch between reported measurements and available evidence.
- Component component_258ba9b93d157a47e52dcaf8845bd0171e7f831b2bfc4bb7f63d571d2bb90ff0 (ROI text file): documented claims cite source source_36ab0357d9aa7815bd8b36f0d0494f55e28ad0fab8961344ecbf79ab00b9e3b2, which does not exist in the inventory, leaving the quoted numeric pairs unsupported.
- Component component_b802268f3b59a5dd20b0a5d99adc9d716fbffcae3c32ee7ce1fa07f172d71e74 (MATLAB script): hypothesis about script content is unverified; no document.extract or other evidence exists to substantiate the claim, making the interpretation speculative.
- All table components (component_317e6332a4afb0de6ab8c193e18bdba50bef64a4d721f9588f5291e4325bcef7, component_5718cff6eec08927de56fe5771724a24fe1910a140cf5f1f660623db4d2a5153, component_01f856ffda8eeea7bb1f3623b511574c57f0c71a9b6c2c7ac22de53f5f6cf604, component_d56a5b335ff271c185ad6fce634114f2c7628db9a18deaa65c02735e94da3a29): hypotheses describe dataset size and cleaning status but lack explicit documented claims linking to source documentation or transformation logs, so the stated conclusions are not fully grounded.

See the [saved review](evaluation/critique.json).
